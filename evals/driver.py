"""Play the implementation engineer: confirm the mapping, answer questions, approve."""
from ferry.agent.service import RunService
from ferry.engine import Question
from ferry.report import value_matches
from ferry.transforms import category_key

from .metrics import asked_cases, oracle_answers


def waiting_for(service: RunService, run_id: str) -> str | None:
    run = service.store.run(run_id)
    return run["stage"] if run["status"] == "waiting" else None


def confirm_mapping(service, run_id, edits=(), values=()):
    service.drive(run_id, service.answer_input(run_id, "mapping", {"edits": list(edits), "values": list(values)}))


def doubtful_matches(service, run_id, truth) -> list[dict]:
    """What a person reading the value matches would change: only words the answer key says nobody can
    interpret without asking the gym are turned into questions. Other matches stay as the model gave them."""
    unknown = {field: {category_key(word) for word in words} for field, words in truth["category_answers"].items()}
    return [{"source": m["source"], "column": m["column"], "value": m["value"], "becomes": None}
            for m in value_matches(service, service.store.run(run_id))
            if m["becomes"] and not m["same_word"] and category_key(m["value"]) in unknown.get(m["field"], ())]


def answer_questions(service, run_id, truth) -> set[str]:
    asked: set[str] = set()
    for _ in range(10):
        if waiting_for(service, run_id) != "questions":
            return asked
        open_questions = [Question.model_validate(q) for q in service.store.questions(run_id)
                          if (not q["done"] if q["type"] == "gap" else not q["answer"])]
        answers = {}
        for q in open_questions:
            answers.update(oracle_answers(q, truth))
            asked |= asked_cases(q)
        service.drive(run_id, service.answer_input(run_id, "questions", {"answers": answers}))
    raise RuntimeError("The questions never ran out.")


def approve(service, run_id):
    plan_hash = service.store.run(run_id)["dry_run"]["plan_hash"]
    service.drive(run_id, service.answer_input(
        run_id, "approval", {"action": "approve", "plan_hash": plan_hash}))


def run_to_dry_run(service, sources, truth, **options) -> tuple[str, set[str]]:
    run_id = service.start(sources, **options)
    if waiting_for(service, run_id) == "mapping":
        confirm_mapping(service, run_id)
    return run_id, answer_questions(service, run_id, truth)
