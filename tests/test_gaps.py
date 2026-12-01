"""Filling gaps: a person supplies or confirms values, or holds the member back."""
import csv
import io
from datetime import date

import pytest
from fastapi.testclient import TestClient

from evals import driver, metrics
from ferry import datagen, gaps
from ferry.agent.service import RunError
from ferry.api import create_app
from ferry.engine import apply_plan
from ferry.validation import validate_record
from tests import helpers
from tests.agent_helpers import make_service


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("FERRY_SECRET", "test-secret")


def settled(dataset="dev"):
    """Plan, data and answers to every card question, with all gaps still open."""
    data, truth = helpers.sources(dataset), datagen.load_answers(dataset)
    plan, answers = helpers.correct_plan(dataset, data), {}
    for _ in range(5):
        result = apply_plan(plan, data, answers)
        cards = [q for q in result.unanswered(answers) if q.type != "gap"]
        if not cards:
            return plan, data, answers, result
        for q in cards:
            answers.update(metrics.oracle_answers(q, truth))
    raise AssertionError("questions never ran out")


def gap_with(result, field, message):
    return next(q for q in result.questions if q.type == "gap"
                and any(p.field == field and message in p.message for p in q.problems))


def fill(result, given):
    accepted, errors = gaps.check_answers([q.model_dump() for q in result.questions], given)
    assert not errors, errors
    return accepted


def good_value(field, number):
    return {"first_name": "Asha", "last_name": "Verma", "phone": f"55577700{number:02d}",
            "join_date": "2024-02-14", "status": "active", "email": f"typed{number}@example.com",
            "secondary_phone": f"55566600{number:02d}", "date_of_birth": "1990-05-05"}[field]


def fill_everything(result):
    given = {}
    for number, gap in enumerate(q for q in result.questions if q.type == "gap"):
        rows = gap.id.removeprefix("gap:")
        for problem in gap.problems:
            if "keep" in problem.choices:
                given[f"keep:{rows}"] = "!keep"
            else:
                given[f"fix:{problem.field}:{rows}"] = good_value(problem.field, number)
    return fill(result, given)


def test_filled_members_are_loaded_and_marked_as_typed():
    plan, data, answers, before = settled()
    assert before.pending
    after = apply_plan(plan, data, {**answers, **fill_everything(before)})
    assert after.pending == [] and after.unanswered(answers) == []
    gap_rows = {k for q in before.questions if q.type == "gap" for k in q.affected}
    loaded = {k for r in after.records for k in r.source_keys}
    assert gap_rows <= loaded
    assert any(r.typed for r in after.records)
    assert after.total_rows == after.loaded + after.merged + after.rejected_rows
    # Gaps stay listed with what was entered, so it can be changed later.
    listed = [q for q in after.questions if q.type == "gap"]
    assert len(listed) == len([q for q in before.questions if q.type == "gap"])
    assert all(q.done for q in listed) and any(p.answer for q in listed for p in q.problems)


def test_blank_last_name_and_future_join_date_need_a_persons_approval():
    plan, data, answers, result = settled()
    nameless = gap_with(result, "last_name", "Missing")
    early = gap_with(result, "join_date", "future")
    given = fill(result, {f"fix:last_name:{nameless.id[4:]}": "!blank", f"keep:{early.id[4:]}": "!keep"})
    after = apply_plan(plan, data, {**answers, **given})

    record = next(r for r in after.records if nameless.affected[0] in r.source_keys)
    assert "last_name" not in record.data and record.approved == ["required:last_name"]
    assert validate_record(record.data) and not validate_record(record.data, approved=record.approved)
    record = next(r for r in after.records if early.affected[0] in r.source_keys)
    assert record.approved == ["join_date_future"] and record.data["join_date"] > date.today().isoformat()


def test_only_the_two_named_rules_can_be_set_aside():
    record = {"first_name": "A", "last_name": "B", "phone": "12"}
    codes = {i.exception for i in validate_record(record, approved=["bad_phone", "required:join_date"])}
    assert codes == {"bad_phone", "required:join_date", "required:status"}


def test_held_members_are_left_out_and_can_be_taken_back():
    plan, data, answers, result = settled()
    gap = gap_with(result, "status", "Missing")
    held = gaps.merge_answers(answers, fill(result, {f"hold:{gap.id[4:]}": "!hold"}))
    after = apply_plan(plan, data, held)
    assert any(gap.affected[0] in r.source_keys for r in after.rejected)
    listed = next(q for q in after.questions if q.id == gap.id)
    assert listed.held and listed.done

    back = gaps.merge_answers(held, {f"hold:{gap.id[4:]}": ""})
    assert back == answers


def test_typed_values_are_checked_not_repaired():
    _, _, _, result = settled()
    gap = gap_with(result, "join_date", "Missing")
    questions = [q.model_dump() for q in result.questions]
    key = f"fix:join_date:{gap.id[4:]}"
    for bad in ("03/04/2025", "31/02/2025", "soon", "!blank"):
        accepted, errors = gaps.check_answers(questions, {key: bad})
        assert not accepted and errors, bad
    assert gaps.check_answers(questions, {key: "25/04/2025"})[0] == {key: "2025-04-25"}
    assert gaps.check_answers(questions, {f"keep:{gap.id[4:]}": "!keep"})[1]
    assert gaps.check_answers(questions, {"fix:phone:db:999": "5551234567"})[1]


def test_a_typed_phone_that_matches_someone_else_is_still_asked_about():
    plan, data, answers, result = settled()
    gap = gap_with(result, "phone", "10-digit")
    other = next(r for r in result.records if not set(r.source_keys) & set(gap.affected))
    given = fill(result, {f"fix:phone:{gap.id[4:]}": other.data["phone"]})
    after = apply_plan(plan, data, {**answers, **given})
    asked = [q for q in after.unanswered({**answers, **given}) if q.type == "possible_duplicate"]
    assert asked and set(gap.affected) <= set(asked[0].affected)


def test_fill_change_answers_load_and_undo(tmp_path):
    truth = datagen.load_answers("dev")
    service = make_service(tmp_path)
    before = service.target.members()
    run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
    first = service.store.run(run_id)["dry_run"]

    def decide(**value):
        service.drive(run_id, service.answer_input(run_id, "approval", value))

    def answer(given):
        service.drive(run_id, service.answer_input(run_id, "questions", {"answers": given}))

    decide(action="reanswer")
    assert driver.waiting_for(service, run_id) == "questions"
    questions = service.store.questions(run_id)
    cards = [q for q in questions if q["type"] != "gap"]
    members = [q for q in questions if q["type"] == "gap"]
    assert all(q["answer"] for q in cards) and all(q["held"] for q in members), "answers are kept"

    gap = next(q for q in members if [p["field"] for p in q["problems"]] == ["status"])
    rows = gap["id"][4:]
    with pytest.raises(RunError, match="status must be one of"):
        answer({f"fix:status:{rows}": "gold"})
    answer({f"hold:{rows}": "", f"fix:status:{rows}": "frozen"})
    assert driver.waiting_for(service, run_id) == "dry_run"
    second = service.store.run(run_id)["dry_run"]
    assert second["plan_hash"] != first["plan_hash"] and second["loaded"] == first["loaded"] + 1
    record = next(r for r in second["records"] if gap["affected"][0] in r["rows"])
    assert record["typed"] == ["status"] and record["after"]["status"] == "frozen"

    decide(action="approve", plan_hash=first["plan_hash"])  # the old approval is void
    assert not service.target.committed_batches(run_id)
    decide(action="approve", plan_hash=second["plan_hash"])
    run = service.store.run(run_id)
    assert run["status"] == "done" and run["report"]["passed"], run["error"]
    service.undo(run_id)
    assert service.target.members() == before


def test_a_blank_last_name_survives_the_staged_check_and_loads(tmp_path):
    truth = datagen.load_answers("dev")
    service = make_service(tmp_path)
    run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
    service.drive(run_id, service.answer_input(run_id, "approval", {"action": "reanswer"}))
    members = [q for q in service.store.questions(run_id) if q["type"] == "gap"]
    nameless = next(q for q in members if any(p["field"] == "last_name" for p in q["problems"]))
    early = next(q for q in members if any("future" in p["message"] for p in q["problems"]))
    service.drive(run_id, service.answer_input(run_id, "questions", {"answers": {
        f"hold:{nameless['id'][4:]}": "", f"fix:last_name:{nameless['id'][4:]}": "!blank",
        f"hold:{early['id'][4:]}": "", f"keep:{early['id'][4:]}": "!keep"}}))
    assert driver.waiting_for(service, run_id) == "dry_run", service.store.run(run_id)["error"]
    driver.approve(service, run_id)
    assert service.store.run(run_id)["report"]["passed"]
    stored = service.target.members()
    assert any(m["last_name"] is None and m["run_id"] == run_id for m in stored)


def test_stop_the_run_from_the_gap_list(tmp_path):
    truth = datagen.load_answers("dev")
    service = make_service(tmp_path)
    run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
    service.drive(run_id, service.answer_input(run_id, "approval", {"action": "reanswer"}))
    service.drive(run_id, service.answer_input(run_id, "questions", {"answers": {"stop_run": "stop"}}))
    assert service.store.run(run_id)["status"] == "stopped"
    assert not service.target.committed_batches(run_id)


def sheet_lines(text):
    return list(csv.DictReader(io.StringIO(text)))


def write_sheet(lines, delimiter=","):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=gaps.HEADER, delimiter=delimiter)
    writer.writeheader()
    writer.writerows(lines)
    return "﻿" + out.getvalue()


@pytest.mark.parametrize("delimiter", [",", ";"])
def test_spreadsheet_round_trip_reads_answers_and_reports_bad_lines(delimiter):
    _, _, _, result = settled()
    questions = [q.model_dump() for q in result.questions]
    lines = sheet_lines(gaps.to_csv(questions))
    assert lines and all(line["answer"] == "" for line in lines), "nothing is pre-filled"
    line_for = {}
    for line in lines:
        line_for.setdefault((line["field"], line["what is wrong"].split()[0]), line)
    line_for[("last_name", "Missing")]["answer"] = "leave blank"
    line_for[("status", "Missing")]["answer"] = "Active"
    line_for[("join_date", "Missing")]["answer"] = "03/04/2025"
    future = next(line for line in lines if "future" in line["what is wrong"])
    future["answer"] = "KEEP AS IS"
    stray = {**lines[0], "member": "db:999", "answer": "x"}

    read = gaps.read_csv(questions, write_sheet([*lines, stray], delimiter))
    assert read["answers"] == 3
    problems = " | ".join(read["problems"])
    assert len(read["problems"]) == 2 and "two ways" in problems and "db:999" in problems
    assert read["members"]["gap:" + future["member"]]["keep"]
    assert read["members"]["gap:" + line_for[("status", "Missing")]["member"]]["values"] == {"status": "active"}
    assert read["members"]["gap:" + line_for[("last_name", "Missing")]["member"]]["values"] == {"last_name": "!blank"}
    assert "gap:" + line_for[("join_date", "Missing")]["member"] not in read["members"]


def test_spreadsheet_refuses_other_files_and_defuses_formulas():
    _, _, _, result = settled()
    questions = [q.model_dump() for q in result.questions]
    with pytest.raises(ValueError, match="not the gap list"):
        gaps.read_csv(questions, "a,b\n1,2\n")
    with pytest.raises(ValueError, match="CSV UTF-8"):
        gaps.read_csv(questions, "member,field,answer\ndb:1,first_name,Jos�\n")
    gap = next(q for q in questions if q["type"] == "gap")
    gap["examples"] = [{"name": '=HYPERLINK("http://bad")', "phone": "+1"}]
    line = sheet_lines(gaps.to_csv(questions))[0]
    assert line["name"].startswith("'=") and line["phone"] == "'+1"


def test_spreadsheet_over_http_saves_nothing_until_submitted(tmp_path):
    truth = datagen.load_answers("dev")
    service = make_service(tmp_path)
    with TestClient(create_app(service, background=False)) as client:
        run_id, _ = driver.run_to_dry_run(service, helpers.specs("dev"), truth)
        download = client.get(f"/api/runs/{run_id}/gaps.csv")
        assert "attachment" in download.headers["content-disposition"]
        lines = sheet_lines(download.text.lstrip("﻿"))
        assert {line["answer"] for line in lines} == {"HOLD BACK"}, "saved answers are filled in"
        for line in lines:
            line["answer"] = "frozen" if line["field"] == "status" else line["answer"]
        before = service.store.questions(run_id)
        reply = client.post(f"/api/runs/{run_id}/gaps/read", json={"csv": write_sheet(lines)})
        assert reply.status_code == 200 and not reply.json()["problems"]
        assert service.store.questions(run_id) == before
        assert client.post(f"/api/runs/{run_id}/gaps/read", json={"csv": "no"}).status_code == 400
