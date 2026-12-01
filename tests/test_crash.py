import pytest

from evals.crash import crash_and_resume
from ferry.llm import ModelError, ScriptedModel
from tests import helpers
from tests.agent_helpers import correct_reply


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("FERRY_SECRET", "test-secret")


@pytest.mark.parametrize("batch", [1, 3, 5])  # first, middle and last of five
def test_killed_mid_load_resumes_without_double_writes_and_undoes_exactly(batch):
    result = crash_and_resume(correct_reply(), batch)
    assert result["status_after_crash"] == "interrupted"
    assert result["written_at_crash"] == batch * 25 or batch == 5
    assert result["status"] == "done" and result["reconciled"]
    assert result["resumed_from"] == f"load, batch {batch}"
    assert result["duplicate_writes"] == 0 and result["duplicate_members"] == 0
    assert result["model_calls_after_resume"] == 0 and result["steps_repeated"] == []
    assert result["undo_restored_exactly"]


def test_a_failed_model_call_resumes_from_the_last_finished_step(tmp_path):
    from ferry.agent.service import RunService

    class Flaky(ScriptedModel):
        failed = False

        def complete_json(self, system, user):
            if not Flaky.failed:
                Flaky.failed = True
                raise ModelError("The model provider is unavailable.")
            return super().complete_json(system, user)

    service = RunService(tmp_path, Flaky([correct_reply()]))
    run_id = service.start(helpers.specs("dev"))
    run = service.store.run(run_id)
    assert run["status"] == "failed" and "unavailable" in run["error"]
    service.resume(run_id)
    run = service.store.run(run_id)
    assert (run["status"], run["stage"], run["resumed"]) == ("waiting", "mapping", "mapping")
    names = [e["name"] for e in service.store.trace(run_id)]
    assert names.count("inspect") == 1 and names.count("profile") == 1
