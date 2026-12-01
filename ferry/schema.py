"""The target system's member entity. Shared by the generator, validator and target."""
from pydantic import BaseModel

STATUSES = ["active", "frozen", "cancelled"]
PLANS = ["monthly", "quarterly", "annual"]


class TargetField(BaseModel):
    name: str
    type: str  # text | phone | email | date | category
    required: bool
    description: str
    allowed: list[str] | None = None


FIELDS = [
    TargetField(name="first_name", type="text", required=True, description="Member's given name"),
    TargetField(name="last_name", type="text", required=True, description="Member's family name"),
    TargetField(name="phone", type="phone", required=True, description="Primary phone, 10 digits"),
    TargetField(name="secondary_phone", type="phone", required=False, description="Other phone, 10 digits"),
    TargetField(name="email", type="email", required=False, description="Email address"),
    TargetField(name="join_date", type="date", required=True, description="Date joined, YYYY-MM-DD"),
    TargetField(name="date_of_birth", type="date", required=False, description="Birth date, YYYY-MM-DD"),
    TargetField(name="status", type="category", required=True, description="Membership status", allowed=STATUSES),
    TargetField(name="plan", type="category", required=False, description="Billing plan", allowed=PLANS),
]
FIELD = {f.name: f for f in FIELDS}
FIELD_NAMES = [f.name for f in FIELDS]

# Pseudo target: one source column that must be split into first_name and last_name.
FULL_NAME = "full_name"
