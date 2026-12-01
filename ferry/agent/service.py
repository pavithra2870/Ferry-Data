"""Start, continue, resume and undo runs. Used by the API, the tests and the evals."""
import logging
import secrets
import sqlite3
import time
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from .. import approval, corrections, gaps, tracing
from ..config import var_dir
from ..llm import Model, ModelError, default_model
from ..mcp_client import ToolFailed, call
from ..mcp_servers import target as target_server
from ..plan import Plan, clashes
from ..schema import FIELD
from ..sources import SourceSpec
from ..store import Store
from ..target import TargetStore
from ..tracing import Tracer
from ..transforms import category_key
from .graph import MAX_REVISIONS, STAGE, Context, RunStopped, build_graph

log = logging.getLogger(__name__)
WAITING = {"mapping": "mapping", "questions": "questions", "approval": "dry_run"}


class RunError(Exception):
    pass


class _LazyModel:
    """Only look for a model key when a step actually needs the model."""

    def __init__(self):
        self._model = None

    @property
    def name(self):
        try:
            return self._real().name
        except ModelError:
            return "not configured"

    def _real(self):
        self._model = self._model or default_model()
        return self._model

    def complete_json(self, system, user):
        return self._real().complete_json(system, user)


class RunService:
    def __init__(self, directory: Path | None = None, model: Model | None = None,
                 target_path: Path | None = None):
        directory = Path(directory or var_dir())
        directory.mkdir(parents=True, exist_ok=True)
        self.store = Store(directory / "ferry.db")
        self.target = TargetStore(target_path or directory / "target.db")
        self.context = Context(self.store, self.target, model or _LazyModel())
        connection = sqlite3.connect(directory / "checkpoints.db", check_same_thread=False, timeout=30)
        self._connection = connection
        self.graph = build_graph(self.context, SqliteSaver(connection))

    def close(self):
        self._connection.close()

    @staticmethod
    def _config(run_id):
        return {"configurable": {"thread_id": run_id}, "recursion_limit": 500}

    def create(self, sources: list[SourceSpec], memory: bool = True, self_correct: bool = True):
        """Return (run_id, graph input). Pass the input to drive()."""
        run_id = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
        dumped = [s.model_dump() for s in sources]
        self.store.create_run(run_id, dumped, self.context.model.name)
        return run_id, {"run_id": run_id, "sources": dumped, "steps": 0,
                        "options": {"memory": memory, "self_correct": self_correct}}

    # ---- corrections ----
    def _open_followup(self, run_id: str) -> dict | None:
        for child in self.store.followups(run_id):
            if child["status"] in ("running", "waiting", "interrupted") or (
                    child["status"] == "failed" and self.target.committed_batches(child["id"])):
                return child
        return None

    def added_later(self, run_id: str) -> dict[str, str]:
        """Source rows left out by this run that a corrections run has since loaded: row -> that run."""
        return {row: child["id"]
                for child in self.store.followups(run_id) if child["status"] == "done"
                for record in child["dry_run"]["records"] for row in record["rows"]}

    def correctable(self, run_id: str) -> list[dict]:
        """Members of a finished run that are still left out and can be filled in."""
        run = self.require(run_id)
        if run["parent"] or run["status"] != "done":
            return []
        left = {r["row_key"] for r in self.store.rejected(run_id)} - set(self.added_later(run_id))
        return [q for q in self.store.questions(run_id)
                if q["type"] == "gap" and corrections.rows_of(q) <= left]

    def read_corrections(self, run_id: str, text: str) -> dict:
        """Check a filled sheet. Saves nothing."""
        members = self.correctable(run_id)
        if not members:
            raise RunError("This run has no left-out members that a sheet can correct.")
        if child := self._open_followup(run_id):
            raise RunError(f"Corrections run {child['id']} is not finished. Finish or reject it first.")
        try:
            read = corrections.read_sheet(members, text)
            corrections.check_unchanged(self.require(run_id)["sources"], self.store.rejected(run_id),
                                        read["rows"])
        except ValueError as err:
            raise RunError(str(err)) from err
        return read

    def create_corrections(self, run_id: str, text: str):
        """Return (new run id, graph input) for the members a filled sheet corrects."""
        read = self.read_corrections(run_id, text)
        if not read["rows"]:
            raise RunError("The sheet has no usable corrections. " + " ".join(read["problems"][:3]))
        run = self.require(run_id)
        values = self.graph.get_state(self._config(run_id)).values
        child = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
        self.store.create_run(child, run["sources"], run["model"], parent=run_id)
        self.store.copy_inspection(run_id, child)
        Tracer(self.store, child).event("user", "uploaded corrections", {"members": len(read["members"])})
        return child, {
            "run_id": child, "sources": run["sources"], "options": {"memory": False, "self_correct": False},
            "plan": values["plan"], "answers": gaps.merge_answers(values["answers"], read["answers"]),
            "only": sorted(read["rows"]), "settled": corrections.card_ids(values["answers"]),
            "revisions": MAX_REVISIONS, "steps": 0}

    def drive(self, run_id: str, graph_input):
        """Run until the graph needs a person, finishes or fails."""
        self.store.update_run(run_id, status="running", error=None)
        try:
            self.graph.invoke(graph_input, self._config(run_id), durability="sync")
        except (RunStopped, ModelError, ToolFailed, ValueError, OSError, sqlite3.Error) as err:
            self.store.update_run(run_id, status="failed", error=str(err))
        except Exception as err:
            log.exception("Run %s failed", run_id)
            self.store.update_run(run_id, status="failed",
                                  error=f"Unexpected problem ({type(err).__name__}). Details are in the server log.")
        else:
            self._settle(run_id)
        finally:
            tracing.flush()

    def _settle(self, run_id):
        snapshot = self.graph.get_state(self._config(run_id))
        waiting = [i.value for task in snapshot.tasks for i in task.interrupts]
        if waiting:
            self.store.update_run(run_id, status="waiting", stage=WAITING[waiting[0]["kind"]])
            return
        outcome = snapshot.values.get("outcome")
        if outcome == "done":
            self.store.update_run(run_id, status="done", stage="load")
        elif outcome == "mismatch":
            self.store.update_run(run_id, status="failed", stage="load",
                                  error="The row counts do not add up. Check the run report, then undo this run.")
        else:
            self.store.update_run(run_id, status=outcome or "failed")

    def start(self, sources, **options) -> str:
        run_id, graph_input = self.create(sources, **options)
        self.drive(run_id, graph_input)
        return run_id

    def answer_input(self, run_id: str, expected: str, value: dict) -> Command:
        """Check the run is waiting for this kind of input before accepting it."""
        run = self.require(run_id)
        snapshot = self.graph.get_state(self._config(run_id))
        waiting = [i.value["kind"] for task in snapshot.tasks for i in task.interrupts]
        if run["status"] != "waiting" or expected not in waiting:
            raise RunError("This run is not waiting for that. Refresh the page to see where it is.")
        if expected == "approval" and value.get("action") == "edit" and run["parent"]:
            raise RunError("A corrections run keeps the original mapping. Use a new run to change it.")
        if expected == "mapping":
            self._check_mapping(snapshot.values["plan"], value.get("edits") or [])
            self._check_matches(snapshot.values["plan"], value.get("values") or [])
        if expected == "questions":
            _, errors = gaps.check_answers(self.store.questions(run_id), value.get("answers") or {})
            if errors:
                raise RunError(" ".join(errors[:3]))
        return Command(resume=value)

    @staticmethod
    def _check_mapping(plan: dict, edits: list[dict]):
        targets = {(r["source"], r["column"]): r["target"] for r in plan["rules"]}
        for edit in edits:
            if (edit["source"], edit["column"]) in targets:
                targets[(edit["source"], edit["column"])] = edit["target"]
        if found := clashes([(source, target) for (source, _), target in targets.items()]):
            fields = ", ".join(sorted({field.replace("_", " ") for _, field in found}))
            raise RunError(f"Two columns in one source would fill the same field: {fields}. "
                           "Set one of them to 'Do not copy'.")

    @staticmethod
    def _check_matches(plan: dict, choices: list[dict]):
        plan = Plan.model_validate(plan)
        for choice in choices:
            rule = plan.rule(choice.get("source"), choice.get("column"))
            if not rule or not rule.op("map_category") or rule.target not in FIELD:
                raise RunError("That value match is for a column that has none. Refresh the page.")
            becomes = choice.get("becomes")
            if becomes is not None and becomes not in FIELD[rule.target].allowed:
                raise RunError(f"'{becomes}' is not a {rule.target} in the new system.")
            if becomes is None and category_key(choice.get("value", "")) in FIELD[rule.target].allowed:
                raise RunError(f"'{choice['value']}' is already a word the new system uses. Pick its meaning.")

    def require(self, run_id: str) -> dict:
        run = self.store.run(run_id)
        if not run:
            raise RunError("That run does not exist.")
        return run

    def mark_interrupted(self):
        """Call once at start-up: anything still 'running' was cut off."""
        for run in self.store.runs():
            if run["status"] == "running":
                self.store.update_run(run["id"], status="interrupted")

    def resume_input(self, run_id: str):
        """Continue from the last finished step after a crash or a failure."""
        run = self.require(run_id)
        if run["status"] not in ("interrupted", "failed"):
            raise RunError("This run does not need to be resumed.")
        snapshot = self.graph.get_state(self._config(run_id))
        if not snapshot.next:
            if not snapshot.values:
                raise RunError("This run stopped before its first step. Start a new run.")
            raise RunError("This run has already finished all its steps.")
        step = snapshot.next[0]
        where = STAGE.get(step, step).replace("_", " ")
        if step == "load":
            where = f"load, batch {snapshot.values.get('next_batch', 1)}"
        self.store.update_run(run_id, resumed=where)
        Tracer(self.store, run_id).event("step", "resumed", {"from": where})
        return None

    def resume(self, run_id: str):
        self.drive(run_id, self.resume_input(run_id))

    def undo(self, run_id: str) -> dict:
        run = self.require(run_id)
        if run["status"] == "running":
            raise RunError("Wait for the run to stop before undoing it.")
        if run["status"] == "undone":
            raise RunError("This run has already been undone.")
        if not self.target.committed_batches(run_id):
            raise RunError("This run has not written anything, so there is nothing to undo.")
        tracer = Tracer(self.store, run_id)
        self.store.add_approval(run_id, "undo", "", "")
        tracer.event("user", "approved undo")
        try:
            result = call(target_server.build(self.target.path), "undo_run",
                          {"run_id": run_id, "approval_token": approval.sign("undo", run_id)}, tracer)
        except ToolFailed as err:
            raise RunError(str(err)) from err
        self.store.update_run(run_id, status="undone")
        tracing.flush()
        return result
