"""The person sees what every status and plan word will become, and their choice holds."""
import pytest

from evals import driver
from ferry import datagen
from ferry.agent.service import RunError
from ferry.report import value_matches
from tests import helpers
from tests.agent_helpers import correct_reply, make_service


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("FERRY_SECRET", "test-secret")
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)


@pytest.fixture
def truth():
    return datagen.load_answers("dev")


def guessing_reply():
    """A model that quietly decides what the unknown status 'ZZ' means."""
    reply = correct_reply()
    for column in reply["columns"]:
        if column["target"] == "status":
            for op in column["ops"]:
                if op["op"] == "map_category":
                    op["mapping"] = {**op["mapping"], "ZZ": "cancelled"}
    return reply


def start(tmp_path, *replies):
    service = make_service(tmp_path, *replies)
    run_id = service.start(helpers.specs("dev"))
    return service, run_id


def zz(service, run_id):
    return [m for m in value_matches(service, service.store.run(run_id)) if m["value"] == "ZZ"]


def choose(matches, becomes):
    return [{"source": m["source"], "column": m["column"], "value": m["value"], "becomes": becomes} for m in matches]


def question_ids(service, run_id):
    return {q["id"] for q in service.store.questions(run_id)}


def test_a_guessed_word_is_listed_with_its_row_count(tmp_path, truth):
    service, run_id = start(tmp_path, guessing_reply())
    found = zz(service, run_id)
    assert found and all(m["becomes"] == "cancelled" and m["field"] == "status" for m in found)
    raw = sum(row[m["column"]].strip() == "ZZ" for m in found for _, row in helpers.sources("dev")[m["source"]][1])
    assert sum(m["rows"] for m in found) == raw > 0


def test_choosing_ask_me_turns_a_guess_into_a_question(tmp_path, truth):
    service, run_id = start(tmp_path, guessing_reply())
    driver.confirm_mapping(service, run_id)
    assert "category:status:zz" not in question_ids(service, run_id)  # unchecked, the guess goes through

    other = tmp_path / "checked"
    service, run_id = start(other, guessing_reply())
    driver.confirm_mapping(service, run_id, values=choose(zz(service, run_id), None))
    assert "category:status:zz" in question_ids(service, run_id)
    assert all(m["becomes"] is None for m in zz(service, run_id))


def test_a_chosen_meaning_is_what_gets_staged(tmp_path, truth):
    service, run_id = start(tmp_path, guessing_reply())
    found = zz(service, run_id)
    driver.confirm_mapping(service, run_id, values=choose(found, "frozen"))
    driver.answer_questions(service, run_id, truth)
    originals = {key for source, (_, data) in helpers.sources("dev").items() for key, row in data
                 for m in found if m["source"] == source and row[m["column"]].strip() == "ZZ"}
    staged = [r for r in service.store.run(run_id)["dry_run"]["records"] if set(r["rows"]) & originals]
    assert staged and all(r["after"]["status"] == "frozen" for r in staged)


def test_only_real_choices_are_accepted(tmp_path):
    service, run_id = start(tmp_path, guessing_reply())
    with pytest.raises(RunError, match="not a status"):
        service.answer_input(run_id, "mapping", {"values": choose(zz(service, run_id), "platinum")})
    same_word = [m for m in value_matches(service, service.store.run(run_id)) if m["same_word"]]
    if same_word:
        with pytest.raises(RunError, match="already a word"):
            service.answer_input(run_id, "mapping", {"values": choose(same_word[:1], None)})
    assert driver.waiting_for(service, run_id) == "mapping"


def test_self_correction_cannot_change_a_confirmed_match(tmp_path, truth):
    broken = guessing_reply()
    for column in broken["columns"]:
        if column["target"] == "phone":
            column["ops"] = [{"op": "trim"}]
    # the revision the model sends back also tries to guess ZZ again
    service, run_id = start(tmp_path, broken, guessing_reply())
    driver.confirm_mapping(service, run_id, values=choose(zz(service, run_id), None))
    driver.answer_questions(service, run_id, truth)
    assert service.store.plan_notes(run_id), "the plan should have been revised"
    assert all(m["becomes"] is None for m in zz(service, run_id))
