"""Apply a plan to every source row. Deterministic: same rows + plan + answers = same result.

Unclear cases become questions. A member with a missing or unusable value becomes a "gap" that a person
fills in or holds back. Rows waiting on either are 'pending'.
"""
from collections import Counter
from datetime import date
from itertools import combinations

from pydantic import BaseModel, Field

from . import transforms as t
from .plan import OP_ORDER, ColumnRule, Op, Plan
from .profiling import profile_column
from .schema import FIELD, FIELD_NAMES, FULL_NAME
from .validation import EXCEPTIONS, validate_record

SourceData = dict[str, tuple[list[str], list[tuple[str, dict]]]]
REJECT, STOP, BLANK = "reject", "stop", "blank"
# Answers about one member. Typed values never start with "!".
HOLD, KEEP, LEAVE_BLANK = "!hold", "!keep", "!blank"
MAX_EXAMPLES = 5


class Option(BaseModel):
    value: str
    label: str


class Problem(BaseModel):
    """One field of one member that needs a person."""
    field: str
    message: str
    value: str = ""  # what the source says
    type: str = "text"
    allowed: list[str] | None = None
    choices: list[str] = []  # "keep": the value is right; "blank": load without it
    answer: str = ""  # the typed value or LEAVE_BLANK, if given


class Question(BaseModel):
    id: str
    type: str
    title: str
    detail: str
    options: list[Option]
    examples: list[dict[str, str]] = []
    affected: list[str] = []  # source row keys
    similar: str = ""  # questions with the same value here can be answered together
    # gaps only
    problems: list[Problem] = []
    done: bool = False
    held: bool = False
    kept: bool = False


class Record(BaseModel):
    key: str  # how the target recognises a member: phone + name
    data: dict[str, str]
    source_keys: list[str]
    raw: dict[str, list[str]] = {}  # target field -> original values, for the diff
    typed: list[str] = []  # fields a person typed
    approved: list[str] = []  # rule exceptions a person approved


class Rejected(BaseModel):
    source_keys: list[str]
    reasons: list[str]
    data: dict[str, str] = {}


class Result(BaseModel):
    records: list[Record] = []
    rejected: list[Rejected] = []
    pending: list[str] = []
    questions: list[Question] = []  # every case that needs a person, answered or not
    format_failures: dict[str, int] = {}
    format_examples: dict[str, list[str]] = {}
    total_rows: int = 0
    values_seen: dict[str, int] = Field(default_factory=dict)  # per field: rows with a value

    @property
    def merged(self) -> int:
        return sum(len(r.source_keys) - 1 for r in self.records)

    @property
    def loaded(self) -> int:
        return len(self.records)

    @property
    def rejected_rows(self) -> int:
        return sum(len(r.source_keys) for r in self.rejected)

    def unanswered(self, answers: dict[str, str]) -> list[Question]:
        return [q for q in self.questions
                if (not q.done if q.type == "gap" else q.id not in answers)]


def match_key(data: dict[str, str]) -> str:
    return f"{data.get('phone', '')}|{data.get('first_name', '')} {data.get('last_name', '')}".casefold()


class _Row:
    def __init__(self, key: str, source: str, raw: dict):
        self.key, self.source, self.original = key, source, raw
        self.data: dict[str, str] = {}
        self.raw: dict[str, str] = {}
        self.blocked = False  # waiting on a question
        self.reject: list[str] = []
        self.base: dict[str, str] = {}  # data before anything a person typed
        self.typed: dict[str, str] = {}  # field -> typed value or LEAVE_BLANK
        self.hold = self.keep = False


class _Questions:
    def __init__(self):
        self.items: dict[str, Question] = {}

    def add(self, qid: str, row_keys: list[str], example: dict | None = None, **fields) -> Question:
        q = self.items.get(qid)
        if q is None:
            q = self.items[qid] = Question(id=qid, **fields)
        for k in row_keys:
            if k not in q.affected:
                q.affected.append(k)
        if example and len(q.examples) < MAX_EXAMPLES and example not in q.examples:
            q.examples.append({k: str(v) for k, v in example.items()})
        return q


def _options(*pairs) -> list[Option]:
    return [Option(value=v, label=label) for v, label in pairs]


LEAVE_OUT = (REJECT, "Leave these rows out")


def member_answers(answers: dict[str, str]) -> dict[str, dict]:
    """Per source row: what a person said about that member.

    Keys are `fix:{field}:{rows}`, `keep:{rows}` and `hold:{rows}`, with rows joined by "+".
    """
    out: dict[str, dict] = {}
    for key, value in answers.items():
        kind, _, rest = key.partition(":")
        field = ""
        if kind == "fix":
            field, _, rest = rest.partition(":")
        elif kind not in ("hold", "keep"):
            continue
        for row in rest.split("+"):
            entry = out.setdefault(row, {"fields": {}, "hold": False, "keep": False})
            if kind == "fix":
                entry["fields"][field] = value
            else:
                entry[kind] = True
    return out


def phone_columns(columns: list[str], rows, rules: list[ColumnRule]) -> list[str]:
    """Columns that could each be the primary phone."""
    mapped = {r.column for r in rules if r.target in ("phone", "secondary_phone")}
    found = []
    for c in columns:
        if c in mapped or profile_column(c, [r[c] for _, r in rows]).inferred_type == "phone":
            found.append(c)
    return found


def _other_phones(chosen: str, rules: list[ColumnRule]) -> tuple[str | None, list[str]]:
    """(second phone, mapped phone columns left out) once `chosen` is the main phone. Only the mapping can
    put a column in the second place: the former main phone first, then the mapped second phone."""
    mapped = [r.column for target in ("phone", "secondary_phone") for r in rules
              if r.target == target and r.column != chosen]
    return (mapped[0] if mapped else None), mapped[1:]


def _phone_choice(column: str, rules: list[ColumnRule]) -> str:
    second, dropped = _other_phones(column, rules)
    text = f"{column} (second phone: {second or 'none'}"
    return text + (f"; not copied: {', '.join(dropped)})" if dropped else ")")


def _effective_rules(plan, source, columns, rows, answers, questions) -> list[ColumnRule]:
    rules = [r.model_copy(deep=True) for r in plan.rules if r.source == source]
    candidates = phone_columns(columns, rows, rules)
    if len(candidates) < 2:
        return rules
    qid = f"primary_phone:{source}"
    questions.add(
        qid, [], type="primary_phone",
        title="Which column is the member's main phone number?",
        detail=f"{len(candidates)} columns hold phone numbers. A column set to 'Do not copy' is used only if you "
               "pick it here.",
        options=_options(*[(c, _phone_choice(c, rules)) for c in candidates]), similar="primary_phone")
    q = questions.items[qid]
    for key, raw in rows:
        if len(q.examples) < MAX_EXAMPLES and all(raw[c].strip() for c in candidates):
            q.examples.append({"row": key, **{c: raw[c] for c in candidates}})
    chosen = answers.get(qid)
    if chosen not in candidates:
        return rules
    second, dropped = _other_phones(chosen, rules)
    by_column = {r.column: r for r in rules}
    for column, target in [(chosen, "phone"), (second, "secondary_phone")]:
        if column is None:
            continue
        rule = by_column.get(column)
        if rule is None:
            rule = ColumnRule(source=source, column=column)
            rules.append(rule)
        rule.target, rule.origin = target, "user"
        if not rule.op("normalise_phone") and any(
                r.op("normalise_phone") for r in plan.rules if r.source == source):
            rule.ops.append(Op(op="normalise_phone"))
    for column in dropped:
        by_column[column].target = None
    return rules


def _apply_rule(row: _Row, rule: ColumnRule, order_evidence, answers, questions: _Questions):
    original = row.original.get(rule.column, "")
    ops = sorted(rule.ops, key=lambda o: OP_ORDER.index(o.op))
    value = original
    if any(o.op == "trim" for o in ops):
        value = t.trim(value)
    if rule.target == FULL_NAME:
        if any(o.op == "split_name" for o in ops):
            first, last = t.split_name(value)
        else:
            first, last = value, ""
        for field, part in (("first_name", first), ("last_name", last)):
            _put(row, field, part, original)
        return
    target = rule.target
    for op in ops:
        if not value:
            break
        if op.op == "normalise_phone":
            value = t.normalise_phone(value)
        elif op.op == "parse_date":
            qid = f"date_order:{rule.source}:{rule.column}"
            order = op.date_order or order_evidence
            if not order and answers.get(qid) in ("dmy", "mdy"):
                order = answers[qid]
            parsed = t.parse_date(value, order)
            ambiguous_without_help = t.parse_date(value, None) is t.AMBIGUOUS and not (
                op.date_order or order_evidence)
            if ambiguous_without_help:
                questions.add(
                    qid, [row.key], {"row": row.key, rule.column: original},
                    type="date_order", similar="date_order",
                    title=f"Are dates in '{rule.column}' written day first or month first?",
                    detail="Ferry checked every date in this column: none has a number above 12 that would "
                           "show which one is the day. So 03/04/2025 could be 3 April or 4 March.",
                    options=_options(("dmy", "Day first (DD/MM/YYYY)"),
                                     ("mdy", "Month first (MM/DD/YYYY)"), LEAVE_OUT))
                if answers.get(qid) == REJECT:
                    row.reject.append(f"Unclear date in {rule.column}; you chose to leave it out.")
                elif not order:
                    row.blocked = True
            if parsed is not t.AMBIGUOUS:
                value = parsed
        elif op.op == "map_category":
            key = t.category_key(value)
            allowed = (FIELD[target].allowed or []) if target in FIELD else []
            match = category_match(op, target, value)
            if match:
                value = match
            else:
                value = _unknown_category(row, rule, target, key, value, allowed, answers, questions)
    _put(row, target, value, original)


def category_match(op, target: str, value: str) -> str | None:
    """The new system's word this value becomes, or None if a person has to be asked."""
    key = t.category_key(value)
    allowed = (FIELD[target].allowed or []) if target in FIELD else []
    mapping = {t.category_key(k): v for k, v in (op.mapping or {}).items()}
    if mapping.get(key) in allowed:
        return mapping[key]
    return key if key in allowed else None


def _unknown_category(row, rule, target, key, value, allowed, answers, questions) -> str:
    qid = f"category:{target}:{key}"
    label = target.replace("_", " ")
    choices = [(a, f"It means {a}") for a in allowed]
    if not FIELD[target].required:
        choices.append((BLANK, f"Load these members without a {label}"))
    questions.add(
        qid, [row.key], {"row": row.key, rule.column: row.original.get(rule.column, "")},
        type="unknown_category", similar=f"category:{target}",
        title=f"What does the {label} '{t.trim(row.original.get(rule.column, ''))}' mean?",
        detail=f"This value does not clearly match any {label} in the new system.",
        options=_options(*choices, LEAVE_OUT))
    answer = answers.get(qid)
    if answer in allowed:
        return answer
    if answer == BLANK:
        return ""
    if answer == REJECT:
        row.reject.append(f"Unknown {label} '{value}'; you chose to leave it out.")
    else:
        row.blocked = True
    return value


def _put(row: _Row, field: str, value: str, original: str):
    if value or field not in row.data:
        row.data[field] = value
    if original:
        row.raw[field] = original


def _name(row: _Row) -> str:
    return t.trim(f"{row.data.get('first_name', '')} {row.data.get('last_name', '')}").casefold()


def _valid_phone(value: str) -> bool:
    return value.isdigit() and len(value) == 10 and len(set(value)) > 1


def _group(rows: list[_Row], answers, questions: _Questions) -> list[list[_Row]]:
    parent = {r.key: r.key for r in rows}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a, b):
        parent[find(a)] = find(b)

    by_phone: dict[str, list[_Row]] = {}
    by_email: dict[tuple, _Row] = {}
    for r in rows:
        if r.reject:
            continue
        phone = r.data.get("phone", "")
        if _valid_phone(phone):
            by_phone.setdefault(phone, []).append(r)
        email = r.data.get("email", "").casefold()
        if email and _name(r):
            if (email, _name(r)) in by_email:
                union(r.key, by_email[(email, _name(r))].key)
            else:
                by_email[(email, _name(r))] = r

    for phone, members in by_phone.items():
        names: dict[str, list[_Row]] = {}
        for r in members:
            names.setdefault(_name(r), []).append(r)
        for same in names.values():
            for other in same[1:]:
                union(other.key, same[0].key)
        for a, b in combinations(sorted(names), 2):
            ra, rb = names[a][0], names[b][0]
            qid = f"duplicate:{phone}:{a}|{b}"
            same_last = (ra.data.get("last_name", "").casefold() == rb.data.get("last_name", "").casefold())
            keys = [r.key for r in names[a] + names[b]]
            q = questions.add(
                qid, keys, type="possible_duplicate",
                similar="duplicate:same_last_name" if same_last else "duplicate:different_last_name",
                title="Same phone, different names: one person or two?",
                detail="Both rows share a phone number. They could be family members or the same "
                       "person entered twice.",
                options=_options(("different", "Two different people, keep both"),
                                 ("same", "Same person, merge them")))
            if not q.examples:
                for r in (ra, rb):
                    q.examples.append({"row": r.key, "name": f"{r.data.get('first_name', '')} "
                                       f"{r.data.get('last_name', '')}".strip(),
                                       "phone": r.data.get("phone", ""), "email": r.data.get("email", ""),
                                       "birth date": r.data.get("date_of_birth", ""),
                                       "joined": r.data.get("join_date", "")})
            if answers.get(qid) == "same":
                union(rb.key, ra.key)
            elif answers.get(qid) != "different":
                for r in names[a] + names[b]:
                    r.blocked = True

    groups: dict[str, list[_Row]] = {}
    for r in rows:
        groups.setdefault(find(r.key), []).append(r)
    return list(groups.values())


def _merge(group: list[_Row], answers, questions: _Questions):
    """Combine duplicate rows. Disagreements are settled by a person, never by guessing."""
    data, raw, reasons, blocked = {}, {}, [], False
    for field in FIELD_NAMES:
        values = [(r.source, r.data.get(field, ""), r) for r in group if r.data.get(field, "")]
        raws = [r.raw[field] for r in group if r.raw.get(field)]
        if raws:
            raw[field] = list(dict.fromkeys(raws))
        distinct = {v.casefold() for _, v, _ in values}
        if len(distinct) <= 1:
            data[field] = values[0][1] if values else ""
            continue
        sources = sorted({r.source for r in group})
        winner = answers.get("conflict")
        if len(sources) > 1:
            q = questions.add(
                "conflict", [r.key for r in group],
                {"member": f"{group[0].data.get('first_name', '')} {group[0].data.get('last_name', '')}",
                 "field": field.replace("_", " "),
                 **{src: v for src, v, _ in values}},
                type="merge_conflict", similar="conflict",
                title="When the two sources disagree about a member, which one is right?",
                detail="These members appear in both sources with different values.",
                options=[])
            if not q.options:
                q.options = _options(("db", "The old database"), ("csv", "The front-desk file"), LEAVE_OUT)
            if winner == REJECT:
                reasons.append(f"Sources disagree on {field.replace('_', ' ')}; you chose to leave it out.")
                data[field] = values[0][1]
                continue
            if winner is None:
                blocked = True
                data[field] = values[0][1]
                continue
        preferred = [v for src, v, _ in values if src == winner] or [v for _, v, _ in values]
        if len({v.casefold() for v in preferred}) > 1:
            reasons.append(f"Duplicate rows in one source disagree on {field.replace('_', ' ')}.")
        data[field] = preferred[0]
    return data, raw, reasons, blocked


def _apply_answers(row: _Row, given: dict | None):
    """Put what a person said about this member on top of the source values."""
    row.base = dict(row.data)
    if not given:
        return
    row.hold, row.keep = given["hold"], given["keep"]
    for field, value in given["fields"].items():
        if field in FIELD:
            row.typed[field] = value
            row.data[field] = "" if value == LEAVE_BLANK else value


def _approved(group: list[_Row]) -> list[str]:
    approved = set()
    if any(r.keep for r in group):
        approved.add("join_date_future")
    if any(r.typed.get("last_name") == LEAVE_BLANK for r in group):
        approved.add("required:last_name")
    return sorted(approved & EXCEPTIONS)


def _problems(group: list[_Row], data: dict[str, str], answers, today) -> list[Problem]:
    """Every field that needs, or has had, a person's input. Answered ones stay listed so they can change."""
    typed = {f: v for r in group for f, v in r.typed.items()}
    kept = any(r.keep for r in group)
    if typed or kept:
        originals = []
        for r in group:
            copy = _Row(r.key, r.source, r.original)
            copy.data, copy.raw = r.base, r.raw
            originals.append(copy)
        before = _merge(originals, answers, _Questions())[0]
    else:
        before = data
    found: dict[str, dict] = {}
    for source_data in (before, data):
        record = {k: v for k, v in source_data.items() if v}
        for issue in validate_record(record, today):
            fields = [issue.field]
            if issue.code == "birth_after_join":
                fields.append("join_date")  # either date could be the wrong one
            for field in fields:
                entry = found.setdefault(field, {"messages": [], "choices": set()})
                if issue.message not in entry["messages"]:
                    entry["messages"].append(issue.message)
                if issue.code == "join_date_future":
                    entry["choices"].add("keep")
                elif issue.exception in EXCEPTIONS or (issue.kind == "format" and not FIELD[field].required):
                    entry["choices"].add("blank")
    for field in typed:
        found.setdefault(field, {"messages": ["You typed this value."], "choices": set()})
    problems = []
    for field in FIELD_NAMES:
        if field not in found:
            continue
        written = [r.raw.get(field, "") or r.base.get(field, "") for r in group]
        problems.append(Problem(
            field=field, message=" ".join(found[field]["messages"]),
            value=next((v for v in written if v), ""), type=FIELD[field].type, allowed=FIELD[field].allowed,
            choices=sorted(found[field]["choices"]), answer=typed.get(field, "")))
    return problems


def apply_plan(plan: Plan, sources: SourceData, answers: dict[str, str] | None = None,
               today: date | None = None) -> Result:
    answers = answers or {}
    given = member_answers(answers)
    questions = _Questions()
    rows: list[_Row] = []
    for source, (columns, source_rows) in sources.items():
        rules = _effective_rules(plan, source, columns, source_rows, answers, questions)
        evidence = {r.column: t.date_order_evidence(raw.get(r.column, "") for _, raw in source_rows)
                    for r in rules}
        for key, raw in source_rows:
            row = _Row(key, source, raw)
            for rule in rules:
                if rule.target and rule.column in columns:
                    _apply_rule(row, rule, evidence[rule.column], answers, questions)
            _apply_answers(row, given.get(key))
            rows.append(row)

    result = Result(total_rows=len(rows))
    seen = Counter()
    for r in rows:
        seen.update(f for f, v in r.base.items() if v)
    result.values_seen = dict(seen)
    groups = _group(rows, answers, questions) if plan.merge_duplicates else [[r] for r in rows]
    failures: Counter = Counter()
    examples: dict[str, list[str]] = {}
    taken: set[str] = set()

    for group in groups:
        keys = [r.key for r in group]
        data, raw, reasons, blocked = _merge(group, answers, questions)
        reasons = list(dict.fromkeys([x for r in group for x in r.reject] + reasons))
        blocked |= any(r.blocked for r in group)
        approved = _approved(group)
        if not blocked and not reasons:
            record = {k: v for k, v in data.items() if v}
            still_open = validate_record(record, today, approved)
            for issue in still_open:
                if issue.kind == "format":
                    failures[issue.field] += 1
                    found = examples.setdefault(issue.field, [])
                    if len(found) < 8 and record.get(issue.field):
                        found.append(record[issue.field])
            problems = _problems(group, data, answers, today)
            if problems:
                held = any(r.hold for r in group)
                name = t.trim(f"{record.get('first_name', '')} {record.get('last_name', '')}")
                questions.add(
                    "gap:" + "+".join(keys), keys, {"name": name, "phone": record.get("phone", "")},
                    type="gap", title=name or "(no name)", detail=", ".join(keys), options=[],
                    problems=problems, held=held, kept=any(r.keep for r in group),
                    done=held or not still_open)
                if held:
                    reasons = [i.message for i in still_open] + ["You chose to hold this member back."]
                else:
                    blocked = bool(still_open)
        if reasons:
            result.rejected.append(Rejected(source_keys=keys, reasons=reasons, data=data))
        elif blocked:
            result.pending.extend(keys)
        else:
            record = {k: v for k, v in data.items() if v}
            key = match_key(record)
            if key in taken:
                result.rejected.append(Rejected(
                    source_keys=keys, reasons=["The same member appears more than once."], data=data))
                continue
            taken.add(key)
            typed = sorted({f for r in group for f, v in r.typed.items() if v != LEAVE_BLANK})
            result.records.append(Record(key=key, data=record, source_keys=keys, raw=raw,
                                         typed=typed, approved=approved))

    result.format_failures = dict(failures)
    result.format_examples = examples
    result.questions = list(questions.items.values())
    return result
