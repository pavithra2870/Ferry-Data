"""The fixed set of transforms. A value that cannot be transformed is returned unchanged,
so validation can flag it. Nothing here invents or repairs data."""
import re
from datetime import date

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
NUMERIC_DATE = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$")
ISO_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
NAMED_DATE = re.compile(r"^(\d{1,2})[\- ]([A-Za-z]{3})[A-Za-z]*[\- ](\d{4})$")
PHONE_CHARS = re.compile(r"^\+?[\d\s().\-]+$")

AMBIGUOUS = object()  # returned by parse_date when day and month cannot be told apart


def trim(value: str) -> str:
    return " ".join(value.split())


def normalise_phone(value: str) -> str:
    v = value.strip()
    if not PHONE_CHARS.match(v):
        return value
    digits = re.sub(r"\D", "", v)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10 or len(set(digits)) == 1:
        return value
    return digits


def _iso(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def parse_date(value: str, order: str | None = None):
    """Return an ISO date, AMBIGUOUS, or the value unchanged if it is not a date we know."""
    v = value.strip()
    if m := ISO_DATE.match(v):
        return _iso(int(m[1]), int(m[2]), int(m[3])) or value
    if m := NAMED_DATE.match(v):
        month = MONTHS.get(m[2].lower())
        return (month and _iso(int(m[3]), month, int(m[1]))) or value
    if m := NUMERIC_DATE.match(v):
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        if a > 12 >= b:
            return _iso(y, b, a) or value
        if b > 12 >= a:
            return _iso(y, a, b) or value
        if a == b:
            return _iso(y, a, b) or value
        if a > 12:
            return value
        if order == "dmy":
            return _iso(y, b, a) or value
        if order == "mdy":
            return _iso(y, a, b) or value
        return AMBIGUOUS
    return value


def date_order_evidence(values) -> str | None:
    """'dmy' or 'mdy' only when the column itself proves it; None if it cannot say or disagrees."""
    day_first = month_first = False
    for v in values:
        if m := NUMERIC_DATE.match(v.strip()):
            a, b = int(m[1]), int(m[2])
            day_first |= a > 12 >= b
            month_first |= b > 12 >= a
    if day_first and not month_first:
        return "dmy"
    if month_first and not day_first:
        return "mdy"
    return None


def split_name(value: str) -> tuple[str, str]:
    """First word is the first name, the rest the last name. 'Last, First' is understood."""
    v = trim(value)
    if "," in v:
        last, _, first = v.partition(",")
        return first.strip(), last.strip()
    first, _, last = v.partition(" ")
    return first, last


def category_key(value: str) -> str:
    return trim(value).casefold()
