from ferry import datagen
from ferry.agent.service import RunService
from ferry.llm import ScriptedModel
from tests import helpers


def reply_for(plan) -> dict:
    """What a perfect model would answer, in the model's reply format."""
    return {"columns": [{"source": r.source, "column": r.column, "target": r.target,
                         "confidence": 0.95, "reason": "test",
                         "ops": [o.model_dump(exclude_none=True) for o in r.ops]} for r in plan.rules]}


def correct_reply(dataset="dev") -> dict:
    return reply_for(helpers.correct_plan(dataset, helpers.sources(dataset)))


def make_service(directory, *replies, dataset="dev") -> RunService:
    service = RunService(directory, ScriptedModel(list(replies) or [correct_reply(dataset)]))
    if not service.target.members():
        service.target.seed(datagen.load_answers(dataset)["existing_target"])
    return service
