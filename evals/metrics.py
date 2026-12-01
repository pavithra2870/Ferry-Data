"""Score a result against the answer key."""
from ferry.engine import Result
from ferry.schema import FIELD, FULL_NAME


def clean(value: str) -> str:
    return " ".join((value or "").split()).casefold()


def mapping_accuracy(predicted: dict[str, dict], truth: dict) -> dict:
    total = correct = 0
    wrong = []
    for source, columns in truth["mapping"].items():
        for column, expected in columns.items():
            got = predicted.get(source, {}).get(column)
            total += 1
            if got == expected:
                correct += 1
            else:
                wrong.append(f"{source}.{column}: expected {expected}, got {got}")
    return {"correct": correct, "total": total, "accuracy": correct / total, "wrong": wrong}


def _person_value(truth, person: str, field: str, row_expected: str) -> str:
    """What the member's record should say once sources are combined (the newer source wins)."""
    value = truth["people"][person].get(field, "")
    return value if value else row_expected


def field_scores(result: Result, truth: dict) -> dict:
    """Rows fixed / missed / wrongly changed, counted over loaded records.

    fixed: the source value differed from the right value and the loaded value is right.
    missed: the source value differed, and it was left as it was, blank or rejected.
    wrongly changed: the loaded value is not right and is not simply the untouched source value.
    """
    rows = truth["rows"]
    fixed, missed, wrong = set(), set(), set()
    details = []
    loaded_keys = {}
    for record in result.records:
        for key in record.source_keys:
            loaded_keys[key] = record

    for key, row in rows.items():
        expected = dict(row["expected"])
        raw = dict(row["raw"])
        if "full_name" in raw:
            name = raw.pop("full_name")
            raw["first_name"], _, raw["last_name"] = " ".join(name.split()).partition(" ")
        record = loaded_keys.get(key)
        for field, want in expected.items():
            if field not in FIELD:
                continue
            source_value = raw.get(field, "")
            needed_fix = source_value.strip() != want and bool(want)
            if record is None:
                if needed_fix:
                    missed.add(key)
                continue
            got = record.data.get(field, "")
            want_final = _person_value(truth, row["person"], field, want)
            if "name_variant" in row["tags"] and field == "first_name":
                continue  # either spelling is an honest answer once a person says they are one
            if clean(got) == clean(want_final):
                if needed_fix:
                    fixed.add(key)
            elif got == source_value or not got:
                if needed_fix:
                    missed.add(key)
            else:
                wrong.add(key)
                details.append(f"{key} {field}: expected '{want_final}', loaded '{got}'")
    return {"rows_fixed": len(fixed), "rows_missed": len(missed), "rows_wrongly_changed": len(wrong),
            "wrong_examples": details[:10]}


def merge_scores(result: Result, truth: dict) -> dict:
    person = {k: v["person"] for k, v in truth["rows"].items()}
    false_merges = sum(1 for r in result.records if len({person[k] for k in r.source_keys}) > 1)
    places: dict[str, int] = {}
    for r in result.records:
        for p in {person[k] for k in r.source_keys}:
            places[p] = places.get(p, 0) + 1
    missed = sum(1 for n in places.values() if n > 1)
    return {"false_merges": false_merges, "missed_merges": missed}


def expected_cases(truth: dict) -> set[str]:
    """The unclear cases a careful migration has to put to a person."""
    cases = {"primary_phone", "date_order:csv", "conflict"}
    for key, row in truth["rows"].items():
        tags = row["tags"]
        for tag in tags:
            if tag.startswith("missing_"):
                cases.add("missing:" + tag.removeprefix("missing_"))
        if "unknown_status" in tags:
            cases.add("category:status:" + clean(row["raw"]["status"]))
        if "unknown_plan" in tags:
            cases.add("category:plan:" + clean(row["raw"]["plan"]))
        if "future_join_date" in tags:
            cases.add("rule:join_date_future")
        if "shared_phone" in tags or "name_variant" in tags:
            cases.add("duplicate:" + _digits(row["raw"]["phone"]))
    return cases


def _digits(value: str) -> str:
    return "".join(c for c in value if c.isdigit())[-10:]


def case_of(question_id: str) -> str:
    parts = question_id.split(":")
    if parts[0] == "primary_phone":
        return "primary_phone"
    if parts[0] == "date_order":
        return f"date_order:{parts[1]}"
    if parts[0] == "duplicate":
        return f"duplicate:{parts[1]}"
    return question_id


def question_scores(asked_ids: set[str], truth: dict) -> dict:
    expected = expected_cases(truth)
    asked = {case_of(q) for q in asked_ids}
    return {"expected": len(expected), "asked_expected": len(asked & expected),
            "needless": len(asked - expected), "missed": sorted(expected - asked),
            "needless_ids": sorted(asked - expected)}


def oracle_answer(question, truth: dict) -> str:
    """Answer as an implementation engineer who knows the gym would."""
    kind = question.type
    if kind == "primary_phone":
        wanted = truth["primary_phone"]
        values = [o.value for o in question.options]
        return wanted if wanted in values else values[0]
    if kind == "date_order":
        return truth["date_order"][question.id.split(":")[1]]
    if kind == "unknown_category":
        _, field, value = question.id.split(":", 2)
        known = {k.casefold(): v for k, v in truth["category_answers"].get(field, {}).items()}
        if value in known:
            return known[value] or "reject"
        for key in question.affected:
            want = truth["rows"][key]["expected"].get(field)
            if want:
                return want
        return "reject"
    if kind == "possible_duplicate":
        people = {truth["rows"][k]["person"] for k in question.affected}
        return "same" if len(people) == 1 else "different"
    if kind == "merge_conflict":
        return truth["winning_source"]
    return "reject"


def oracle_answers(question, truth: dict) -> dict[str, str]:
    """The oracle's answers as the app records them. It has nothing to fill gaps with, so holds them back."""
    if question.type == "gap":
        return {"hold:" + question.id.removeprefix("gap:"): "!hold"}
    return {question.id: oracle_answer(question, truth)}


def asked_cases(question) -> set[str]:
    """The question ids this counts as, for scoring. Unreadable values are not counted as unclear cases."""
    if question.type != "gap":
        return {question.id}
    cases = set()
    for problem in question.problems:
        if problem.message.startswith("Missing "):
            cases.add(f"missing:{problem.field}")
        elif "in the future" in problem.message:
            cases.add("rule:join_date_future")
    return cases


def predicted_mapping(plan) -> dict:
    out: dict[str, dict] = {}
    for rule in plan.rules:
        out.setdefault(rule.source, {})[rule.column] = rule.target
    return out


__all__ = ["mapping_accuracy", "field_scores", "merge_scores", "question_scores", "oracle_answer",
           "oracle_answers", "asked_cases",
           "predicted_mapping", "expected_cases", "case_of", "FULL_NAME"]
