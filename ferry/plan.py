"""The transform plan: the only thing the model decides. Code applies it."""
import hashlib
import json
from typing import Literal

from pydantic import BaseModel

OpName = Literal["trim", "parse_date", "normalise_phone", "map_category", "split_name"]
# Operations always run in this order, whatever order a plan lists them in.
OP_ORDER = ["trim", "split_name", "normalise_phone", "parse_date", "map_category"]


class Op(BaseModel):
    op: OpName
    mapping: dict[str, str | None] | None = None  # map_category: source value -> target value
    date_order: Literal["dmy", "mdy"] | None = None  # parse_date: set by code from column evidence


class ColumnRule(BaseModel):
    source: str
    column: str
    target: str | None = None
    ops: list[Op] = []
    reason: str = ""
    confidence: float = 0.0
    origin: Literal["model", "user", "memory", "code"] = "model"

    def op(self, name: str) -> Op | None:
        return next((o for o in self.ops if o.op == name), None)


class Plan(BaseModel):
    rules: list[ColumnRule]
    merge_duplicates: bool = True
    version: int = 1

    def rule(self, source: str, column: str) -> ColumnRule | None:
        return next((r for r in self.rules if r.source == source and r.column == column), None)


def writes_to(target: str | None) -> list[str]:
    """The record fields a target fills."""
    if not target:
        return []
    return ["first_name", "last_name"] if target == "full_name" else [target]


def clashes(targets: list[tuple[str, str | None]]) -> list[tuple[str, str]]:
    """(source, field) pairs that more than one column would fill, silently overwriting each other."""
    seen, found = set(), []
    for source, target in targets:
        for field in writes_to(target):
            if (source, field) in seen:
                found.append((source, field))
            seen.add((source, field))
    return found


def digest(value) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def plan_hash(plan: Plan, answers: dict[str, str]) -> str:
    """Covers the rules and the user's answers: both change what gets written."""
    rules = [{"source": r.source, "column": r.column, "target": r.target,
              "ops": [o.model_dump() for o in r.ops]} for r in plan.rules]
    return digest({"rules": rules, "merge": plan.merge_duplicates, "answers": answers})
