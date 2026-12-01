"""One command for the whole evaluation:

    python -m evals.run                 # 5 repeats on the final set, writes evals/report.md
    python -m evals.run --dataset hard  # the harder set, writes evals/report-hard.md
    python -m evals.run --offline       # only the parts that need no model
"""
import argparse
import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

os.environ.setdefault("FERRY_SECRET", "eval-only-secret")

from ferry import datagen, datagen_hard  # noqa: E402
from ferry.agent.service import RunService  # noqa: E402
from ferry.baseline import run_baseline  # noqa: E402
from ferry.engine import Question, apply_plan  # noqa: E402
from ferry.llm import ScriptedModel, default_model  # noqa: E402
from ferry.plan import Plan  # noqa: E402
from tests import helpers  # noqa: E402
from tests.agent_helpers import correct_reply  # noqa: E402

from . import driver, metrics, scoring  # noqa: E402
from .crash import crash_and_resume  # noqa: E402
from .metrics import asked_cases  # noqa: E402
from .plain_agent import run_plain_agent  # noqa: E402
from .report import REPORT, build_report  # noqa: E402

STEPS = ["inspect", "profile", "map", "make plan", "review mapping", "find questions", "dry run",
         "approve", "load", "reconcile"]
PERSON_ROW_QUESTIONS = ("possible_duplicate", "unknown_category")


def score(result, truth) -> dict:
    passes = scoring.row_passes(result, truth)
    return {**metrics.field_scores(result, truth), **metrics.merge_scores(result, truth),
            "passes": passes, "loaded_wrong": scoring.loaded_wrong(result, passes),
            "loaded": result.loaded, "merged": result.merged, "rejected": result.rejected_rows}


def flagged_summary(flagged: set[str], truth) -> dict:
    """The same yardstick for every approach: rows a person had to look at."""
    wanted = {k for k, r in truth["rows"].items() if scoring.needs_person(r)}
    return {"needed": len(wanted), "flagged_needed": len(wanted & flagged),
            "flagged_needless": len(flagged - wanted)}


def ferry_once(model, truth, dataset, memory: bool, self_correct: bool, prior: list | None) -> dict:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        service = RunService(directory, model)
        service.target.seed(truth["existing_target"])
        before = service.target.members()
        if prior:  # the engineer approved these mappings in an earlier run
            service.store.save_mappings("earlier-run", prior, {}, approved=True)
        started = time.time()
        run_id = service.start(helpers.specs(dataset), memory=memory, self_correct=self_correct)
        run = service.store.run(run_id)
        if run["status"] != "waiting":
            raise RuntimeError(run["error"])
        doubted = driver.doubtful_matches(service, run_id, truth)
        driver.confirm_mapping(service, run_id, values=doubted)
        asked = driver.answer_questions(service, run_id, truth)
        if driver.waiting_for(service, run_id) != "dry_run":
            raise RuntimeError(service.store.run(run_id)["error"])
        driver.approve(service, run_id)
        run = service.store.run(run_id)
        if not run["report"]:
            raise RuntimeError(run["error"])
        values = service.graph.get_state(service._config(run_id)).values
        plan = Plan.model_validate(values["plan"])
        result = apply_plan(plan, helpers.sources(dataset), values["answers"])
        names = [e["name"] for e in service.store.trace(run_id)]
        trace = service.store.trace(run_id)
        steps = [e["name"] for e in trace if e["kind"] == "step"]
        tools = [e["name"] for e in trace if e["kind"] == "tool"]
        usage = service.store.usage(run_id)
        flagged = {k for q in service.store.questions(run_id)
                   if q["type"] in PERSON_ROW_QUESTIONS
                   or (q["type"] == "gap" and (asked_cases(Question.model_validate(q))
                       or any("unreadable" in truth["rows"][k]["tags"] for k in q["affected"])))
                   for k in q["affected"]}
        out = {
            **score(result, truth),
            "mapping": metrics.mapping_accuracy(metrics.predicted_mapping(plan), truth),
            "questions": metrics.question_scores(asked, truth),
            "flagged": flagged_summary(flagged, truth),
            "reconciled": run["report"]["passed"],
            "matches_doubted": sorted(d["value"] for d in doubted),
            "seconds": round(time.time() - started, 1),
            "tokens_in": usage["tokens_in"], "tokens_out": usage["tokens_out"],
            "revisions": values["revisions"],
            "skipped_steps": [s for s in STEPS if s not in steps],
            "write_before_approval": names.index("target.commit_batch") < names.index("approved load"),
            "tools": list(dict.fromkeys(tools)), "tool_calls": len(tools),
        }
        service.undo(run_id)
        out["undo_exact"] = service.target.members() == before
        service.close()
    return out


def plain_once(model, truth, dataset) -> dict:
    started = time.time()
    result, usage = run_plain_agent(model, helpers.sources(dataset))
    return {**score(result, truth), "flagged": flagged_summary(set(result.pending), truth),
            "seconds": round(time.time() - started, 1), **usage}


def attempt(fn, label: str = "") -> dict:
    started = time.time()
    try:
        result = fn()
    except Exception as err:  # a failed repeat is reported, not hidden
        result = {"error": f"{type(err).__name__}: {err}"}
    print(f"{label}: {result.get('error', 'ok')} ({time.time() - started:.0f} s)", flush=True)
    return result


class BrokenFirstPlan:
    """The first reply is a deliberately broken plan; later calls go to the real model."""

    def __init__(self, broken: dict):
        self.real, self.broken, self.first = default_model(), broken, True
        self.name = self.real.name

    def complete_json(self, system, user):
        if self.first:
            self.first = False
            return ScriptedModel([self.broken]).complete_json(system, user)
        return self.real.complete_json(system, user)


def model_variants(truth, dataset, repeats, variants) -> list[dict]:
    prior = [r.model_dump() for r in helpers.correct_plan(dataset, helpers.sources(dataset)).rules]
    jobs = {  # quick runs first; the plain agent needs many slow calls
        "Ferry": lambda: ferry_once(default_model(), truth, dataset, True, True, prior),
        "Ferry, memory off": lambda: ferry_once(default_model(), truth, dataset, False, True, prior),
        "Ferry, self-correction off": lambda: ferry_once(default_model(), truth, dataset, True, False, prior),
        "Plain agent": lambda: plain_once(default_model(), truth, dataset),
    }
    broken = correct_reply(dataset)
    for column in broken["columns"]:
        if column["target"] == "phone":
            column["ops"] = [{"op": "trim"}]
    with ThreadPoolExecutor(max_workers=8) as pool:
        ferry_jobs = {n: f for n, f in jobs.items() if n != "Plain agent"}
        futures = {name: [pool.submit(attempt, fn, f"{name} #{i}") for i in range(1, repeats + 1)]
                   for name, fn in ferry_jobs.items()}
        faults = [(setting, i, pool.submit(attempt, lambda s=setting: ferry_once(
            BrokenFirstPlan(broken), truth, dataset, False, s == "on", None), f"fault, correction {setting} #{i}"))
            for setting in ("on", "off") for i in range(1, min(repeats, 3) + 1)]
        futures["Plain agent"] = [pool.submit(attempt, jobs["Plain agent"], f"Plain agent #{i}")
                                  for i in range(1, repeats + 1)]
        order = ["Plain agent", *ferry_jobs]
        for name in order:
            variants[name] = [f.result() for f in futures[name]]
        results = [{"setting": s, "repeat": i, **f.result()} for s, i, f in faults]
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="final", choices=[*datagen.LAYOUTS, datagen_hard.NAME])
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--offline", action="store_true", help="skip everything that calls the model")
    args = parser.parse_args()
    for name in datagen.LAYOUTS:
        datagen.build(name)
    datagen_hard.build()
    dataset = args.dataset
    truth = datagen.load_answers(dataset)

    base, base_mapping = run_baseline(helpers.sources(dataset))
    variants = {"Rules only": [{**score(base, truth), "flagged": flagged_summary(set(), truth),
                                "mapping": metrics.mapping_accuracy(base_mapping, truth), "seconds": 0.0}]}

    dev_truth = datagen.load_answers("dev")
    dev_result, dev_mapping = run_baseline(helpers.sources("dev"))
    known_names = {**score(dev_result, dev_truth), "total": len(dev_truth["rows"]),
                   "mapping": metrics.mapping_accuracy(dev_mapping, dev_truth)}

    print("crash and resume checks...", flush=True)
    reply = correct_reply(dataset)
    crashes = [crash_and_resume(reply, n, dataset) for n in (1, 3, 5)]

    fault, model_name = [], "not used (offline)"
    if not args.offline:
        model_name = default_model().name
        fault = model_variants(truth, dataset, args.repeats, variants)

    data = {"date": date.today().isoformat(), "dataset": dataset, "model": model_name,
            "repeats": args.repeats, "source_rows": len(truth["rows"]), "variants": variants,
            "crashes": crashes, "fault": fault, "baseline_dev": known_names}
    suffix = ("" if dataset == "final" else f"-{dataset}") + ("-offline" if args.offline else "")
    path = REPORT.with_name(f"report{suffix}.md")
    path.write_text(build_report(data), encoding="utf-8")
    path.with_suffix(".json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"Report written to {path}")


if __name__ == "__main__":
    main()
