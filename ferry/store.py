"""Ferry's own records, in SQLite."""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

TABLES = """
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, created REAL, updated REAL, status TEXT, stage TEXT, sources TEXT,
  model TEXT, error TEXT, resumed TEXT, dry_run TEXT, load TEXT, report TEXT, parent TEXT);
CREATE TABLE IF NOT EXISTS source_profiles (run_id TEXT, source TEXT, profile TEXT, samples TEXT,
  PRIMARY KEY (run_id, source));
CREATE TABLE IF NOT EXISTS mappings (run_id TEXT, source TEXT, column_name TEXT, target TEXT,
  reason TEXT, confidence REAL, origin TEXT, remembered TEXT, approved INTEGER, updated REAL,
  PRIMARY KEY (run_id, source, column_name));
CREATE TABLE IF NOT EXISTS transform_plans (run_id TEXT, version INTEGER, plan_hash TEXT, plan TEXT,
  note TEXT, created REAL, PRIMARY KEY (run_id, version));
CREATE TABLE IF NOT EXISTS questions (run_id TEXT, id TEXT, position INTEGER, body TEXT, answer TEXT,
  answered REAL, PRIMARY KEY (run_id, id));
CREATE TABLE IF NOT EXISTS approvals (seq INTEGER PRIMARY KEY, run_id TEXT, action TEXT,
  plan_hash TEXT, dataset_hash TEXT, created REAL);
CREATE TABLE IF NOT EXISTS batches (run_id TEXT, batch_no INTEGER, idempotency_key TEXT, rows INTEGER,
  status TEXT, result TEXT, PRIMARY KEY (run_id, batch_no));
CREATE TABLE IF NOT EXISTS rejected_rows (run_id TEXT, row_key TEXT, reasons TEXT, row TEXT,
  PRIMARY KEY (run_id, row_key));
CREATE TABLE IF NOT EXISTS audit_log (seq INTEGER PRIMARY KEY, run_id TEXT, created REAL, kind TEXT,
  name TEXT, status TEXT, detail TEXT, duration_ms INTEGER, tokens_in INTEGER, tokens_out INTEGER);
"""
JSON_COLUMNS = {"sources", "dry_run", "load", "report"}


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.db() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(TABLES)
            if "parent" not in [c["name"] for c in con.execute("PRAGMA table_info(runs)")]:
                con.execute("ALTER TABLE runs ADD COLUMN parent TEXT")  # records made before corrections

    @contextmanager
    def db(self):
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def query(self, sql: str, args=()) -> list[dict]:
        with self.db() as con:
            return [dict(r) for r in con.execute(sql, args)]

    def execute(self, sql: str, args=()):
        with self.db() as con:
            con.execute(sql, args)

    # ---- runs ----
    def create_run(self, run_id: str, sources: list[dict], model: str, parent: str | None = None):
        now = time.time()
        self.execute("INSERT INTO runs (id, created, updated, status, stage, sources, model, parent) "
                     "VALUES (?,?,?,?,?,?,?,?)",
                     (run_id, now, now, "running", "questions" if parent else "inspect",
                      json.dumps(sources), model, parent))

    def followups(self, run_id: str) -> list[dict]:
        """Corrections runs made for this run, oldest first."""
        return [self._decode(r) for r in
                self.query("SELECT * FROM runs WHERE parent=? ORDER BY created, rowid", (run_id,))]

    def copy_inspection(self, from_run: str, to_run: str):
        """A corrections run shows the same sources and mapping. They do not count as new approvals."""
        with self.db() as con:
            con.execute("INSERT INTO source_profiles SELECT ?, source, profile, samples FROM source_profiles "
                        "WHERE run_id=?", (to_run, from_run))
            con.execute("INSERT INTO mappings SELECT ?, source, column_name, target, reason, confidence, "
                        "origin, remembered, 0, updated FROM mappings WHERE run_id=? ORDER BY rowid",
                        (to_run, from_run))

    def update_run(self, run_id: str, **fields):
        fields = {k: json.dumps(v) if k in JSON_COLUMNS and v is not None else v for k, v in fields.items()}
        fields["updated"] = time.time()
        self.execute(f"UPDATE runs SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?",
                     [*fields.values(), run_id])

    def run(self, run_id: str) -> dict | None:
        rows = self.query("SELECT * FROM runs WHERE id=?", (run_id,))
        return self._decode(rows[0]) if rows else None

    def runs(self) -> list[dict]:
        return [self._decode(r) for r in self.query("SELECT * FROM runs ORDER BY created DESC")]

    @staticmethod
    def _decode(row: dict) -> dict:
        return {k: json.loads(v) if k in JSON_COLUMNS and v else v for k, v in row.items()}

    # ---- records written by the steps (all safe to repeat) ----
    def save_profile(self, run_id, source, profile: dict, samples: list[dict]):
        self.execute("INSERT OR REPLACE INTO source_profiles VALUES (?,?,?,?)",
                     (run_id, source, json.dumps(profile), json.dumps(samples)))

    def profiles(self, run_id) -> dict:
        return {r["source"]: {"profile": json.loads(r["profile"]), "samples": json.loads(r["samples"])}
                for r in self.query("SELECT * FROM source_profiles WHERE run_id=?", (run_id,))}

    def save_mappings(self, run_id, rules: list[dict], remembered: dict, approved: bool):
        with self.db() as con:
            for r in rules:
                con.execute("INSERT OR REPLACE INTO mappings VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (run_id, r["source"], r["column"], r["target"], r["reason"], r["confidence"],
                             r["origin"], remembered.get(f"{r['source']}.{r['column']}"),
                             int(approved), time.time()))

    def mappings(self, run_id) -> list[dict]:
        return self.query("SELECT * FROM mappings WHERE run_id=? ORDER BY rowid", (run_id,))

    def remembered_mappings(self) -> dict[str, str | None]:
        """What a person approved last time for each source column. Only ever a suggestion."""
        rows = self.query("SELECT source, column_name, target FROM mappings WHERE approved=1 ORDER BY updated")
        return {f"{r['source']}.{r['column_name']}": r["target"] for r in rows}

    def save_plan(self, run_id, version, plan_hash, plan: dict, note: str):
        self.execute("INSERT OR REPLACE INTO transform_plans VALUES (?,?,?,?,?,?)",
                     (run_id, version, plan_hash, json.dumps(plan), note, time.time()))

    def latest_plan(self, run_id) -> dict | None:
        rows = self.query("SELECT plan FROM transform_plans WHERE run_id=? ORDER BY version DESC LIMIT 1", (run_id,))
        return json.loads(rows[0]["plan"]) if rows else None

    def plan_notes(self, run_id) -> list[str]:
        return [r["note"] for r in self.query(
            "SELECT note FROM transform_plans WHERE run_id=? AND note!='' ORDER BY version", (run_id,))]

    def save_questions(self, run_id, questions: list[dict]):
        """Replace the run's questions with these, keeping the answers of those that stay."""
        ids = [q["id"] for q in questions]
        with self.db() as con:
            con.execute(f"DELETE FROM questions WHERE run_id=? AND id NOT IN ({','.join('?' * len(ids))})",
                        [run_id, *ids])
            for i, q in enumerate(questions):
                con.execute("INSERT INTO questions (run_id, id, position, body) VALUES (?,?,?,?) "
                            "ON CONFLICT(run_id, id) DO UPDATE SET body=excluded.body, position=excluded.position",
                            (run_id, q["id"], i, json.dumps(q)))

    def save_answers(self, run_id, answers: dict[str, str]):
        with self.db() as con:
            for qid, answer in answers.items():
                con.execute("UPDATE questions SET answer=?, answered=? WHERE run_id=? AND id=?",
                            (answer, time.time(), run_id, qid))

    def questions(self, run_id) -> list[dict]:
        return [{**json.loads(r["body"]), "answer": r["answer"]} for r in self.query(
            "SELECT * FROM questions WHERE run_id=? ORDER BY position", (run_id,))]

    def add_approval(self, run_id, action, plan_hash, dataset_hash):
        self.execute("INSERT INTO approvals (run_id, action, plan_hash, dataset_hash, created) "
                     "VALUES (?,?,?,?,?)", (run_id, action, plan_hash, dataset_hash, time.time()))

    def approvals(self, run_id) -> list[dict]:
        return self.query("SELECT * FROM approvals WHERE run_id=? ORDER BY seq", (run_id,))

    def set_batches(self, run_id, batches: list[dict]):
        with self.db() as con:
            con.execute("DELETE FROM batches WHERE run_id=?", (run_id,))
            for b in batches:
                con.execute("INSERT INTO batches VALUES (?,?,?,?,?,?)",
                            (run_id, b["batch_no"], b["idempotency_key"], b["rows"], "staged", None))

    def mark_batch(self, run_id, batch_no, status, result: dict):
        self.execute("UPDATE batches SET status=?, result=? WHERE run_id=? AND batch_no=?",
                     (status, json.dumps(result), run_id, batch_no))

    def batches(self, run_id) -> list[dict]:
        return self.query("SELECT * FROM batches WHERE run_id=? ORDER BY batch_no", (run_id,))

    def set_rejected(self, run_id, rows: list[dict]):
        with self.db() as con:
            con.execute("DELETE FROM rejected_rows WHERE run_id=?", (run_id,))
            for r in rows:
                con.execute("INSERT INTO rejected_rows VALUES (?,?,?,?)",
                            (run_id, r["row_key"], json.dumps(r["reasons"]), json.dumps(r["row"])))

    def rejected(self, run_id) -> list[dict]:
        return [{"row_key": r["row_key"], "reasons": json.loads(r["reasons"]), "row": json.loads(r["row"])}
                for r in self.query("SELECT * FROM rejected_rows WHERE run_id=? ORDER BY rowid", (run_id,))]

    # ---- trace ----
    def log(self, run_id, kind, name, status="ok", detail=None, duration_ms=0, tokens_in=0, tokens_out=0):
        self.execute("INSERT INTO audit_log (run_id, created, kind, name, status, detail, duration_ms, "
                     "tokens_in, tokens_out) VALUES (?,?,?,?,?,?,?,?,?)",
                     (run_id, time.time(), kind, name, status, json.dumps(detail, default=str),
                      duration_ms, tokens_in, tokens_out))

    def trace(self, run_id) -> list[dict]:
        return [{**r, "detail": json.loads(r["detail"])} for r in self.query(
            "SELECT * FROM audit_log WHERE run_id=? ORDER BY seq", (run_id,))]

    def usage(self, run_id) -> dict:
        row = self.query("SELECT COALESCE(SUM(tokens_in),0) i, COALESCE(SUM(tokens_out),0) o FROM audit_log "
                         "WHERE run_id=? AND kind='model'", (run_id,))[0]
        steps = self.query("SELECT COALESCE(SUM(duration_ms),0) ms FROM audit_log WHERE run_id=? "
                           "AND kind='step'", (run_id,))[0]
        return {"tokens_in": row["i"], "tokens_out": row["o"], "seconds": round(steps["ms"] / 1000, 1)}
