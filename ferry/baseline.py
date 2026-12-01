"""Rules-only baseline: a hand-written migration script. No model, no questions.

It guesses where Ferry would ask: dates are day first, a shared phone means the same person,
the first row wins a disagreement.
"""
import re

from . import transforms as t
from .engine import Rejected, Record, Result, SourceData, match_key
from .schema import FIELD_NAMES, FULL_NAME
from .validation import validate_record

SYNONYMS = {
    "first_name": ["fname", "firstname", "givenname", "first"],
    "last_name": ["lname", "lastname", "surname", "last"],
    FULL_NAME: ["fullname", "name", "membername"],
    "phone": ["phone", "mobile", "mph1", "phone1", "cell", "tel"],
    "secondary_phone": ["mph2", "phone2", "altphone"],
    "email": ["email", "eml", "mail"],
    "join_date": ["joindate", "dtjn", "joined", "datejoined"],
    "date_of_birth": ["dob", "birthdate", "dateofbirth"],
    "status": ["status", "statcd", "membershipstatus"],
    "plan": ["plan", "plncd", "package"],
}
CATEGORIES = {
    "status": {"a": "active", "act": "active", "active": "active", "f": "frozen", "frozen": "frozen",
               "c": "cancelled", "can": "cancelled", "cancelled": "cancelled", "canceled": "cancelled"},
    "plan": {"m": "monthly", "monthly": "monthly", "q": "quarterly", "quarterly": "quarterly",
             "y": "annual", "annual": "annual", "yearly": "annual"},
}


def map_columns(columns: list[str]) -> dict[str, str | None]:
    out = {}
    for column in columns:
        name = re.sub(r"[^a-z0-9]", "", column.lower())
        out[column] = next((target for target, names in SYNONYMS.items() if name in names), None)
    return out


def _convert(target: str, value: str) -> str:
    value = t.trim(value)
    if target in ("phone", "secondary_phone"):
        return t.normalise_phone(value)
    if target in ("join_date", "date_of_birth"):
        parsed = t.parse_date(value, "dmy")
        return value if parsed is t.AMBIGUOUS else parsed
    if target in CATEGORIES:
        return CATEGORIES[target].get(value.casefold(), value)
    return value


def run_baseline(sources: SourceData) -> tuple[Result, dict]:
    mapping, rows = {}, []
    for source, (columns, source_rows) in sources.items():
        mapping[source] = map_columns(columns)
        for key, raw in source_rows:
            data, originals = {}, {}
            for column, target in mapping[source].items():
                if not target:
                    continue
                if target == FULL_NAME:
                    data["first_name"], data["last_name"] = t.split_name(raw[column])
                    originals["first_name"] = originals["last_name"] = raw[column]
                else:
                    data[target] = _convert(target, raw[column])
                    originals[target] = raw[column]
            rows.append((key, data, originals))

    groups: dict[str, list] = {}
    for row in rows:
        phone = row[1].get("phone", "")
        groups.setdefault(phone if len(phone) == 10 and phone.isdigit() else row[0], []).append(row)

    result = Result(total_rows=len(rows))
    for group in groups.values():
        keys = [k for k, _, _ in group]
        data = {f: next((d[f] for _, d, _ in group if d.get(f)), "") for f in FIELD_NAMES}
        record = {k: v for k, v in data.items() if v}
        issues = validate_record(record)
        if issues:
            result.rejected.append(Rejected(source_keys=keys, reasons=[i.message for i in issues], data=data))
        else:
            raw = {f: [o[f] for _, _, o in group if o.get(f)] for f in record}
            result.records.append(Record(key=match_key(record), data=record, source_keys=keys, raw=raw))
    return result, mapping
