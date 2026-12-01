"""One node per step. Nodes that pause (interrupt) have no side effects before the pause."""
import os
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from ..config import BATCH_SIZE
from .. import corrections, gaps
from ..engine import STOP, apply_plan
from ..llm import Model
from ..mcp_client import ToolFailed, call
from ..mcp_servers import files, legacy_db
from ..mcp_servers import target as target_server
from ..mcp_servers import validator as validator_server
from ..mcp_servers.target import DUPLICATE
from ..plan import Plan, plan_hash
from ..profiling import profile_source
from ..schema import FIELD_NAMES, FULL_NAME
from ..sources import SourceSpec, read_rows
from ..store import Store
from ..target import TargetStore, dataset_hash
from ..tracing import Tracer
from .. import approval
from . import mapper

MAX_STEPS = 200
MAX_REVISIONS = 2
MAX_TOKENS = 200_000
FORMAT_FAILURE_SHARE = 0.15


class RunStopped(Exception):
    pass


class State(TypedDict, total=False):
    run_id: str
    sources: list[dict]
    options: dict  # {"memory": bool, "self_correct": bool}
    reply: dict
    plan: dict
    answers: dict
    revisions: int
    steps: int
    approved: dict | None
    format_failures: dict
    review: bool  # the person asked to look at their answers again
    only: list[str]  # corrections run: the source rows being corrected
    settled: list[str]  # corrections run: decisions taken in the original run
    next_batch: int
    outcome: str


class Context:
    """Everything the steps need that is not saved state."""

    def __init__(self, store: Store, target: TargetStore, model: Model):
        self.store, self.target, self.model = store, target, model

    def tracer(self, state) -> Tracer:
        return Tracer(self.store, state["run_id"])


def specs(state) -> list[SourceSpec]:
    return [SourceSpec(**s) for s in state["sources"]]


def read_all(state) -> dict:
    return {s.id: read_rows(s) for s in specs(state)}


def current_plan(state) -> Plan:
    return Plan.model_validate(state["plan"])


def applied(state):
    """Apply the plan; a corrections run keeps only the rows it corrects."""
    result = apply_plan(current_plan(state), read_all(state), state["answers"])
    if state.get("only"):
        return corrections.narrow(result, set(state["only"]), set(state["settled"]))
    return result


def ask_model(ctx: Context, state, name: str, system: str, user: str) -> dict:
    used = ctx.store.usage(state["run_id"])
    if used["tokens_in"] + used["tokens_out"] >= MAX_TOKENS:
        raise RunStopped(f"This run reached its limit of {MAX_TOKENS} model tokens.")
    with ctx.tracer(state).span("model", name, {"system": system, "user": user}) as span:
        reply = ctx.model.complete_json(system, user)
        span.output, span.model = reply.data, reply.model
        span.tokens_in, span.tokens_out = reply.tokens_in, reply.tokens_out
    return reply.data


# ---------------------------------------------------------------- steps

def inspect(ctx: Context, state: State):
    tracer = ctx.tracer(state)
    for spec in specs(state):
        if spec.table:
            server = legacy_db.build(spec.path)
            call(server, "list_tables", {}, tracer)
            call(server, "describe_table", {"table": spec.table}, tracer)
            call(server, "sample_rows", {"table": spec.table, "limit": 5}, tracer)
        else:
            path = Path(spec.path)
            server = files.build(str(path.parent))
            call(server, "list_files", {}, tracer)
            call(server, "read_schema", {"file": path.name}, tracer)
            call(server, "sample_rows", {"file": path.name, "limit": 5}, tracer)
    tool_target = target_server.build(ctx.target.path)
    call(tool_target, "get_schema", {}, tracer)
    call(validator_server.build(), "list_rules", {}, tracer)
    return {}


def profile(ctx: Context, state: State):
    tracer = ctx.tracer(state)
    for spec in specs(state):
        columns, rows = read_rows(spec)
        summary = profile_source(spec.id, columns, rows)
        if spec.table:
            server = legacy_db.build(spec.path)
            for i, column in enumerate(columns):
                result = call(server, "profile_column", {"table": spec.table, "column": column}, tracer,
                              summary={"column": column})
                summary.columns[i] = type(summary.columns[i]).model_validate(result)
        ctx.store.save_profile(state["run_id"], spec.id, summary.model_dump(), [r for _, r in rows[:5]])
    return {}


def map_columns(ctx: Context, state: State):
    profiles = ctx.store.profiles(state["run_id"])
    remembered = ctx.store.remembered_mappings() if state["options"].get("memory", True) else {}
    reply = ask_model(ctx, state, "map columns", mapper.SYSTEM, mapper.build_prompt(profiles, remembered))
    return {"reply": reply}


def make_plan(ctx: Context, state: State):
    run_id = state["run_id"]
    remembered = ctx.store.remembered_mappings() if state["options"].get("memory", True) else {}
    plan = mapper.to_plan(state["reply"], ctx.store.profiles(run_id), remembered)
    ctx.store.save_mappings(run_id, [r.model_dump() for r in plan.rules], remembered, approved=False)
    ctx.store.save_plan(run_id, plan.version, plan_hash(plan, {}), plan.model_dump(), "")
    return {"plan": plan.model_dump(), "answers": {}, "revisions": 0}


def review_mapping(ctx: Context, state: State):
    decision = interrupt({"kind": "mapping"})
    run_id = state["run_id"]
    plan = current_plan(state)
    profiles = ctx.store.profiles(run_id)
    edits = decision.get("edits") or []
    for edit in edits:
        rule = plan.rule(edit.get("source"), edit.get("column"))
        target = edit.get("target") or None
        if not rule or (target and target not in FIELD_NAMES and target != FULL_NAME):
            continue
        if rule.target == target:
            continue
        column = next(c for c in profiles[rule.source]["profile"]["columns"] if c["name"] == rule.column)
        rule.ops = mapper.ops_for_edit(target, column, rule)
        rule.target, rule.origin, rule.reason = target, "user", "You chose this."
    edited = {(e.get("source"), e.get("column")) for e in edits}
    chosen = decision.get("values") or []
    for choice in chosen:
        rule = plan.rule(choice.get("source"), choice.get("column"))
        op = rule.op("map_category") if rule else None
        if op and (rule.source, rule.column) not in edited:
            mapper.set_match(op, choice["value"], choice.get("becomes"))
    plan.version += 1
    remembered = {f"{m['source']}.{m['column_name']}": m["remembered"]
                  for m in ctx.store.mappings(run_id) if m["remembered"]}
    ctx.store.save_mappings(run_id, [r.model_dump() for r in plan.rules], remembered, approved=True)
    ctx.store.save_plan(run_id, plan.version, plan_hash(plan, state["answers"]), plan.model_dump(), "")
    ctx.tracer(state).event("user", "approved mapping", {"changes": len(edits), "value_changes": len(chosen)})
    return {"plan": plan.model_dump(), "approved": None}


def find_questions(ctx: Context, state: State):
    answers = state["answers"]
    result = applied(state)
    ctx.store.save_questions(state["run_id"], [q.model_dump() for q in result.questions])
    ctx.store.save_answers(state["run_id"], answers)
    waiting = result.unanswered(answers)
    failing = _failing_fields(result)
    if any(q.type != "gap" for q in waiting):
        outcome = "ask"
    elif (failing and state["options"].get("self_correct", True)
          and state.get("revisions", 0) < MAX_REVISIONS):
        outcome = "revise"  # fix the rules before asking a person to fill in what the rules broke
    elif waiting or state.get("review"):
        outcome = "ask"
    else:
        outcome = "ready"
    return {"outcome": outcome, "format_failures": failing}


def ask(ctx: Context, state: State):
    given = interrupt({"kind": "questions"})
    accepted, _ = gaps.check_answers(ctx.store.questions(state["run_id"]), given.get("answers") or {})
    answers = gaps.merge_answers(state["answers"], accepted)
    ctx.store.save_answers(state["run_id"], accepted)
    ctx.tracer(state).event("user", "answered questions", {"count": len(accepted)})
    if accepted.get(gaps.STOP_RUN) == STOP:
        return {"answers": answers, "outcome": "stopped"}
    return {"answers": answers, "outcome": "answered", "review": False}


def dry_run(ctx: Context, state: State):
    run_id, tracer = state["run_id"], ctx.tracer(state)
    plan, answers = current_plan(state), state["answers"]
    data = read_all(state)
    result = applied(state)
    if result.pending:
        raise RunStopped("Some rows are still waiting for an answer.")

    records = [r.data for r in result.records]
    batches = [records[i:i + BATCH_SIZE] for i in range(0, len(records), BATCH_SIZE)]
    ctx.target.clear_staging(run_id)
    digest_of_plan = plan_hash(plan, answers)
    server = target_server.build(ctx.target.path)
    staged = []
    for number, batch in enumerate(batches, 1):
        reply = call(server, "stage_batch", {"run_id": run_id, "batch_no": number,
                                             "plan_hash": digest_of_plan, "records": batch},
                     tracer, summary={"batch_no": number, "rows": len(batch)})
        staged.append({"batch_no": number, "idempotency_key": reply["idempotency_key"], "rows": len(batch)})
    ctx.store.set_batches(run_id, staged)
    checker = validator_server.build()
    exceptions = [r.approved for r in result.records]
    invalid = 0
    for number, batch in enumerate(batches):
        approved = exceptions[number * BATCH_SIZE:(number + 1) * BATCH_SIZE]
        invalid += len(call(checker, "validate_batch", {"records": batch, "approved": approved}, tracer,
                            summary={"rows": len(batch)})["failed"])
    if invalid:
        raise RunStopped(f"{invalid} staged rows failed validation. Nothing was loaded.")

    raw_rows = {key: row for _, rows in data.values() for key, row in rows}
    ctx.store.set_rejected(run_id, [
        {"row_key": key, "reasons": r.reasons, "row": raw_rows[key]}
        for r in result.rejected for key in r.source_keys])
    existing = {m["match_key"]: m for m in ctx.target.members()}
    diff, counts = [], {"insert": 0, "update": 0, "unchanged": 0}
    for record in result.records:
        old = existing.get(record.key)
        changes = {k: v for k, v in record.data.items() if old and (old[k] or "") != v}
        action = "insert" if not old else "update" if changes else "unchanged"
        counts[action] += 1
        diff.append({"rows": record.source_keys, "action": action, "before": record.raw,
                     "after": record.data, "typed": record.typed, "approved": record.approved,
                     "stored": {k: old[k] or "" for k in changes} if old else {}})
    ctx.store.update_run(run_id, dry_run={
        "source_rows": result.total_rows, "loaded": result.loaded, "merged": result.merged,
        "rejected": result.rejected_rows, "actions": counts, "records": diff,
        "plan_hash": digest_of_plan, "dataset_hash": dataset_hash(batches)})
    return {"approved": None}


def _failing_fields(result) -> dict:
    """Fields where so many values fail that the rules, not the data, are likely wrong."""
    failing = {}
    for field, count in result.format_failures.items():
        seen = result.values_seen.get(field, 0)
        if count > 3 and seen and count / seen > FORMAT_FAILURE_SHARE:
            failing[field] = {"failed": count, "of": seen, "examples": result.format_examples.get(field, [])}
    return failing


def self_correct(ctx: Context, state: State):
    run_id = state["run_id"]
    plan = current_plan(state)
    reply = ask_model(ctx, state, "revise plan", mapper.SYSTEM,
                      mapper.build_revision_prompt(plan, state["format_failures"]))
    revised = mapper.apply_revision(plan, reply, ctx.store.profiles(run_id))
    fields = ", ".join(f.replace("_", " ") for f in state["format_failures"])
    ctx.store.save_plan(run_id, revised.version, plan_hash(revised, state["answers"]), revised.model_dump(),
                        f"Ferry revised the plan because too many values failed: {fields}.")
    return {"plan": revised.model_dump(), "revisions": state["revisions"] + 1}


def approve(ctx: Context, state: State):
    decision = interrupt({"kind": "approval"})
    run_id = state["run_id"]
    shown = ctx.store.run(run_id)["dry_run"]
    action = decision.get("action")
    current = plan_hash(current_plan(state), state["answers"])
    if action == "approve" and decision.get("plan_hash") == current == shown["plan_hash"]:
        ctx.store.add_approval(run_id, "approve", current, shown["dataset_hash"])
        ctx.tracer(state).event("user", "approved load", {"rows": shown["loaded"]})
        return {"approved": {"plan_hash": current, "dataset_hash": shown["dataset_hash"]},
                "next_batch": 1, "outcome": "approved"}
    if action == "reject":
        ctx.store.add_approval(run_id, "reject", current, shown["dataset_hash"])
        ctx.target.clear_staging(run_id)
        ctx.tracer(state).event("user", "rejected load")
        return {"outcome": "rejected"}
    if action == "edit" and not state.get("only"):
        ctx.target.clear_staging(run_id)
        ctx.tracer(state).event("user", "went back to edit")
        return {"outcome": "edit"}
    if action == "reanswer":
        ctx.target.clear_staging(run_id)
        ctx.tracer(state).event("user", "reopened answers")
        return {"outcome": "reanswer", "review": True}
    return {"outcome": "void"}


def load(ctx: Context, state: State):
    run_id, number = state["run_id"], state["next_batch"]
    batches = ctx.store.batches(run_id)
    if not batches:
        return {"next_batch": number, "outcome": "loaded"}
    batch = batches[number - 1]
    granted = state["approved"]
    token = approval.sign("commit", run_id, granted["plan_hash"], granted["dataset_hash"])
    try:
        result = call(target_server.build(ctx.target.path), "commit_batch",
                      {"run_id": run_id, "batch_no": number,
                       "idempotency_key": batch["idempotency_key"], "approval_token": token},
                      ctx.tracer(state))
        status = "loaded"
    except ToolFailed as err:
        if not str(err).startswith(DUPLICATE):
            raise
        result, status = {"note": "already loaded before the interruption"}, "loaded"
        ctx.tracer(state).event("step", "skipped repeated batch", {"batch_no": number})
    if os.environ.get("FERRY_CRASH_AFTER_BATCH") == str(number):
        os._exit(70)  # test hook: die after the write, before the step is saved
    ctx.store.mark_batch(run_id, number, status, result)
    ctx.store.update_run(run_id, load={"done": number, "total": len(batches)})
    return {"next_batch": number + 1, "outcome": "loaded" if number == len(batches) else "loading"}


def reconcile(ctx: Context, state: State):
    run_id = state["run_id"]
    shown = ctx.store.run(run_id)["dry_run"]
    source_rows = (len(state["only"]) if state.get("only")
                   else sum(len(rows) for _, rows in read_all(state).values()))
    written = ctx.target.writes(run_id)
    loaded = len(written)
    rejected = len(ctx.store.rejected(run_id))
    merged = shown["merged"]
    gap = source_rows - (loaded + merged + rejected)
    report = {"source_rows": source_rows, "loaded": loaded, "merged": merged, "rejected": rejected,
              "gap": gap, "passed": gap == 0 and loaded == shown["loaded"],
              "inserted": sum(w["op"] == "insert" for w in written),
              "updated": sum(w["op"] == "update" for w in written),
              "unchanged": sum(w["op"] == "unchanged" for w in written)}
    ctx.store.update_run(run_id, report=report)
    ctx.tracer(state).event("step", "count check", report)
    return {"outcome": "done" if report["passed"] else "mismatch"}


# ---------------------------------------------------------------- wiring

STAGE = {"inspect": "sources", "profile": "sources", "map": "mapping", "make_plan": "mapping",
         "review_mapping": "mapping", "find_questions": "questions", "ask": "questions",
         "dry_run": "dry_run", "self_correct": "questions", "approve": "dry_run",
         "load": "load", "reconcile": "load"}


def build_graph(ctx: Context, checkpointer):
    def node(name, fn):
        def run(state: State):
            steps = state.get("steps", 0) + 1
            if steps > MAX_STEPS:
                raise RunStopped(f"This run reached its limit of {MAX_STEPS} steps.")
            ctx.store.update_run(state["run_id"], stage=STAGE[name])
            with ctx.tracer(state).span("step", name.replace("_", " ")) as span:
                update = fn(ctx, state)
                span.output = {"outcome": update.get("outcome")} if update.get("outcome") else None
            return {**update, "steps": steps}
        return run

    graph = StateGraph(State)
    for name, fn in [("inspect", inspect), ("profile", profile), ("map", map_columns),
                     ("make_plan", make_plan), ("review_mapping", review_mapping),
                     ("find_questions", find_questions), ("ask", ask), ("dry_run", dry_run),
                     ("self_correct", self_correct), ("approve", approve), ("load", load),
                     ("reconcile", reconcile)]:
        graph.add_node(name, node(name, fn))

    # A corrections run starts from the original run's plan: nothing is inspected or asked of the model again.
    graph.add_conditional_edges(START, lambda s: "find_questions" if s.get("only") else "inspect",
                                ["find_questions", "inspect"])
    graph.add_edge("inspect", "profile")
    graph.add_edge("profile", "map")
    graph.add_edge("map", "make_plan")
    graph.add_edge("make_plan", "review_mapping")
    graph.add_edge("review_mapping", "find_questions")
    graph.add_conditional_edges(
        "find_questions",
        lambda s: {"ask": "ask", "revise": "self_correct"}.get(s["outcome"], "dry_run"),
        ["ask", "self_correct", "dry_run"])
    graph.add_conditional_edges("ask", lambda s: END if s["outcome"] == "stopped" else "find_questions",
                                [END, "find_questions"])
    graph.add_edge("dry_run", "approve")
    graph.add_edge("self_correct", "find_questions")
    graph.add_conditional_edges(
        "approve",
        lambda s: {"approved": "load", "rejected": END, "edit": "review_mapping",
                   "reanswer": "find_questions"}.get(s["outcome"], "approve"),
        ["load", END, "review_mapping", "find_questions", "approve"])
    graph.add_conditional_edges("load", lambda s: "reconcile" if s["outcome"] == "loaded" else "load",
                                ["reconcile", "load"])
    graph.add_edge("reconcile", END)
    return graph.compile(checkpointer=checkpointer)
