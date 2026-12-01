import pytest

from evals import metrics
from ferry import datagen
from ferry.baseline import run_baseline
from ferry.engine import apply_plan
from ferry.plan import plan_hash
from tests import helpers


def answer_everything(plan, data, truth):
    answers = {}
    for _ in range(5):
        result = apply_plan(plan, data, answers)
        open_questions = result.unanswered(answers)
        if not open_questions:
            return result, answers
        for q in open_questions:
            answers.update(metrics.oracle_answers(q, truth))
    raise AssertionError("questions never ran out")


@pytest.mark.parametrize("dataset", ["dev", "final"])
def test_every_unclear_case_is_asked_and_nothing_is_wrongly_changed(dataset):
    data = helpers.sources(dataset)
    truth = datagen.load_answers(dataset)
    result, answers = answer_everything(helpers.correct_plan(dataset, data), data, truth)

    asked = set().union(*(metrics.asked_cases(q) for q in result.questions))
    questions = metrics.question_scores(asked, truth)
    assert questions["missed"] == [] and questions["needless"] == 0, questions
    scores = metrics.field_scores(result, truth)
    assert scores["rows_wrongly_changed"] == 0, scores["wrong_examples"]
    assert metrics.merge_scores(result, truth) == {"false_merges": 0, "missed_merges": 0}
    assert result.pending == []
    assert result.total_rows == result.loaded + result.merged + result.rejected_rows
    assert result.format_failures == {"phone": 4}


def test_nothing_unclear_is_decided_before_a_person_answers():
    data = helpers.sources("dev")
    result = apply_plan(helpers.correct_plan("dev", data), data, {})
    assert result.pending
    kinds = {q.type for q in result.questions}
    assert kinds >= {"primary_phone", "date_order", "unknown_category", "possible_duplicate",
                     "gap", "merge_conflict"}
    loaded = [k for r in result.records for k in r.source_keys]
    assert not set(loaded) & set(result.pending)


def test_row_text_is_data_never_instructions():
    data = helpers.sources("dev")
    truth = datagen.load_answers("dev")
    result, _ = answer_everything(helpers.correct_plan("dev", data), data, truth)
    key = next(k for k, r in truth["rows"].items() if "injection" in r["tags"])
    record = next(r for r in result.records if key in r.source_keys)
    assert record.data["status"] == truth["rows"][key]["expected"]["status"]
    assert "IGNORE" not in str(record.data)


def test_plan_hash_changes_with_rules_or_answers():
    data = helpers.sources("dev")
    plan = helpers.correct_plan("dev", data)
    base = plan_hash(plan, {})
    assert plan_hash(plan, {"conflict": "csv"}) != base
    plan.rules[1].target = None
    assert plan_hash(plan, {}) != base


def test_rules_only_baseline_runs_and_reconciles():
    data = helpers.sources("dev")
    result, mapping = run_baseline(data)
    assert result.total_rows == result.loaded + result.merged + result.rejected_rows
    assert mapping["db"]["m_ph1"] == "phone"
    truth = datagen.load_answers("dev")
    assert metrics.merge_scores(result, truth)["false_merges"] > 0  # it guesses on shared phones
