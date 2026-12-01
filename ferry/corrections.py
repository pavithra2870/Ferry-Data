"""Adding the gym's corrections to a finished run.

A correction is a small follow-up run: the same sources, plan and earlier answers, plus the corrected
values, limited to the rows it corrects. It goes through the same dry run, approval, load, count check
and undo as any run. The model is not asked anything again.
"""
from . import gaps
from .engine import KEEP, Result
from .sources import SourceSpec, read_rows

MEMBER_KINDS = ("fix", "keep", "hold")


def rows_of(question: dict) -> set[str]:
    return set(question["id"].removeprefix("gap:").split("+"))


def card_ids(answers: dict[str, str]) -> list[str]:
    """Answers that are decisions about the data as a whole, not about one member."""
    return [key for key in answers if key.split(":", 1)[0] not in MEMBER_KINDS]


def narrow(result: Result, only: set[str], settled: set[str]) -> Result:
    """Keep the part of a result that concerns the rows being corrected.

    Decisions settled in the original run are not offered again, so they cannot be changed for
    members already loaded.
    """
    def cut(keys):
        return [k for k in keys if k in only]

    return result.model_copy(update={
        "records": [r.model_copy(update={"source_keys": cut(r.source_keys)})
                    for r in result.records if cut(r.source_keys)],
        "rejected": [r.model_copy(update={"source_keys": cut(r.source_keys)})
                     for r in result.rejected if cut(r.source_keys)],
        "pending": cut(result.pending),
        "questions": [q for q in result.questions if q.id not in settled and cut(q.affected)],
        "format_failures": {}, "format_examples": {},
        "total_rows": len(only),
    })


def blank_sheet(questions: list[dict]) -> str:
    """The gap list for members still left out, with nothing filled in."""
    return gaps.to_csv([{**q, "held": False, "kept": False,
                         "problems": [{**p, "answer": ""} for p in q["problems"]]} for q in questions])


def read_sheet(questions: list[dict], text: str) -> dict:
    """What a filled sheet would correct. Members it says nothing usable about are not included.

    Returns {"answers": {key: value}, "rows": {row}, "members": [name], "count": n, "problems": [text]}.
    """
    read = gaps.read_csv(questions, text)
    answers: dict[str, str] = {}
    rows: set[str] = set()
    members = []
    for q in questions:
        entry = read["members"].get(q["id"])
        if not entry or entry["hold"]:
            continue
        key = q["id"].removeprefix("gap:")
        answers[f"hold:{key}"] = ""  # no longer held back
        if entry["keep"]:
            answers[f"keep:{key}"] = KEEP
        answers.update({f"fix:{field}:{key}": value for field, value in entry["values"].items()})
        rows |= rows_of(q)
        members.append(q["title"])
    return {"answers": answers, "rows": rows, "members": members, "count": read["answers"],
            "problems": read["problems"]}


def check_unchanged(sources: list[dict], rejected: list[dict], rows: set[str]):
    """Row keys are positions, so the rows being corrected must still be what they were."""
    current = {}
    for spec in sources:
        current.update(read_rows(SourceSpec(**spec))[1])
    for r in rejected:
        if r["row_key"] in rows and current.get(r["row_key"]) != r["row"]:
            raise ValueError("The old data has changed since this run. Start a new run instead.")
