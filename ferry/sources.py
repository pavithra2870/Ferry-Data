"""Read-only access to the two sources. Plain code uses this to run rules on every row."""
import csv
import sqlite3
from pathlib import Path

from pydantic import BaseModel


class SourceSpec(BaseModel):
    id: str  # "db" or "csv"; also the prefix of every row key
    path: str
    table: str | None = None  # database sources only

    @property
    def label(self) -> str:
        name = Path(self.path).name
        return f"{name} / {self.table}" if self.table else name


def connect_readonly(path: str) -> sqlite3.Connection:
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def list_tables(path: str) -> list[str]:
    con = connect_readonly(path)
    try:
        return [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    finally:
        con.close()


def read_rows(spec: SourceSpec, limit: int | None = None) -> tuple[list[str], list[tuple[str, dict]]]:
    """Return (columns, [(row_key, {column: text})])."""
    if spec.table:
        if spec.table not in list_tables(spec.path):
            raise ValueError(f"Table '{spec.table}' is not in {Path(spec.path).name}.")
        con = connect_readonly(spec.path)
        try:
            sql = f"SELECT * FROM {quote(spec.table)}" + (f" LIMIT {int(limit)}" if limit else "")
            cur = con.execute(sql)
            columns = [d[0] for d in cur.description]
            rows = [(f"{spec.id}:{i}", {c: "" if v is None else str(v) for c, v in zip(columns, r)})
                    for i, r in enumerate(cur, 1)]
        finally:
            con.close()
        return columns, rows
    with open(spec.path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        columns = list(reader.fieldnames or [])
        if not columns:
            raise ValueError(f"{Path(spec.path).name} is empty or has no header row.")
        rows = []
        for i, r in enumerate(reader, 1):
            if limit and i > limit:
                break
            rows.append((f"{spec.id}:{i}", {c: r.get(c) or "" for c in columns}))
    return columns, rows
