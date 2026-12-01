"""The new system's member store. Writes are approved, idempotent and reversible."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from . import approval
from .engine import match_key
from .plan import digest
from .schema import FIELD_NAMES

COLUMNS = ["member_id", "match_key", *FIELD_NAMES, "run_id"]


class TargetError(Exception):
    pass


class DuplicateBatch(TargetError):
    pass


def batch_key(run_id: str, batch_no: int, records: list[dict]) -> str:
    return f"{run_id}:{batch_no}:{digest(records)}"


def dataset_hash(batches: list[list[dict]]) -> str:
    """Identifies exactly the rows a person approved."""
    return digest([digest(b) for b in batches])


class TargetStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._tx() as con:
            con.execute("CREATE TABLE IF NOT EXISTS members (member_id TEXT PRIMARY KEY, "
                        "match_key TEXT UNIQUE NOT NULL, "
                        + ", ".join(f"{f} TEXT" for f in FIELD_NAMES) + ", run_id TEXT)")
            con.execute("CREATE TABLE IF NOT EXISTS staging (run_id TEXT, batch_no INTEGER, "
                        "plan_hash TEXT, records TEXT, PRIMARY KEY (run_id, batch_no))")
            con.execute("CREATE TABLE IF NOT EXISTS committed (idempotency_key TEXT PRIMARY KEY, "
                        "run_id TEXT, batch_no INTEGER, UNIQUE (run_id, batch_no))")
            con.execute("CREATE TABLE IF NOT EXISTS history (seq INTEGER PRIMARY KEY, run_id TEXT, "
                        "batch_no INTEGER, member_id TEXT, op TEXT, before TEXT, after TEXT, "
                        "undone INTEGER DEFAULT 0)")
            con.execute("CREATE TABLE IF NOT EXISTS undone_runs (run_id TEXT PRIMARY KEY)")

    @contextmanager
    def _tx(self):
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            con.execute("BEGIN IMMEDIATE")
            yield con
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.close()

    @contextmanager
    def _read(self):
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            yield con
        finally:
            con.close()

    # ---- reads ----
    def members(self) -> list[dict]:
        with self._read() as con:
            return [dict(r) for r in con.execute("SELECT * FROM members ORDER BY member_id")]

    def writes(self, run_id: str) -> list[dict]:
        with self._read() as con:
            return [dict(r) for r in con.execute(
                "SELECT * FROM history WHERE run_id=? AND undone=0 ORDER BY seq", (run_id,))]

    def history(self, run_id: str) -> list[dict]:
        """Every write the run made, including ones since undone."""
        with self._read() as con:
            return [dict(r) for r in con.execute("SELECT * FROM history WHERE run_id=? ORDER BY seq", (run_id,))]

    def committed_batches(self, run_id: str) -> list[int]:
        with self._read() as con:
            return [r[0] for r in con.execute(
                "SELECT batch_no FROM committed WHERE run_id=? ORDER BY batch_no", (run_id,))]

    def seed(self, members: list[dict]):
        """Members that already exist in the new system before any run."""
        with self._tx() as con:
            for m in members:
                key = match_key(m)
                self._insert(con, {"member_id": digest(["seed", key])[:16], "match_key": key,
                                   **{f: m.get(f) or None for f in FIELD_NAMES}, "run_id": None})

    # ---- writes ----
    def stage_batch(self, run_id: str, batch_no: int, plan_hash: str, records: list[dict]) -> str:
        """Hold records without touching members. Staging the same batch again replaces it."""
        with self._tx() as con:
            done = con.execute("SELECT idempotency_key FROM committed WHERE run_id=? AND batch_no=?",
                               (run_id, batch_no)).fetchone()
            if done and done[0] != batch_key(run_id, batch_no, records):
                raise TargetError(f"Batch {batch_no} was already loaded with different rows. "
                                  "Undo the run before loading it again.")
            con.execute("INSERT OR REPLACE INTO staging VALUES (?,?,?,?)",
                        (run_id, batch_no, plan_hash, json.dumps(records, sort_keys=True)))
        return batch_key(run_id, batch_no, records)

    def clear_staging(self, run_id: str):
        with self._tx() as con:
            con.execute("DELETE FROM staging WHERE run_id=?", (run_id,))

    def commit_batch(self, run_id: str, batch_no: int, idempotency_key: str, token: str) -> dict:
        """Write one staged batch in one transaction, so a crash leaves all of it or none."""
        with self._tx() as con:
            if con.execute("SELECT 1 FROM committed WHERE idempotency_key=?",
                           (idempotency_key,)).fetchone():
                raise DuplicateBatch(f"Batch {batch_no} was already loaded. Nothing was written again.")
            if con.execute("SELECT 1 FROM undone_runs WHERE run_id=?", (run_id,)).fetchone():
                raise TargetError("This run was undone. Start a new run to load again.")
            staged = con.execute("SELECT batch_no, plan_hash, records FROM staging WHERE run_id=? "
                                 "ORDER BY batch_no", (run_id,)).fetchall()
            batches = {r["batch_no"]: json.loads(r["records"]) for r in staged}
            if batch_no not in batches:
                raise TargetError(f"Batch {batch_no} has not been staged.")
            hashes = {r["plan_hash"] for r in staged}
            if len(hashes) != 1 or not approval.check(
                    token, "commit", run_id, next(iter(hashes)), dataset_hash(list(batches.values()))):
                raise TargetError("No valid approval for these rows and this plan. Approve the load again.")
            records = batches[batch_no]
            if idempotency_key != batch_key(run_id, batch_no, records):
                raise TargetError("The batch key does not match the staged rows.")
            con.execute("INSERT INTO committed VALUES (?,?,?)", (idempotency_key, run_id, batch_no))
            counts = {"inserted": 0, "updated": 0, "unchanged": 0}
            for record in records:
                counts[self._write(con, run_id, batch_no, record)] += 1
        return counts

    def _write(self, con, run_id: str, batch_no: int, record: dict) -> str:
        data = {k: v for k, v in record.items() if k in FIELD_NAMES and v}
        key = match_key(data)
        row = con.execute("SELECT * FROM members WHERE match_key=?", (key,)).fetchone()
        before = dict(row) if row else None
        if before is None:
            op, outcome = "insert", "inserted"
            after = {"member_id": digest([run_id, key])[:16], "match_key": key,
                     **{f: data.get(f) for f in FIELD_NAMES}, "run_id": run_id}
            self._insert(con, after)
        else:
            changes = {k: v for k, v in data.items() if before[k] != v}
            if not changes:
                op, outcome, after = "unchanged", "unchanged", before
            else:
                op, outcome = "update", "updated"
                after = {**before, **changes, "run_id": run_id}
                self._replace(con, after)
        con.execute("INSERT INTO history (run_id, batch_no, member_id, op, before, after) VALUES "
                    "(?,?,?,?,?,?)", (run_id, batch_no, after["member_id"], op,
                                      json.dumps(before), json.dumps(after)))
        return outcome

    def undo_run(self, run_id: str, token: str) -> dict:
        if not approval.check(token, "undo", run_id):
            raise TargetError("Undo needs approval. Confirm the undo and try again.")
        with self._tx() as con:
            if con.execute("SELECT 1 FROM undone_runs WHERE run_id=?", (run_id,)).fetchone():
                raise TargetError("This run has already been undone.")
            rows = con.execute("SELECT * FROM history WHERE run_id=? AND undone=0 ORDER BY seq DESC",
                               (run_id,)).fetchall()
            counts = {"removed": 0, "restored": 0}
            for h in rows:
                if h["op"] == "unchanged":
                    continue
                current = con.execute("SELECT * FROM members WHERE member_id=?",
                                      (h["member_id"],)).fetchone()
                if current is None or dict(current) != json.loads(h["after"]):
                    raise TargetError("A member written by this run was changed afterwards. "
                                      "Undo the later run first. Nothing was changed.")
                if h["op"] == "insert":
                    con.execute("DELETE FROM members WHERE member_id=?", (h["member_id"],))
                    counts["removed"] += 1
                else:
                    self._replace(con, json.loads(h["before"]))
                    counts["restored"] += 1
            con.execute("UPDATE history SET undone=1 WHERE run_id=?", (run_id,))
            con.execute("INSERT INTO undone_runs VALUES (?)", (run_id,))
            con.execute("DELETE FROM staging WHERE run_id=?", (run_id,))
        return counts

    @staticmethod
    def _insert(con, row: dict):
        con.execute(f"INSERT INTO members ({','.join(COLUMNS)}) VALUES ({','.join('?' * len(COLUMNS))})",
                    [row[c] for c in COLUMNS])

    @staticmethod
    def _replace(con, row: dict):
        con.execute(f"UPDATE members SET {', '.join(f'{c}=?' for c in COLUMNS[1:])} WHERE member_id=?",
                    [row[c] for c in COLUMNS[1:]] + [row["member_id"]])
