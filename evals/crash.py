"""Kill a real process in the middle of a load, resume in a new one, then undo.

The child process dies with os._exit right after a batch is written and before the step is
saved, which is the worst moment for double writes. No model calls cost anything here.
"""
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from ferry import datagen
from ferry.agent.service import RunService
from ferry.config import ROOT
from ferry.llm import ScriptedModel

from . import driver


def _service(directory: str) -> RunService:
    reply = json.loads((Path(directory) / "reply.json").read_text(encoding="utf-8"))
    return RunService(directory, ScriptedModel([reply]))


def _child(directory: str, dataset: str):
    """Run up to approval and approve. Dies mid-load when FERRY_CRASH_AFTER_BATCH is set."""
    from tests import helpers
    service = _service(directory)
    run_id, _ = driver.run_to_dry_run(service, helpers.specs(dataset), datagen.load_answers(dataset))
    driver.approve(service, run_id)


def crash_and_resume(reply: dict, crash_after_batch: int, dataset: str = "dev") -> dict:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        (Path(directory) / "reply.json").write_text(json.dumps(reply), encoding="utf-8")
        service = _service(directory)
        service.target.seed(datagen.load_answers(dataset)["existing_target"])
        before = service.target.members()
        service.close()

        env = {**os.environ, "FERRY_CRASH_AFTER_BATCH": str(crash_after_batch),
               "LANGFUSE_PUBLIC_KEY": "", "FERRY_SECRET": os.environ.get("FERRY_SECRET", "crash-check")}
        os.environ.setdefault("FERRY_SECRET", env["FERRY_SECRET"])
        child = subprocess.run([sys.executable, "-m", "evals.crash", directory, dataset], cwd=ROOT,
                               env=env, capture_output=True, text=True, timeout=300)
        if child.returncode != 70:
            raise RuntimeError(f"The process did not crash as planned:\n{child.stderr[-2000:]}")

        service = _service(directory)
        service.mark_interrupted()
        run = service.store.runs()[0]
        status_after_crash = run["status"]
        written_at_crash = len(service.target.writes(run["id"]))
        service.resume(run["id"])
        run = service.store.run(run["id"])
        members = service.target.members()
        writes = Counter(w["member_id"] for w in service.target.writes(run["id"]))
        trace = [e["name"] for e in service.store.trace(run["id"])]
        result = {
            "crash_after_batch": crash_after_batch, "status_after_crash": status_after_crash,
            "written_at_crash": written_at_crash, "status": run["status"], "resumed_from": run["resumed"],
            "loaded": run["report"]["loaded"], "reconciled": run["report"]["passed"],
            "duplicate_writes": sum(n - 1 for n in writes.values() if n > 1),
            "duplicate_members": len(members) - len({m["match_key"] for m in members}),
            "model_calls_after_resume": len(service.context.model.prompts),
            "steps_repeated": [s for s in ("inspect", "map", "dry run") if trace.count(s) > 1],
        }
        service.undo(run["id"])
        result["undo_restored_exactly"] = service.target.members() == before
        service.close()
    return result


if __name__ == "__main__":
    _child(sys.argv[1], sys.argv[2])
