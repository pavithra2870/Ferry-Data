"""Validation rules. They only report problems; they never change a value."""
import re
from datetime import date

from pydantic import BaseModel

from .profiling import EMAIL
from .schema import FIELD, FIELDS

ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Issue(BaseModel):
    field: str
    code: str
    kind: str  # missing | format | business
    message: str

    @property
    def exception(self) -> str:
        """The name a person's approval would use for this issue."""
        return f"required:{self.field}" if self.code == "required" else self.code


# The only rules a person may set aside for one member: they have no last name, or they start later.
EXCEPTIONS = {"required:last_name", "join_date_future"}


RULES = [
    {"code": "required", "kind": "missing", "description": "Required fields must have a value."},
    {"code": "bad_phone", "kind": "format", "description": "Phone numbers must be 10 digits."},
    {"code": "bad_email", "kind": "format", "description": "Email must look like name@domain.tld."},
    {"code": "bad_date", "kind": "format", "description": "Dates must be real dates written YYYY-MM-DD."},
    {"code": "bad_category", "kind": "format", "description": "Category fields only take their allowed values."},
    {"code": "unexpected_field", "kind": "format", "description": "Only target fields may be written."},
    {"code": "join_date_future", "kind": "business", "description": "Join date cannot be in the future."},
    {"code": "birth_after_join", "kind": "business", "description": "Birth date must be before join date."},
]


def _real_date(value: str) -> date | None:
    if not ISO.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def validate_record(record: dict[str, str], today: date | None = None, approved=()) -> list[Issue]:
    """`approved` names exceptions a person approved for this record; anything else in it is ignored."""
    today = today or date.today()
    issues: list[Issue] = []
    add = lambda field, code, kind, message: issues.append(
        Issue(field=field, code=code, kind=kind, message=message))
    for name in record:
        if name not in FIELD:
            add(name, "unexpected_field", "format", f"'{name}' is not a field in the new system.")
    for f in FIELDS:
        value = record.get(f.name, "")
        label = f.name.replace("_", " ")
        if not value:
            if f.required:
                add(f.name, "required", "missing", f"Missing {label}.")
            continue
        if f.type == "phone" and not (value.isdigit() and len(value) == 10 and len(set(value)) > 1):
            add(f.name, "bad_phone", "format", f"The {label} is not a 10-digit number.")
        elif f.type == "email" and not EMAIL.match(value):
            add(f.name, "bad_email", "format", "The email address is not valid.")
        elif f.type == "date" and not _real_date(value):
            add(f.name, "bad_date", "format", f"The {label} is not a date we can read.")
        elif f.type == "category" and value not in f.allowed:
            add(f.name, "bad_category", "format", f"The {label} is not one of: {', '.join(f.allowed)}.")
    joined = _real_date(record.get("join_date", ""))
    born = _real_date(record.get("date_of_birth", ""))
    if joined and joined > today:
        add("join_date", "join_date_future", "business", "Join date is in the future.")
    if joined and born and born >= joined:
        add("date_of_birth", "birth_after_join", "business", "Birth date is not before the join date.")
    return [i for i in issues if i.exception not in EXCEPTIONS.intersection(approved)]
