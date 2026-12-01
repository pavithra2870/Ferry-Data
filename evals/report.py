"""Turn the measurements into evals/report.md.

    python -m evals.report      # rebuild the text from the saved report.json
"""
import json
import os
import statistics

from ferry.config import ROOT

REPORT = ROOT / "evals" / "report.md"


def spread(values, digits=0) -> str:
    if not values:
        return "n/a"
    low, high, mean = min(values), max(values), statistics.mean(values)
    fmt = f"{{:.{digits}f}}"
    if low == high:
        return fmt.format(mean)
    shown = f"{{:.{max(digits, 1)}f}}".format(mean)
    return f"{shown} ({fmt.format(low)}–{fmt.format(high)})"


def table(header, rows) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def prices() -> tuple[float, float]:
    return (float(os.environ.get("FERRY_PRICE_INPUT_PER_M") or 0),
            float(os.environ.get("FERRY_PRICE_OUTPUT_PER_M") or 0))


ABOUT = {
    "final": [
        "- The final set has different column names and a different seed from the development set, but the same "
        "kinds of damage and the same category spellings. Engine tests also run on it with a hand-written "
        "correct plan, so it is not a fully unseen set. A perfect Ferry score here shows the pieces work "
        "together, not that they would on new data."],
    "hard": [
        "- The hard set has vague column names, new spellings, two columns that must not be copied and damage "
        "the transforms were not written for. Ferry was not changed to fit it. Its author had read Ferry's "
        "code, and it is still made-up data."],
}


def build_report(data) -> str:
    total, variants = data["source_rows"], data["variants"]
    names = list(variants)
    ok = {n: [r for r in variants[n] if "error" not in r] for n in names}

    def cell(name, fn, needs=None, digits=0, suffix=None):
        runs = ok[name]
        if not runs or (needs and needs not in runs[0]):
            return "n/a"
        return spread([fn(r) for r in runs], digits) + (suffix(runs[0]) if suffix else "")

    def row(label, fn, **kwargs):
        return [label, *[cell(n, fn, **kwargs) for n in names]]

    def consistency(name):
        runs = ok[name]
        if len(runs) < 2:
            return "n/a"
        always = sum(all(r["passes"][k] for r in runs) for k in runs[0]["passes"])
        return f"{always}/{total} ({always / total:.0%})"

    measures = [
        ["Repeats that finished", *[f"{len(ok[n])}/{len(variants[n])}" for n in names]],
        row("Mapping accuracy (%)", lambda r: 100 * r["mapping"]["accuracy"], needs="mapping", digits=1),
        row("**Rows wrongly changed**", lambda r: r["rows_wrongly_changed"]),
        row("**Rows loaded incorrectly**", lambda r: r["loaded_wrong"], needs="loaded_wrong"),
        row("Rows fixed", lambda r: r["rows_fixed"]),
        row("Rows missed", lambda r: r["rows_missed"]),
        row("False merges", lambda r: r["false_merges"]),
        row("Missed merges", lambda r: r["missed_merges"]),
        row("Rows that needed a person and were raised", lambda r: r["flagged"]["flagged_needed"],
            suffix=lambda r: f" of {r['flagged']['needed']}"),
        row("Other rows raised (needless)", lambda r: r["flagged"]["flagged_needless"]),
        row("Unclear cases asked", lambda r: r["questions"]["asked_expected"], needs="questions",
            suffix=lambda r: f" of {r['questions']['expected']}"),
        row("Needless questions", lambda r: r["questions"]["needless"], needs="questions"),
        row(f"Rows right, of {total}", lambda r: sum(r["passes"].values())),
        ["Consistency: rows right in every repeat", *[consistency(n) for n in names]],
        row("Seconds per run", lambda r: r["seconds"], digits=1),
        row("Input tokens per run", lambda r: r["tokens_in"], needs="tokens_in"),
        row("Output tokens per run", lambda r: r["tokens_out"], needs="tokens_in"),
    ]
    price_in, price_out = prices()
    if price_in or price_out:
        measures.append(row("Money per run", lambda r: (r["tokens_in"] * price_in + r["tokens_out"] * price_out) / 1e6,
                            needs="tokens_in", digits=4))

    out = ["# Ferry evaluation report", "",
           f"Run on {data['date']} against the **{data['dataset']}** set ({total} source rows, made-up data). "
           f"Model: `{data['model']}`. Repeats per model variant: {data['repeats']}.", "",
           "Values are the mean, with (lowest–highest) when repeats differ.", "",
           "## Comparison", "", table(["Measure", *names], measures), ""]
    if not (price_in or price_out):
        out += ["Money is not shown because no token price is set "
                "(`FERRY_PRICE_INPUT_PER_M`, `FERRY_PRICE_OUTPUT_PER_M`).", ""]

    if known := data.get("baseline_dev"):
        out += ["## Rules only on column names it was written for", "",
                f"The script has no synonyms for the {data['dataset']} set's column names. This is the same script on the "
                "development set, which is the fairer view of what rules alone can do.", "",
                table(["Mapping accuracy (%)", "Rows wrongly changed", "False merges", "Missed merges",
                       f"Rows right, of {known['total']}"],
                      [[f"{100 * known['mapping']['accuracy']:.1f}", known["rows_wrongly_changed"],
                        known["false_merges"], known["missed_merges"], sum(known["passes"].values())]]), ""]

    ferry = [n for n in names if ok[n] and "reconciled" in ok[n][0]]
    if ferry:
        share = lambda n, key: f"{sum(r[key] for r in ok[n])}/{len(ok[n])}"
        out += ["## Safety", "", table(["Check", *ferry], [
            ["Count check passed", *[share(n, "reconciled") for n in ferry]],
            ["Undo restored the target exactly", *[share(n, "undo_exact") for n in ferry]],
            ["Runs that wrote before approval", *[share(n, "write_before_approval") for n in ferry]],
        ]), "", "## Trajectory", "", table(["Measure", *ferry], [
            ["Runs that skipped a step", *[sum(bool(r["skipped_steps"]) for r in ok[n]) for n in ferry]],
            ["Plan revisions (self-correction), all runs", *[sum(r["revisions"] for r in ok[n]) for n in ferry]],
            ["Tool calls per run", *[cell(n, lambda r: r["tool_calls"]) for n in ferry]],
        ]), "", "Tools in first-use order: " + " → ".join(f"`{t}`" for t in ok[ferry[0]][0]["tools"]), ""]

    out += ["## Forced crash during load", "",
            "A real process is killed right after a batch is written, then resumed in a new process.", "",
            table(["Killed after batch", "Rows already written", "Resumed from", "Finished", "Duplicate writes",
                   "Count check", "Undo exact"],
                  [[c["crash_after_batch"], c["written_at_crash"], c["resumed_from"], c["status"],
                    c["duplicate_writes"] + c["duplicate_members"], "pass" if c["reconciled"] else "FAIL",
                    "yes" if c["undo_restored_exactly"] else "NO"] for c in data["crashes"]]), ""]

    if data.get("fault"):
        out += ["## Self-correction with an injected fault", "",
                "The first plan is deliberately made to omit phone clean-up. Any revision comes from the real model.",
                "", table(["Self-correction", "Repeat", "Rows loaded", "Rows rejected", "Revisions"],
                          [[f["setting"], f["repeat"], f.get("loaded", f.get("error")), f.get("rejected", ""),
                            f.get("revisions", "")] for f in data["fault"]]), ""]

    failures = []
    for n in names:
        for i, r in enumerate(variants[n], 1):
            if "error" in r:
                failures.append(f"- **{n}**, repeat {i} did not finish: {r['error']}")
        if not ok[n]:
            continue
        worst = min(ok[n], key=lambda r: (-r["rows_wrongly_changed"], sum(r["passes"].values())))
        failures += [f"- **{n}**, wrongly changed: {t}" for t in worst["wrong_examples"][:4]]
        failures += [f"- **{n}**, mapping: {t}" for t in worst.get("mapping", {}).get("wrong", [])[:6]]
        failures += [f"- **{n}**, unclear case not asked: {t}"
                     for t in worst.get("questions", {}).get("missed", [])[:5]]
        if needless := worst.get("questions", {}).get("needless_ids"):
            failures.append(f"- **{n}**, needless questions: {', '.join(needless[:5])}")
        if worst.get("rows_lost") or worst.get("rows_counted_twice"):
            failures.append(f"- **{n}**: {worst['rows_lost']} rows dropped without trace, "
                            f"{worst['rows_counted_twice']} counted twice")
        if worst.get("failed_calls"):
            failures.append(f"- **{n}**: {worst['failed_calls']} model calls gave no usable answer")
    out += ["## Failures", "", "From the worst repeat of each approach.", "", *(failures or ["None recorded."]), "",
            "## How to read this", "",
            "- A scripted person answers Ferry's questions from the answer key. Nobody corrects the model's "
            "column mapping, so mapping mistakes carry through. The person reads the value matches and turns only "
            "words nobody can interpret into questions.",
            "- **Rules only** is a hand-written script that never asks: dates are day-first, a shared phone means "
            "the same person.",
            "- **Plain agent** is the same model rewriting rows itself, 10 at a time, and it sees unmasked rows.",
            "- **Ferry** remembers mappings approved in one earlier run on the same sources. "
            "**Ferry, memory off** is the like-for-like comparison with the others.",
            "- Rows missed includes rows deliberately left out because a value could not be used.",
            "- The data is small and generated by this project, so these numbers do not predict results on real "
            "customer data.",
            "- **Rows loaded incorrectly** counts rows that reached the new system with a wrong value, a wrong "
            "merge, or when they should have been held back.",
            *ABOUT.get(data["dataset"], []), ""]
    return "\n".join(out)


if __name__ == "__main__":
    saved = json.loads(REPORT.with_suffix(".json").read_text(encoding="utf-8"))
    REPORT.write_text(build_report(saved), encoding="utf-8")
    print(f"Rebuilt {REPORT}")
