import csv
import io
import json

import pytest
from fastapi.testclient import TestClient

from evals.metrics import oracle_answers
from ferry import datagen
from ferry.api import create_app
from ferry.engine import Question
from tests.agent_helpers import make_service


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FERRY_SECRET", "test-secret")
    with TestClient(create_app(make_service(tmp_path), background=False)) as c:
        yield c


def test_the_whole_flow_over_http(client):
    truth = datagen.load_answers("dev")
    listing = client.get("/api/sources").json()["datasets"]
    assert {d["id"] for d in listing} >= {"dev", "final"}
    run_id = client.post("/api/runs", json={"dataset": "dev", "table": "members_old",
                                            "file": "front_desk.csv"}).json()["id"]
    view = client.get(f"/api/runs/{run_id}").json()
    assert (view["status"], view["stage"]) == ("waiting", "mapping")
    assert next(m for m in view["mapping"] if m["column"] == "m_ph1")["target"] == "phone"
    assert client.post(f"/api/runs/{run_id}/answers", json={"answers": {}}).status_code == 409
    assert view["downloads"] == []
    assert client.get(f"/api/runs/{run_id}/downloads/members.csv").status_code == 409

    match = next(m for m in view["value_matches"] if m["becomes"] and not m["same_word"])
    choice = {k: match[k] for k in ("source", "column", "value", "becomes")}
    bad = client.post(f"/api/runs/{run_id}/mapping", json={"values": [{**choice, "becomes": "nonsense"}]})
    assert bad.status_code == 409
    assert client.post(f"/api/runs/{run_id}/mapping", json={"edits": [], "values": [choice]}).status_code == 200
    for _ in range(80):
        view = client.get(f"/api/runs/{run_id}").json()
        if view["stage"] != "questions":
            break
        q = next(q for q in view["questions"] if (not q["done"] if q["type"] == "gap" else not q["answer"]))
        answers = oracle_answers(Question.model_validate(q), truth)
        client.post(f"/api/runs/{run_id}/answers", json={"answers": answers})
    assert (view["status"], view["stage"]) == ("waiting", "dry_run")
    assert view["dry_run"]["records"] and view["rejected"] and not view["can_undo"]

    client.post(f"/api/runs/{run_id}/decision",
                json={"action": "approve", "plan_hash": view["dry_run"]["plan_hash"]})
    view = client.get(f"/api/runs/{run_id}").json()
    assert view["status"] == "done" and view["report"]["passed"] and view["can_undo"]

    trace = client.get(f"/api/runs/{run_id}/trace").json()
    assert any(e["label"] == "Wrote a batch" for e in trace["events"])
    assert "approval_token" not in json.dumps(trace)

    assert view["downloads"] == ["left-out", "members", "report"]

    def sheet(kind):
        response = client.get(f"/api/runs/{run_id}/downloads/{kind}.csv")
        assert response.status_code == 200 and "attachment" in response.headers["content-disposition"]
        return list(csv.DictReader(io.StringIO(response.text.lstrip("\ufeff"), newline="")))

    left, members = sheet("left-out"), sheet("members")
    assert sorted(r["row"] for r in left) == sorted(r["row_key"] for r in view["rejected"])
    assert all(r["why left out"] for r in left)
    assert len(members) == view["report"]["loaded"]
    assert sum(r["what happened"] == "new member" for r in members) == view["report"]["inserted"]
    assert all(r["now"] == "in the new system" and r["source rows"] and r["phone"] for r in members)
    assert {r["item"]: r["value"] for r in sheet("report")}["count check"] == "Passed"
    assert client.get(f"/api/runs/{run_id}/downloads/secrets.csv").status_code == 404

    assert client.post(f"/api/runs/{run_id}/undo", json={"confirm": False}).status_code == 400
    assert client.post(f"/api/runs/{run_id}/undo", json={"confirm": True}).status_code == 200
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "undone"
    assert len(sheet("members")) == len(members)
    assert not any(r["now"] == "in the new system" for r in sheet("members"))
    assert {r["item"]: r["value"] for r in sheet("report")}["state now"].startswith("Undone")


def test_bad_requests_get_plain_errors(client):
    response = client.post("/api/runs", json={"dataset": "../..", "table": "x", "file": "y"})
    assert response.status_code == 400 and "data sets" in response.json()["detail"]
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/runs", headers={"host": "evil.example"}).status_code == 400
