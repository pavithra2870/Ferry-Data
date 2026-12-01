"""A column set to 'Do not copy' is never loaded unless the person picks it as the main phone."""
import pytest

from ferry.engine import apply_plan
from ferry.plan import ColumnRule, Op, Plan

NUMBERS = {"emergency": "5559990001", "mobile": "5551230001", "home": "5557770001"}
# The emergency column comes first: column order must not decide anything.
COLUMNS = ["first", "last", "emergency", "mobile", "home", "joined", "status"]
ROW = {"first": "Ann", "last": "Lee", **NUMBERS, "joined": "2024-01-15", "status": "active"}


def load(phones: dict, chosen: str):
    targets = {"first": "first_name", "last": "last_name", "joined": "join_date", "status": "status", **phones}
    plan = Plan(rules=[ColumnRule(source="db", column=c, target=targets.get(c),
                                  ops=[Op(op="normalise_phone")] if c in phones else []) for c in COLUMNS])
    sources = {"db": (COLUMNS, [("db:1", ROW)])}
    options = next(q for q in apply_plan(plan, sources, {}).questions if q.id == "primary_phone:db").options
    data = apply_plan(plan, sources, {"primary_phone:db": chosen}).records[0].data
    return data["phone"], data.get("secondary_phone", ""), {o.value: o.label for o in options}


ONE = {"mobile": "phone"}
TWO = {"mobile": "phone", "home": "secondary_phone"}


@pytest.mark.parametrize("phones, chosen, second", [
    (ONE, "mobile", ""),
    (TWO, "mobile", "home"),
    (TWO, "home", "mobile"),
    (TWO, "emergency", "mobile"),
])
def test_the_second_phone_comes_only_from_the_mapping(phones, chosen, second):
    main, other, labels = load(phones, chosen)
    assert main == NUMBERS[chosen]
    assert other == NUMBERS.get(second, "")
    assert f"second phone: {second or 'none'}" in labels[chosen]


def test_the_choice_says_which_mapped_column_is_left_out():
    assert load(TWO, "emergency")[2]["emergency"] == "emergency (second phone: mobile; not copied: home)"
