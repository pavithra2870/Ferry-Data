from datetime import date

from ferry import transforms as t
from ferry.profiling import profile_source
from ferry.validation import validate_record
from tests import helpers


def test_phone_is_normalised_or_left_exactly_as_it_was():
    for text in ["(555) 010-2345", "+1 555 010 2345", "555.010.2345", "5550102345"]:
        assert t.normalise_phone(text) == "5550102345"
    for bad in ["12345", "N/A", "0000000000", "555-01", "call 5550102345"]:
        assert t.normalise_phone(bad) == bad


def test_dates():
    assert t.parse_date("2024-03-05") == "2024-03-05"
    assert t.parse_date("05-Mar-2024") == "2024-03-05"
    assert t.parse_date("27/03/2023") == "2023-03-27"
    assert t.parse_date("04/04/2025") == "2025-04-04"
    assert t.parse_date("03/04/2025") is t.AMBIGUOUS
    assert t.parse_date("03/04/2025", "dmy") == "2025-04-03"
    assert t.parse_date("03/04/2025", "mdy") == "2025-03-04"
    assert t.parse_date("31/02/2025") == "31/02/2025"


def test_column_order_needs_proof_and_no_contradiction():
    assert t.date_order_evidence(["03/04/2025", "27/03/2023"]) == "dmy"
    assert t.date_order_evidence(["03/27/2023"]) == "mdy"
    assert t.date_order_evidence(["03/04/2025"]) is None
    assert t.date_order_evidence(["27/03/2023", "03/27/2023"]) is None


def test_split_name():
    assert t.split_name("  Asha   Rao ") == ("Asha", "Rao")
    assert t.split_name("Rao, Asha") == ("Asha", "Rao")
    assert t.split_name("Cher") == ("Cher", "")


def test_validation_reports_without_changing():
    record = {"first_name": "A", "last_name": "B", "phone": "123", "join_date": "2031-01-01",
              "status": "gold"}
    before = dict(record)
    codes = {i.code for i in validate_record(record, date(2026, 1, 1))}
    assert codes == {"bad_phone", "bad_category", "join_date_future"}
    assert record == before


def test_profile_finds_types_and_duplicates():
    columns, rows = helpers.sources("dev")["db"]
    profile = profile_source("db", columns, rows)
    kinds = {c.name: c.inferred_type for c in profile.columns}
    assert kinds["m_ph1"] == kinds["m_ph2"] == "phone"
    assert kinds["dt_jn"] == "date" and kinds["eml"] == "email" and kinds["m_id"] == "number"
    assert next(c for c in profile.columns if c.name == "dt_jn").date_order == "dmy"
    assert profile.duplicate_phone_groups >= 4 and profile.duplicate_email_groups >= 4
