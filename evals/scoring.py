"""Row-level scoring taken from the answer key alone, so it does not trust the code under test."""
from ferry.engine import Result
from ferry.schema import FIELD

from .metrics import clean

ALWAYS_UNLOADABLE = {"bad_phone", "future_join_date", "unreadable"}


def should_reject(row: dict) -> bool:
    tags = row["tags"]
    if ALWAYS_UNLOADABLE & set(tags) or any(t.startswith("missing_") for t in tags):
        return True
    return "unknown_status" in tags and not row["expected"]["status"]


def row_passes(result: Result, truth: dict) -> dict[str, bool]:
    """Did each source row end up where it should, with the right values?"""
    rows = truth["rows"]
    people: dict[str, set] = {}
    for key, row in rows.items():
        people.setdefault(row["person"], set()).add(key)
    rejected = {k for r in result.rejected for k in r.source_keys}
    record_of = {k: r for r in result.records for k in r.source_keys}
    out = {}
    for key, row in rows.items():
        if should_reject(row):
            out[key] = key in rejected and key not in record_of
            continue
        record = record_of.get(key)
        if record is None or set(record.source_keys) != people[row["person"]]:
            out[key] = False
            continue
        fields = {f for k in people[row["person"]] for f in rows[k]["expected"] if f in FIELD}
        good = True
        for field in fields:
            if "name_variant" in row["tags"] and field == "first_name":
                continue
            want = truth["people"][row["person"]].get(field, "")
            good &= clean(record.data.get(field, "")) == clean(want)
        out[key] = good
    return out


def loaded_wrong(result: Result, passes: dict[str, bool]) -> int:
    """Source rows that reached the new system when they should not have, or reached it wrong."""
    return sum(not passes[k] for r in result.records for k in r.source_keys)


def needs_person(row: dict) -> bool:
    """Rows a careful migration has to put in front of someone."""
    tags = set(row["tags"])
    return bool(tags & {"shared_phone", "name_variant", "unknown_status", "unknown_plan",
                        "future_join_date", "unreadable"}) or any(t.startswith("missing_") for t in tags)
