"""What a person says about a member with a missing or unusable value.

Typed values are checked like source values. They are never guessed or filled in by code.
"""
import csv
import io

from .engine import HOLD, KEEP, LEAVE_BLANK, STOP
from .profiling import EMAIL
from .schema import FIELD
from . import transforms as t

STOP_RUN = "stop_run"
MAX_TEXT = 100


def label(field: str) -> str:
    return field.replace("_", " ")


def check_value(field: str, text: str) -> str:
    """Return the value to store. Raise ValueError, in plain words, if it cannot be used."""
    spec = FIELD[field]
    value = t.trim(text)
    if not value or len(value) > MAX_TEXT or value.startswith("!"):
        raise ValueError(f"Type a {label(field)}.")
    if spec.type == "phone":
        phone = t.normalise_phone(value)
        if not (phone.isdigit() and len(phone) == 10 and len(set(phone)) > 1):
            raise ValueError(f"'{value}' is not a 10-digit phone number.")
        return phone
    if spec.type == "email" and not EMAIL.match(value):
        raise ValueError(f"'{value}' is not an email address.")
    if spec.type == "date":
        parsed = t.parse_date(value, None)
        if parsed is t.AMBIGUOUS:
            raise ValueError(f"'{value}' could be read two ways. Write it as YYYY-MM-DD.")
        if len(parsed) != 10 or parsed[4] != "-":
            raise ValueError(f"'{value}' is not a real date. Write it as YYYY-MM-DD.")
        return parsed
    if spec.type == "category":
        if value.casefold() not in spec.allowed:
            raise ValueError(f"The {label(field)} must be one of: {', '.join(spec.allowed)}.")
        return value.casefold()
    return value


def _parts(key: str) -> tuple[str, str, set[str]]:
    """(kind, field, source rows) of a member answer key."""
    kind, _, rest = key.partition(":")
    field = ""
    if kind == "fix":
        field, _, rest = rest.partition(":")
    return kind, field, set(rest.split("+"))


def check_answers(questions: list[dict], given: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Split answers into those that can be saved and plain-word reasons for the rest.

    An empty value takes an earlier member answer back.
    """
    cards = {q["id"]: {o["value"] for o in q["options"]} for q in questions if q["type"] != "gap"}
    members = {q["id"].removeprefix("gap:"): q for q in questions if q["type"] == "gap"}
    accepted, errors = {}, []
    for key, value in given.items():
        if key in cards:
            if value in cards[key]:
                accepted[key] = value
            else:
                errors.append("Pick one of the offered choices.")
            continue
        if key == STOP_RUN and value == STOP:
            accepted[key] = value
            continue
        kind, _, rest = key.partition(":")
        field = ""
        if kind == "fix":
            field, _, rest = rest.partition(":")
        member = members.get(rest)
        if kind not in ("fix", "hold", "keep") or member is None:
            errors.append("That member is no longer on the list. Refresh the page.")
            continue
        problems = {p["field"]: p for p in member["problems"]}
        who = member["title"]
        if value == "":
            accepted[key] = value
        elif kind == "hold" and value == HOLD:
            accepted[key] = value
        elif kind == "keep" and value == KEEP and "keep" in problems.get("join_date", {}).get("choices", []):
            accepted[key] = value
        elif kind == "fix" and field in problems:
            if value == LEAVE_BLANK:
                if "blank" in problems[field]["choices"]:
                    accepted[key] = value
                else:
                    errors.append(f"{who}: the {label(field)} cannot be left blank.")
                continue
            try:
                accepted[key] = check_value(field, value)
            except ValueError as err:
                errors.append(f"{who}: {err}")
        else:
            errors.append(f"{who}: that answer does not fit this member.")
    return accepted, errors


def merge_answers(answers: dict[str, str], new: dict[str, str]) -> dict[str, str]:
    """A new member answer replaces earlier ones about the same thing for any of the same rows."""
    out = dict(answers)
    for key, value in new.items():
        if key == STOP_RUN:
            continue
        kind, field, rows = _parts(key)
        if kind in ("fix", "hold", "keep"):
            for old in list(out):
                old_kind, old_field, old_rows = _parts(old)
                if (old_kind, old_field) == (kind, field) and old_rows & rows:
                    del out[old]
        if value:
            out[key] = value
    return out


# ---- the spreadsheet a gym fills in ----
HOLD_WORD, KEEP_WORD, BLANK_WORD = "HOLD BACK", "KEEP AS IS", "LEAVE BLANK"
HEADER = ["member", "name", "phone", "field", "what is wrong", "source says", "you can write", "answer"]
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(cell: str) -> str:
    """Source text is untrusted: stop a spreadsheet program running it as a formula."""
    return "'" + cell if cell.startswith(FORMULA_STARTS) else cell


def _can_write(problem: dict) -> str:
    kind = problem["type"]
    if kind == "date":
        options = ["a date as YYYY-MM-DD"]
    elif kind == "phone":
        options = ["a 10-digit number"]
    elif kind == "category":
        options = [", ".join(problem["allowed"])]
    else:
        options = [f"the {label(problem['field'])}"]
    if "keep" in problem["choices"]:
        options.append(KEEP_WORD)
    if "blank" in problem["choices"]:
        options.append(BLANK_WORD)
    return " / ".join([*options, HOLD_WORD])


def to_csv(questions: list[dict]) -> str:
    """One line per member and field. Saved answers are filled in so they can be changed."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(HEADER)
    for q in questions:
        if q["type"] != "gap":
            continue
        who = q["examples"][0] if q["examples"] else {}
        for p in q["problems"]:
            if q["held"]:
                answer = HOLD_WORD
            elif "keep" in p["choices"] and q["kept"]:
                answer = KEEP_WORD
            else:
                answer = BLANK_WORD if p["answer"] == LEAVE_BLANK else p["answer"]
            writer.writerow([safe_cell(str(c)) for c in (
                q["id"].removeprefix("gap:"), who.get("name", ""), who.get("phone", ""), p["field"],
                p["message"], p["value"], _can_write(p), answer)])
    return out.getvalue()


def read_csv(questions: list[dict], text: str) -> dict:
    """What a filled spreadsheet says, per member. Saves nothing.

    Returns {"members": {gap id: {"values", "keep", "hold"}}, "answers": count, "problems": [text]}.
    """
    text = text.lstrip("﻿")
    if "�" in text:
        raise ValueError("Some characters could not be read. Save the file as 'CSV UTF-8' and upload it again.")
    first = text.split("\n", 1)[0]
    reader = csv.DictReader(io.StringIO(text, newline=""),
                            delimiter=";" if first.count(";") > first.count(",") else ",")
    columns = {(name or "").strip().casefold(): name for name in reader.fieldnames or []}
    if not {"member", "field", "answer"} <= set(columns):
        raise ValueError("This is not the gap list: it needs the columns member, field and answer.")

    listed = {q["id"].removeprefix("gap:"): q for q in questions if q["type"] == "gap"}
    members: dict[str, dict] = {}
    problems, count = [], 0
    for line, row in enumerate(reader, 2):
        cells = {name: (row.get(columns[name]) or "").strip().lstrip("'").strip()
                 for name in ("member", "field", "answer")}
        rows, field, answer = cells["member"], cells["field"], cells["answer"]
        if not answer:
            continue
        gap = listed.get(rows)
        problem = gap and next((p for p in gap["problems"] if p["field"] == field), None)
        if not problem:
            problems.append(f"Line {line}: '{rows}' with field '{field}' is not on the current list.")
            continue
        entry = members.get(gap["id"], {"values": {}, "keep": False, "hold": False})
        word = " ".join(answer.upper().split())
        who = f"Line {line}, {gap['title']}"
        if word == HOLD_WORD:
            entry["hold"] = True
        elif word == KEEP_WORD:
            if "keep" not in problem["choices"]:
                problems.append(f"{who}: {KEEP_WORD} is only for a join date in the future.")
                continue
            entry["keep"] = True
        elif word == BLANK_WORD:
            if "blank" not in problem["choices"]:
                problems.append(f"{who}: the {label(field)} cannot be left blank.")
                continue
            entry["values"][field] = LEAVE_BLANK
        else:
            try:
                entry["values"][field] = check_value(field, answer)
            except ValueError as err:
                hint = (" A spreadsheet program may have rewritten it: type it like 3 Apr 2025."
                        if FIELD[field].type == "date" else "")
                problems.append(f"{who}: {err}{hint}")
                continue
        members[gap["id"]] = entry
        count += 1
    return {"members": members, "answers": count, "problems": problems}
