"""The sheets a person can take away after a load: left-out rows, loaded members and the run report.

Read only. Built from what is already stored; nothing is worked out again.
"""
import csv
import io
import json
import time

from .agent.service import RunService
from .engine import match_key
from .gaps import label, safe_cell
from .report import usage
from .schema import FIELD_NAMES
from .sources import SourceSpec


def _csv(header: list[str], rows: list[list]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([safe_cell(str(c)) for c in header])
    writer.writerows([safe_cell("" if c is None else str(c)) for c in row] for row in rows)
    return out.getvalue()


def _when(stamp: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))


def left_out(service: RunService, run: dict) -> str:
    """Every source row that was not loaded, with the reason and the row as the source has it."""
    labels = {s.id: s.label for s in (SourceSpec(**s) for s in run["sources"])}
    rejected = service.store.rejected(run["id"])
    columns = list(dict.fromkeys(c for r in rejected for c in r["row"]))
    later = service.added_later(run["id"])
    return _csv(["source", "row", "why left out", "now", *columns], [
        [labels.get(r["row_key"].split(":")[0], ""), r["row_key"], " ".join(r["reasons"]),
         f"added later by corrections run {later[r['row_key']]}" if r["row_key"] in later else "still left out",
         *[r["row"].get(c, "") for c in columns]]
        for r in rejected])


def loaded_members(service: RunService, run: dict) -> str:
    """Each member this run sent to the new system, and whether that still stands."""
    notes = {match_key(d["after"]): d for d in (run["dry_run"] or {}).get("records", [])}
    undone = run["status"] == "undone"
    now = {"insert": "removed by undo", "update": "earlier values restored", "unchanged": "not changed"}
    did = {"insert": "new member", "update": "updated", "unchanged": "already up to date"}
    rows = []
    for write in service.target.history(run["id"]):
        member = json.loads(write["after"])
        note = notes.get(member["match_key"], {})
        rows.append([
            did[write["op"]], now[write["op"]] if undone else "in the new system",
            " ".join(note.get("rows", [])), *[member[f] for f in FIELD_NAMES],
            ", ".join(label(f) for f in note.get("typed", []))])
    return _csv(["what happened", "now", "source rows", *[label(f) for f in FIELD_NAMES], "typed by a person"],
                rows)


def run_report(service: RunService, run: dict) -> str:
    report, used = run["report"], usage(service, run["id"])
    approvals = service.store.approvals(run["id"])
    items = [
        ("run", run["id"]),
        *([("corrections for run", run["parent"])] if run["parent"] else []),
        ("started", _when(run["created"])),
        *[("source", SourceSpec(**s).label) for s in run["sources"]],
        *[("load approved", _when(a["created"])) for a in approvals if a["action"] == "approve"][-1:],
        *[("undone", _when(a["created"])) for a in approvals if a["action"] == "undo"
          and run["status"] == "undone"][-1:],
        ("state now", "Undone: nothing from this run is left in the new system"
         if run["status"] == "undone" else "Loaded"),
        ("count check", "Passed" if report["passed"] else "Failed"),
        ("source rows", report["source_rows"]),
        ("loaded", report["loaded"]),
        ("merged", report["merged"]),
        ("left out", report["rejected"]),
        ("gap", report["gap"]),
        ("new members", report["inserted"]),
        ("members updated", report["updated"]),
        ("already up to date", report["unchanged"]),
        *([("left-out rows added later by corrections", len(service.added_later(run["id"])))]
          if not run["parent"] else []),
        ("model", run["model"]),
        ("model tokens", used["tokens_in"] + used["tokens_out"]),
        ("seconds of work", used["seconds"]),
        ("cost", used["cost"] if used["price_set"] else "no price set"),
    ]
    return _csv(["item", "value"], [list(i) for i in items])
