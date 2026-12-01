"""Turn stored run records into what the screens show, in plain words."""
import os
import sqlite3

from . import corrections, transforms
from .agent.service import RunService
from .engine import category_match
from .plan import Plan
from .schema import FIELD, FIELDS, FULL_NAME
from .sources import SourceSpec, read_rows

TOOL_WORDS = {
    "legacy-db.list_tables": "Listed the old database tables",
    "legacy-db.describe_table": "Read the table's columns",
    "legacy-db.sample_rows": "Sampled database rows",
    "legacy-db.profile_column": "Profiled a column",
    "files.list_files": "Listed the files",
    "files.read_schema": "Read the file's columns",
    "files.sample_rows": "Sampled file rows",
    "target.get_schema": "Read the new system's fields",
    "target.stage_batch": "Staged a batch (not yet written)",
    "target.commit_batch": "Wrote a batch",
    "target.undo_run": "Undid the run",
    "validator.list_rules": "Read the validation rules",
    "validator.validate_batch": "Checked a batch",
}
STEP_WORDS = {
    "inspect": "Inspect sources", "profile": "Profile data", "map": "Propose mapping",
    "make plan": "Build the plan", "review mapping": "Mapping review", "find questions": "Find unclear cases",
    "ask": "Your answers", "dry run": "Dry run", "self correct": "Revise the plan", "approve": "Approval",
    "load": "Load a batch", "reconcile": "Count check", "resumed": "Resumed",
    "skipped repeated batch": "Skipped a batch that was already written", "count check": "Count check result",
    "map columns": "Asked the model for rules", "revise plan": "Asked the model to revise rules",
    "approved mapping": "You approved the mapping", "answered questions": "You answered",
    "approved load": "You approved the load", "rejected load": "You rejected the load",
    "went back to edit": "You went back to the mapping", "reopened answers": "You reopened your answers",
    "approved undo": "You confirmed the undo", "uploaded corrections": "You uploaded corrections",
}


def _price(tokens_in, tokens_out) -> dict:
    price_in = float(os.environ.get("FERRY_PRICE_INPUT_PER_M") or 0)
    price_out = float(os.environ.get("FERRY_PRICE_OUTPUT_PER_M") or 0)
    return {"price_set": bool(price_in or price_out),
            "cost": round((tokens_in * price_in + tokens_out * price_out) / 1e6, 4)}


def usage(service: RunService, run_id: str) -> dict:
    used = service.store.usage(run_id)
    return {**used, **_price(used["tokens_in"], used["tokens_out"])}


def summary(service: RunService, run: dict) -> dict:
    return {
        "id": run["id"], "created": run["created"], "status": run["status"], "stage": run["stage"],
        "parent": run["parent"],
        "sources": [SourceSpec(**s).label for s in run["sources"]], "report": run["report"],
        "usage": usage(service, run["id"]), "error": run["error"]}


def _corrections(service: RunService, run: dict) -> dict | None:
    """What a finished original run can still take from the gym, and what it already has."""
    if run["parent"]:
        return None
    followups = [{"id": c["id"], "status": c["status"],
                  "loaded": c["report"]["loaded"] if c["report"] else None}
                 for c in service.store.followups(run["id"])]
    members = service.correctable(run["id"])
    if not members and not followups:
        return None
    left = len(service.store.rejected(run["id"])) - len(service.added_later(run["id"]))
    fillable = sum(len(corrections.rows_of(q)) for q in members)
    return {"members": len(members), "rows_left_out": left, "other_rows": left - fillable,
            "followups": followups}


def value_matches(service: RunService, run: dict) -> list[dict]:
    """Every status and plan word in the sources with what the plan turns it into, for a person to check."""
    plan = service.store.latest_plan(run["parent"] or run["id"])
    if not plan:
        return []
    rules = [(r, r.op("map_category")) for r in Plan.model_validate(plan).rules if r.target in FIELD]
    rules = [(r, op) for r, op in rules if op]
    try:
        data = {s.id: read_rows(s)[1] for s in (SourceSpec(**s) for s in run["sources"])}
    except (OSError, sqlite3.Error, ValueError):
        if run["status"] == "waiting" and run["stage"] == "mapping":
            raise  # nobody may confirm a mapping without seeing its value matches
        return []
    out = []
    for rule, op in rules:
        found: dict[str, list] = {}
        for _, row in data.get(rule.source, []):
            value = transforms.trim(row.get(rule.column, ""))
            if value:
                found.setdefault(transforms.category_key(value), [value, 0])[1] += 1
        allowed = FIELD[rule.target].allowed or []
        out += [{"source": rule.source, "column": rule.column, "field": rule.target, "value": value, "rows": rows,
                 "becomes": category_match(op, rule.target, value), "same_word": key in allowed,
                 "allowed": allowed} for key, (value, rows) in found.items()]
    return sorted(out, key=lambda m: (m["becomes"] is not None, m["field"], m["source"], m["value"].casefold()))


def run_view(service: RunService, run: dict) -> dict:
    store, run_id = service.store, run["id"]
    profiles = store.profiles(run_id)
    mapping = []
    for m in store.mappings(run_id):
        column = next((c for c in profiles[m["source"]]["profile"]["columns"] if c["name"] == m["column_name"]), None)
        mapping.append({
            "source": m["source"], "column": m["column_name"], "target": m["target"], "reason": m["reason"],
            "confidence": m["confidence"], "origin": m["origin"], "remembered": m["remembered"],
            "samples": column["samples"][:3] if column else [], "blank": column["blanks"] if column else 0})
    batches = store.batches(run_id)
    done = sum(b["status"] == "loaded" for b in batches)
    wrote = bool(service.target.committed_batches(run_id))
    specs = [SourceSpec(**s) for s in run["sources"]]
    return {
        **summary(service, run),
        "model": run["model"], "resumed": run["resumed"],
        "source_labels": {s.id: s.label for s in specs},
        "profiles": {sid: {"rows": p["profile"]["rows"],
                           "columns": [c["name"] for c in p["profile"]["columns"]],
                           "sample": p["samples"],
                           "duplicate_phones": p["profile"]["duplicate_phone_groups"]}
                     for sid, p in profiles.items()},
        "fields": [{"value": f.name, "label": f.name.replace("_", " ").capitalize(), "required": f.required}
                   for f in FIELDS] + [{"value": FULL_NAME, "label": "Full name (split in two)", "required": False}],
        "mapping": mapping,
        "value_matches": value_matches(service, run) if mapping else [],
        "questions": store.questions(run_id),
        "dry_run": run["dry_run"],
        "rejected": store.rejected(run_id),
        "plan_notes": store.plan_notes(run_id),
        "load": {"done": done, "total": len(batches)},
        "corrections": _corrections(service, run),
        "downloads": [name for name, ready in (
            ("left-out", bool(store.rejected(run_id)) and wrote),
            ("members", wrote),
            ("report", bool(run["report"]))) if ready],
        "can_resume": run["status"] in ("interrupted", "failed") and not run["report"],
        "can_undo": wrote and run["status"] not in ("running", "undone"),
    }


def trace_view(service: RunService, run_id: str) -> dict:
    events = []
    for e in service.store.trace(run_id):
        words = TOOL_WORDS if e["kind"] == "tool" else STEP_WORDS
        events.append({
            "seq": e["seq"], "time": e["created"], "kind": e["kind"],
            "label": words.get(e["name"], e["name"]), "status": e["status"],
            "ms": e["duration_ms"], "tokens": e["tokens_in"] + e["tokens_out"]})
    return {"events": events, "usage": usage(service, run_id)}
