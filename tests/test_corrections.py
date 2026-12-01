import csv
import io

import pytest

from evals.metrics import oracle_answers
from ferry import datagen
from ferry.agent.service import RunError
from ferry.engine import Question
from tests import helpers
from tests.agent_helpers import make_service


@pytest.fixture
def loaded(tmp_path, monkeypatch):
    """A finished run on the dev set with every gap held back."""
    monkeypatch.setenv("FERRY_SECRET", "test-secret")
    service = make_service(tmp_path)
    truth = datagen.load_answers("dev")
    run_id = service.start(helpers.specs("dev"))
    service.drive(run_id, service.answer_input(run_id, "mapping", {"edits": []}))
    while service.store.run(run_id)["stage"] == "questions":
        q = next(q for q in service.store.questions(run_id)
                 if (not q["done"] if q["type"] == "gap" else not q["answer"]))
        given = oracle_answers(Question.model_validate(q), truth)
        service.drive(run_id, service.answer_input(run_id, "questions", {"answers": given}))
    approve(service, run_id)
    assert service.store.run(run_id)["report"]["passed"]
    return service, run_id


def approve(service, run_id):
    plan_hash = service.store.run(run_id)["dry_run"]["plan_hash"]
    service.drive(run_id, service.answer_input(run_id, "approval", {"action": "approve", "plan_hash": plan_hash}))


def fill(service, run_id, answer):
    """The corrections sheet with `answer(line)` in the answer column."""
    from ferry.corrections import blank_sheet
    lines = list(csv.DictReader(io.StringIO(blank_sheet(service.correctable(run_id)), newline="")))
    assert lines and not any(line["answer"] for line in lines)
    for line in lines:
        line["answer"] = answer(line)
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=lines[0].keys())
    writer.writeheader()
    writer.writerows(lines)
    return out.getvalue()


def good(line):
    if "future" in line["what is wrong"]:
        return "KEEP AS IS"
    return {"status": "active", "last_name": "Correctedname", "join_date": "2024-02-20",
            "phone": "5559990001"}.get(line["field"], "")


def correct(service, run_id, answer):
    child, graph_input = service.create_corrections(run_id, fill(service, run_id, answer))
    service.drive(child, graph_input)
    return child


def status_only(line):
    return "active" if line["field"] == "status" else ""


def test_corrected_members_are_added_and_can_be_undone_alone(loaded):
    service, run_id = loaded
    before = service.target.members()
    waiting = len(service.correctable(run_id))
    tokens = service.store.usage(run_id)["tokens_in"]

    child = correct(service, run_id, status_only)
    run = service.store.run(child)
    assert (run["status"], run["stage"], run["parent"]) == ("waiting", "dry_run", run_id)
    fixed = run["dry_run"]["source_rows"]
    assert fixed and run["dry_run"]["loaded"] == fixed == len(run["dry_run"]["records"])
    assert not run["dry_run"]["rejected"] and not service.store.questions(child)[0]["held"]
    assert service.target.members() == before  # nothing written before approval
    assert service.store.usage(child)["tokens_in"] == 0 < tokens  # the model is not asked again

    with pytest.raises(RunError, match="not finished"):
        service.create_corrections(run_id, fill(service, run_id, status_only))
    with pytest.raises(RunError, match="original mapping"):
        service.answer_input(child, "approval", {"action": "edit"})

    approve(service, child)
    report = service.store.run(child)["report"]
    assert report["passed"] and report["source_rows"] == report["inserted"] == fixed
    assert len(service.target.members()) == len(before) + fixed
    assert len(service.correctable(run_id)) == waiting - fixed
    assert service.correctable(child) == []  # corrections are made on the original run only

    service.undo(child)
    assert service.target.members() == before
    assert len(service.correctable(run_id)) == waiting


def test_bad_values_stay_out_and_missing_ones_are_asked(loaded):
    service, run_id = loaded
    with pytest.raises(RunError, match="no usable corrections"):
        service.create_corrections(run_id, fill(service, run_id, lambda line: ""))
    read = service.read_corrections(
        run_id, fill(service, run_id, lambda line: "12" if line["field"] == "phone" else ""))
    assert not read["rows"] and any("10-digit" in p for p in read["problems"])
    assert [r["id"] for r in service.store.runs()] == [run_id]  # reading a sheet creates nothing


def test_every_correction_loads_and_the_counts_add_up(loaded):
    service, run_id = loaded
    child = correct(service, run_id, good)
    for _ in range(20):  # a typed phone may raise a new same-phone question
        run = service.store.run(child)
        if run["stage"] != "questions":
            break
        q = next(q for q in service.store.questions(child)
                 if (not q["done"] if q["type"] == "gap" else not q["answer"]))
        given = ({f"hold:{q['id'].removeprefix('gap:')}": "!hold"} if q["type"] == "gap"
                 else {q["id"]: "different"})
        service.drive(child, service.answer_input(child, "questions", {"answers": given}))
    approve(service, child)
    report = service.store.run(child)["report"]
    assert report["passed"] and report["loaded"] > 0
    assert report["source_rows"] == report["loaded"] + report["merged"] + report["rejected"]


def test_changed_source_data_is_refused(loaded):
    service, run_id = loaded
    text = fill(service, run_id, status_only)
    for r in (rejected := service.store.rejected(run_id)):
        r["row"] = {k: v + " " for k, v in r["row"].items()}
    service.store.set_rejected(run_id, rejected)  # as if the rows had moved since
    with pytest.raises(RunError, match="has changed"):
        service.create_corrections(run_id, text)
