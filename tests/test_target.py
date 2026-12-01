import pytest

from ferry import approval
from ferry.target import DuplicateBatch, TargetError, TargetStore, dataset_hash

OLD = {"first_name": "Asha", "last_name": "Rao", "phone": "5550000001", "email": "old@example.com",
       "join_date": "2022-01-01", "status": "active"}
UPDATE = {**OLD, "email": "new@example.com", "plan": "annual"}
NEW = {"first_name": "Ben", "last_name": "Gill", "phone": "5550000002", "join_date": "2023-02-02",
       "status": "frozen"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("FERRY_SECRET", "test-secret")
    s = TargetStore(tmp_path / "target.db")
    s.seed([OLD])
    return s


def stage(store, run_id, batches, plan_hash="h1"):
    keys = [store.stage_batch(run_id, i, plan_hash, b) for i, b in enumerate(batches, 1)]
    token = approval.sign("commit", run_id, plan_hash, dataset_hash(batches))
    return keys, token


def test_commit_needs_an_approval_for_exactly_these_rows_and_plan(store):
    keys, token = stage(store, "r1", [[NEW]])
    with pytest.raises(TargetError, match="approval"):
        store.commit_batch("r1", 1, keys[0], "forged")
    changed, _ = stage(store, "r1", [[NEW]], plan_hash="h2")
    with pytest.raises(TargetError, match="approval"):
        store.commit_batch("r1", 1, changed[0], token)  # the plan changed, approval is void
    edited, _ = stage(store, "r1", [[{**NEW, "status": "active"}]])
    with pytest.raises(TargetError, match="approval"):
        store.commit_batch("r1", 1, edited[0], token)  # the rows changed
    assert len(store.members()) == 1


def test_repeated_batch_is_rejected(store):
    keys, token = stage(store, "r1", [[UPDATE, NEW]])
    assert store.commit_batch("r1", 1, keys[0], token) == {"inserted": 1, "updated": 1, "unchanged": 0}
    with pytest.raises(DuplicateBatch):
        store.commit_batch("r1", 1, keys[0], token)
    assert len(store.members()) == 2


def test_undo_restores_the_exact_earlier_state(store):
    before = store.members()
    keys, token = stage(store, "r1", [[UPDATE], [NEW]])
    for i, key in enumerate(keys, 1):
        store.commit_batch("r1", i, key, token)
    assert {m["run_id"] for m in store.members()} == {"r1"}
    with pytest.raises(TargetError, match="approval"):
        store.undo_run("r1", token)  # a load approval is not an undo approval
    assert store.undo_run("r1", approval.sign("undo", "r1")) == {"removed": 1, "restored": 1}
    assert store.members() == before
    with pytest.raises(TargetError, match="already been undone"):
        store.undo_run("r1", approval.sign("undo", "r1"))


def test_undo_refuses_to_overwrite_a_later_run(store):
    keys, token = stage(store, "r1", [[NEW]])
    store.commit_batch("r1", 1, keys[0], token)
    keys2, token2 = stage(store, "r2", [[{**NEW, "status": "active"}]])
    store.commit_batch("r2", 1, keys2[0], token2)
    after = store.members()
    with pytest.raises(TargetError, match="later run"):
        store.undo_run("r1", approval.sign("undo", "r1"))
    assert store.members() == after
