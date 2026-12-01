from ferry import datagen
from ferry.plan import ColumnRule, Op, Plan
from ferry.profiling import profile_column
from ferry.schema import FIELD, FULL_NAME
from ferry.sources import SourceSpec, read_rows

CATEGORY = {
    "status": {"a": "active", "act": "active", "active": "active", "f": "frozen", "frz": "frozen",
               "frozen": "frozen", "paused": "frozen", "c": "cancelled", "can": "cancelled",
               "cancelled": "cancelled", "canceled": "cancelled", "zz": None, "x9": None, "lapsed": None,
               "live": "active", "current": "active", "on hold": "frozen", "hold": "frozen", "suspended": "frozen",
               "terminated": "cancelled", "term": "cancelled", "ended": "cancelled", "closed": "cancelled"},
    "plan": {"m": "monthly", "mth": "monthly", "monthly": "monthly", "q": "quarterly",
             "qtr": "quarterly", "quarterly": "quarterly", "y": "annual", "yr": "annual",
             "annual": "annual", "yearly": "annual", "px-old": None, "1m": "monthly", "month to month": "monthly",
             "3m": "quarterly", "3 months": "quarterly", "12m": "annual", "12 months": "annual", "vip": None},
}


def specs(dataset: str, folder=None) -> list[SourceSpec]:
    folder = folder or datagen.DATA_DIR / dataset
    return [SourceSpec(id="db", path=str(folder / "legacy.db"), table=datagen.load_answers(dataset)["table"]),
            SourceSpec(id="csv", path=str(folder / "front_desk.csv"))]


def sources(dataset: str, folder=None):
    return {s.id: read_rows(s) for s in specs(dataset, folder)}


def ops_for(target: str, column_values: list[str]) -> list[Op]:
    ops = [Op(op="trim")]
    if target == FULL_NAME:
        ops.append(Op(op="split_name"))
    elif FIELD[target].type == "phone":
        ops.append(Op(op="normalise_phone"))
    elif FIELD[target].type == "date":
        ops.append(Op(op="parse_date", date_order=profile_column("x", column_values).date_order))
    elif FIELD[target].type == "category":
        ops.append(Op(op="map_category", mapping=CATEGORY[target]))
    return ops


def correct_plan(dataset: str, data) -> Plan:
    """The plan a perfect model would propose."""
    truth = datagen.load_answers(dataset)
    rules = []
    for source, (columns, rows) in data.items():
        for column in columns:
            target = truth["mapping"][source][column]
            rules.append(ColumnRule(
                source=source, column=column, target=target, confidence=1.0, reason="test",
                ops=ops_for(target, [r[column] for _, r in rows]) if target else []))
    return Plan(rules=rules)
