"""Profile source columns in plain code: types, blanks, distinct values, formats, duplicates."""
import re
from collections import Counter

from pydantic import BaseModel

from . import transforms as t

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ColumnProfile(BaseModel):
    name: str
    inferred_type: str  # empty | phone | date | email | category | number | text
    total: int
    blanks: int
    distinct: int
    formats: dict[str, int]
    date_order: str | None = None
    top_values: list[tuple[str, int]]
    samples: list[str]


class SourceProfile(BaseModel):
    source: str
    rows: int
    columns: list[ColumnProfile]
    duplicate_phone_groups: int
    duplicate_email_groups: int


def value_format(v: str) -> str:
    v = v.strip()
    if t.ISO_DATE.match(v):
        return "date: YYYY-MM-DD"
    if t.NAMED_DATE.match(v):
        return "date: DD-Mon-YYYY"
    if t.NUMERIC_DATE.match(v):
        return "date: NN/NN/YYYY"
    if EMAIL.match(v):
        return "email"
    if v.isdigit() and len(v) < 7:
        return "number"
    if t.PHONE_CHARS.match(v) and 7 <= len(re.sub(r"\D", "", v)) <= 13:
        return "phone"
    return "text"


def profile_column(name: str, values: list[str]) -> ColumnProfile:
    filled = [v for v in values if v.strip()]
    counts = Counter(filled)
    formats = Counter(value_format(v) for v in filled)
    share = lambda prefix: sum(n for f, n in formats.items() if f.startswith(prefix)) / max(len(filled), 1)
    if not filled:
        kind = "empty"
    elif share("date") >= 0.6:
        kind = "date"
    elif share("email") >= 0.6:
        kind = "email"
    elif share("phone") >= 0.6:
        kind = "phone"
    elif share("number") >= 0.9:
        kind = "number"
    elif len({v.strip().casefold() for v in filled}) <= max(15, len(filled) // 10):
        kind = "category"
    else:
        kind = "text"
    return ColumnProfile(
        name=name, inferred_type=kind, total=len(values), blanks=len(values) - len(filled),
        distinct=len(counts), formats=dict(formats),
        date_order=t.date_order_evidence(filled) if kind == "date" else None,
        top_values=counts.most_common(20), samples=list(counts)[:5])


def profile_source(source: str, columns: list[str], rows: list[tuple[str, dict]]) -> SourceProfile:
    profiles = [profile_column(c, [r[c] for _, r in rows]) for c in columns]
    phone_columns = [p.name for p in profiles if p.inferred_type == "phone"]
    phones = Counter()
    for _, r in rows:
        for c in phone_columns[:1]:
            n = t.normalise_phone(r[c])
            if n.isdigit() and len(n) == 10:
                phones[n] += 1
    email_columns = [p.name for p in profiles if p.inferred_type == "email"]
    emails = Counter(r[c].strip().casefold() for _, r in rows for c in email_columns[:1] if r[c].strip())
    return SourceProfile(
        source=source, rows=len(rows), columns=profiles,
        duplicate_phone_groups=sum(1 for n in phones.values() if n > 1),
        duplicate_email_groups=sum(1 for n in emails.values() if n > 1))
