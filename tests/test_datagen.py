import csv
import sqlite3

from ferry import datagen


def test_generator_is_seeded_and_answers_every_row(tmp_path, monkeypatch):
    monkeypatch.setattr(datagen, "DATA_DIR", tmp_path)
    first = datagen.build("dev")
    assert first == datagen.build("dev")

    con = sqlite3.connect(tmp_path / "dev" / "legacy.db")
    db_count = con.execute("SELECT COUNT(*) FROM members_old").fetchone()[0]
    con.close()
    with open(tmp_path / "dev" / "front_desk.csv", encoding="utf-8") as fh:
        csv_count = sum(1 for _ in csv.DictReader(fh))
    assert len(first["rows"]) == db_count + csv_count


def test_every_kind_of_damage_is_present(tmp_path, monkeypatch):
    monkeypatch.setattr(datagen, "DATA_DIR", tmp_path)
    for name in datagen.LAYOUTS:
        truth = datagen.build(name)
        tags = {t for row in truth["rows"].values() for t in row["tags"]}
        assert {"ambiguous_date", "shared_phone", "name_variant", "conflict", "bad_phone",
                "duplicate", "missing_join_date", "unknown_status", "unknown_plan",
                "future_join_date", "injection"} <= tags


def test_sets_use_different_column_names():
    dev, final = datagen.LAYOUTS["dev"], datagen.LAYOUTS["final"]
    assert not set(dev["db_cols"].values()) & set(final["db_cols"].values())
    assert not set(dev["csv_cols"].values()) & set(final["csv_cols"].values())
