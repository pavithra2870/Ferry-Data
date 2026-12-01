import json

import pytest

from evals import driver, metrics
from ferry import datagen
from ferry.agent.service import RunError
from tests import helpers
from tests.agent_helpers import correct_reply, make_service


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("FERRY_SECRET", "test-secret")
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)


@pytest.fixture
def truth():
    return datagen.load_answers("dev")


def test_nothing_is_written_before_approval(tmp_path, truth):
    service = make_service(tmp_path)
    before = service.target.members()
    run_id = service.start(helpers.specs("dev"))
    assert driver.waiting_for(service, run_id) == "mapping"
    driver.confirm_mapping(service, run_id)
    assert driver.waiting_for(service, run_id) == "questions"
    asked = driver.answer_questions(service, run_id, truth)
    assert driver.waiting_for(service, run_id) == "dry_run"
    assert metrics.question_scores(asked, truth)["missed"] == []
    assert service.target.members() == before
    dry = service.store.run(run_id)["dry_run"]
    assert dry["source_rows"] == dry["loaded"] + dry["merged"] + dry["rejected"]
    assert dry["actions"]["update"] >= 1


def test_load_reconcile_and_undo(tmp_path, truth):
    service = make_service(tmp_path)
    before = service.target.members()
    run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
    driver.approve(service, run_id)

    run = service.store.run(run_id)
    assert run["status"] == "done", run["error"]
    assert run["report"]["passed"] and run["report"]["gap"] == 0
    assert run["report"]["updated"] >= 1
    assert len(service.target.members()) == len(before) + run["report"]["inserted"]
    assert all(b["status"] == "loaded" for b in service.store.batches(run_id))

    service.undo(run_id)
    assert service.target.members() == before
    assert service.store.run(run_id)["status"] == "undone"
    with pytest.raises(RunError):
        service.undo(run_id)


def test_approval_is_bound_to_the_plan_that_was_shown(tmp_path, truth):
    service = make_service(tmp_path)
    run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
    service.drive(run_id, service.answer_input(run_id, "approval", {"action": "approve", "plan_hash": "old"}))
    assert driver.waiting_for(service, run_id) == "dry_run"
    assert not service.target.committed_batches(run_id)


def test_edit_goes_back_to_mapping_and_reject_writes_nothing(tmp_path, truth):
    service = make_service(tmp_path)
    before = service.target.members()
    run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
    old_hash = service.store.run(run_id)["dry_run"]["plan_hash"]
    service.drive(run_id, service.answer_input(run_id, "approval", {"action": "edit"}))
    assert driver.waiting_for(service, run_id) == "mapping"
    driver.confirm_mapping(service, run_id, [{"source": "db", "column": "eml", "target": None}])
    assert driver.waiting_for(service, run_id) == "dry_run"
    assert service.store.run(run_id)["dry_run"]["plan_hash"] != old_hash
    service.drive(run_id, service.answer_input(run_id, "approval", {"action": "reject"}))
    assert service.store.run(run_id)["status"] == "rejected"
    assert service.target.members() == before


def test_answers_must_be_one_of_the_offered_choices(tmp_path):
    service = make_service(tmp_path)
    run_id = service.start(helpers.specs("dev"))
    driver.confirm_mapping(service, run_id)
    first = service.store.questions(run_id)[0]
    with pytest.raises(RunError, match="offered choices"):
        service.answer_input(run_id, "questions", {"answers": {first["id"]: "whatever"}})
    assert not service.store.questions(run_id)[0]["answer"]
    assert driver.waiting_for(service, run_id) == "questions"


def test_self_correction_fixes_a_missing_transform(tmp_path, truth):
    broken = correct_reply()
    for column in broken["columns"]:
        if column["target"] == "phone":
            column["ops"] = [{"op": "trim"}]
    service = make_service(tmp_path, broken, correct_reply())
    run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
    assert service.store.plan_notes(run_id), "the plan should have been revised"
    assert service.store.run(run_id)["dry_run"]["rejected"] < 20


def test_self_correction_stops_after_two_tries(tmp_path, truth):
    broken = correct_reply()
    for column in broken["columns"]:
        if column["target"] == "phone":
            column["ops"] = [{"op": "trim"}]
    service = make_service(tmp_path, broken)
    run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
    assert driver.waiting_for(service, run_id) == "dry_run"
    assert len(service.store.plan_notes(run_id)) == 2


def test_model_cannot_step_outside_the_rules(tmp_path):
    reply = correct_reply()
    for column in reply["columns"]:
        if column["column"] == "dt_jn":
            column["ops"] = [{"op": "parse_date", "date_order": "mdy"}, {"op": "drop_table"}]
        if column["column"] == "stat_cd":
            column["ops"] = [{"op": "map_category", "mapping": {"ZZ": "platinum"}}]
    service = make_service(tmp_path, reply)
    run_id = service.start(helpers.specs("dev"))
    plan = service.graph.get_state(service._config(run_id)).values["plan"]
    rules = {r["column"]: r for r in plan["rules"]}
    assert [o["op"] for o in rules["dt_jn"]["ops"]] == ["parse_date"]
    assert rules["dt_jn"]["ops"][0]["date_order"] == "dmy"
    assert rules["stat_cd"]["ops"][0]["mapping"] == {"ZZ": None}


def test_prompts_and_traces_are_masked_and_memory_is_only_a_suggestion(tmp_path, truth):
    service = make_service(tmp_path)
    run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
    phones = {p["phone"] for p in truth["people"].values()}
    emails = {p["email"] for p in truth["people"].values()}
    sent = " ".join(service.context.model.prompts)
    traced = json.dumps([e["detail"] for e in service.store.trace(run_id)])
    for secret_value in list(phones) + list(emails):
        assert secret_value not in sent and secret_value not in traced

    second = service.start(helpers.specs("dev"))
    assert "approved these mappings" in service.context.model.prompts[-1]
    assert any(m["remembered"] == "phone" for m in service.store.mappings(second))
    assert driver.waiting_for(service, second) == "mapping"  # still shown to the person
    service.start(helpers.specs("dev"), memory=False)
    assert "approved these mappings" not in service.context.model.prompts[-1]


def test_trace_records_steps_and_tools_in_order(tmp_path, truth):
    service = make_service(tmp_path)
    run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
    driver.approve(service, run_id)
    names = [e["name"] for e in service.store.trace(run_id)]
    order = ["inspect", "profile", "map", "make plan", "dry run", "load", "reconcile"]
    positions = [names.index(n) for n in order]
    assert positions == sorted(positions)
    assert {"legacy-db.sample_rows", "files.read_schema", "validator.validate_batch",
            "target.stage_batch", "target.commit_batch"} <= set(names)
    assert names.index("target.commit_batch") > names.index("approved load")


def test_a_wrong_source_id_is_recovered_when_the_column_is_unique(tmp_path):
    reply = correct_reply()
    for column in reply["columns"]:
        if column["column"] == "Full Name":
            column["source"] = "Full Name"
    service = make_service(tmp_path, reply)
    run_id = service.start(helpers.specs("dev"))
    assert next(m for m in service.store.mappings(run_id) if m["column_name"] == "Full Name")["target"] == "full_name"


def test_two_columns_can_never_fill_the_same_field(tmp_path):
    reply = correct_reply()
    for column in reply["columns"]:
        if column["column"] == "Notes":
            column.update(target="first_name", confidence=0.2, ops=[{"op": "trim"}])
    service = make_service(tmp_path, reply)
    run_id = service.start(helpers.specs("dev"))
    mapped = {m["column_name"]: m["target"] for m in service.store.mappings(run_id)}
    assert mapped["Full Name"] == "full_name" and mapped["Notes"] is None
    with pytest.raises(RunError, match="same field"):
        service.answer_input(run_id, "mapping",
                             {"edits": [{"source": "db", "column": "eml", "target": "first_name"}]})
    assert driver.waiting_for(service, run_id) == "mapping"
