"""HTTP API for the UI. Local only: there are no user accounts.

    python -m ferry.api
"""
import csv
import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field

from . import corrections, downloads, gaps
from .agent.service import RunError, RunService
from .config import data_dir
from .report import run_view, summary, trace_view
from .sources import SourceSpec, list_tables, read_rows

log = logging.getLogger(__name__)


class NewRun(BaseModel):
    dataset: str
    table: str
    file: str


class MappingEdit(BaseModel):
    source: str
    column: str
    target: str | None


class ValueMatch(BaseModel):
    source: str
    column: str
    value: str
    becomes: str | None  # None: ask me


class Mapping(BaseModel):
    edits: list[MappingEdit] = []
    values: list[ValueMatch] = []


class Answers(BaseModel):
    answers: dict[str, str]


class Sheet(BaseModel):
    csv: str = Field(max_length=1_000_000)


class Decision(BaseModel):
    action: str
    plan_hash: str = ""


class Confirm(BaseModel):
    confirm: bool


def datasets() -> dict[str, Path]:
    return {p.name: p for p in sorted(data_dir().glob("*")) if (p / "legacy.db").is_file()}


def _preview(spec: SourceSpec) -> dict:
    columns, rows = read_rows(spec)
    return {"columns": columns, "rows": len(rows), "sample": [r for _, r in rows[:5]]}


def source_listing() -> list[dict]:
    out = []
    for name, folder in datasets().items():
        database = str(folder / "legacy.db")
        out.append({
            "id": name, "database": "legacy.db",
            "tables": [{"name": t, **_preview(SourceSpec(id="db", path=database, table=t))}
                       for t in list_tables(database)],
            "files": [{"name": f.name, **_preview(SourceSpec(id="csv", path=str(f)))}
                      for f in sorted(folder.glob("*.csv"))]})
    return out


def create_app(service: RunService | None = None, background: bool = True) -> FastAPI:
    busy: set[str] = set()
    lock = threading.Lock()
    creating = threading.Lock()  # two uploads at once must not make two corrections runs

    @asynccontextmanager
    async def lifespan(app):
        app.state.service = service or RunService()
        app.state.service.mark_interrupted()
        _seed_target(app.state.service)
        yield

    app = FastAPI(title="Ferry", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])

    def svc() -> RunService:
        return app.state.service

    def start(run_id: str, prepare):
        """Check the request, then run the agent without making the browser wait."""
        with lock:
            if run_id in busy:
                raise HTTPException(409, "This run is already working. Wait a moment.")
            try:
                graph_input = prepare()
            except RunError as err:
                raise HTTPException(409, str(err)) from err
            busy.add(run_id)
            svc().store.update_run(run_id, status="running", error=None)

        def work():
            try:
                svc().drive(run_id, graph_input)
            except Exception:
                log.exception("Run %s stopped", run_id)
                svc().store.update_run(run_id, status="interrupted")
            finally:
                busy.discard(run_id)

        if background:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()
        return {"id": run_id}

    def existing(run_id: str) -> dict:
        run = svc().store.run(run_id)
        if not run:
            raise HTTPException(404, "That run does not exist.")
        return run

    @app.get("/api/sources")
    def sources():
        return {"datasets": source_listing()}

    @app.get("/api/runs")
    def runs():
        return {"runs": [summary(svc(), r) for r in svc().store.runs()]}

    @app.post("/api/runs")
    def new_run(body: NewRun):
        folder = datasets().get(body.dataset)
        if not folder:
            raise HTTPException(400, "Pick one of the listed data sets.")
        if body.table not in list_tables(str(folder / "legacy.db")):
            raise HTTPException(400, "Pick one of the listed tables.")
        if body.file not in [f.name for f in folder.glob("*.csv")]:
            raise HTTPException(400, "Pick one of the listed files.")
        run_id, graph_input = svc().create([
            SourceSpec(id="db", path=str(folder / "legacy.db"), table=body.table),
            SourceSpec(id="csv", path=str(folder / body.file))])
        return start(run_id, lambda: graph_input)

    @app.get("/api/runs/{run_id}")
    def one_run(run_id: str):
        return run_view(svc(), existing(run_id))

    @app.get("/api/runs/{run_id}/trace")
    def trace(run_id: str):
        existing(run_id)
        return trace_view(svc(), run_id)

    @app.post("/api/runs/{run_id}/mapping")
    def mapping(run_id: str, body: Mapping):
        existing(run_id)
        value = {"edits": [e.model_dump() for e in body.edits], "values": [v.model_dump() for v in body.values]}
        return start(run_id, lambda: svc().answer_input(run_id, "mapping", value))

    @app.post("/api/runs/{run_id}/answers")
    def answers(run_id: str, body: Answers):
        existing(run_id)
        return start(run_id, lambda: svc().answer_input(run_id, "questions", body.model_dump()))

    def csv_file(text: str, name: str) -> Response:
        return Response("\ufeff" + text, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})

    @app.get("/api/runs/{run_id}/gaps.csv")
    def gap_sheet(run_id: str):
        existing(run_id)
        return csv_file(gaps.to_csv(svc().store.questions(run_id)), f"ferry-gaps-{run_id}")

    @app.get("/api/runs/{run_id}/downloads/{kind}.csv")
    def download(run_id: str, kind: str):
        run = existing(run_id)
        build = {"left-out": downloads.left_out, "members": downloads.loaded_members,
                 "report": downloads.run_report}.get(kind)
        if not build:
            raise HTTPException(404, "There is no such download.")
        if kind not in run_view(svc(), run)["downloads"]:
            raise HTTPException(409, "That download is ready only after the load has written something.")
        return csv_file(build(svc(), run), f"ferry-{kind}-{run_id}")

    @app.post("/api/runs/{run_id}/gaps/read")
    def read_gap_sheet(run_id: str, body: Sheet):
        """Show what a filled spreadsheet says. Saving it is a separate step."""
        existing(run_id)
        try:
            return gaps.read_csv(svc().store.questions(run_id), body.csv)
        except (ValueError, csv.Error) as err:
            raise HTTPException(400, str(err)) from err

    @app.get("/api/runs/{run_id}/corrections.csv")
    def corrections_sheet(run_id: str):
        existing(run_id)
        members = svc().correctable(run_id)
        if not members:
            raise HTTPException(409, "This run has no left-out members that a sheet can correct.")
        return csv_file(corrections.blank_sheet(members), f"ferry-corrections-{run_id}")

    @app.post("/api/runs/{run_id}/corrections/read")
    def read_corrections(run_id: str, body: Sheet):
        """Show what a filled sheet would correct. Starting the corrections run is a separate step."""
        existing(run_id)
        try:
            read = svc().read_corrections(run_id, body.csv)
        except (RunError, csv.Error) as err:
            raise HTTPException(400, str(err)) from err
        return {"members": read["members"], "answers": read["count"], "problems": read["problems"]}

    @app.post("/api/runs/{run_id}/corrections")
    def add_corrections(run_id: str, body: Sheet):
        existing(run_id)
        with creating:
            try:
                child, graph_input = svc().create_corrections(run_id, body.csv)
            except (RunError, csv.Error) as err:
                raise HTTPException(409, str(err)) from err
            return start(child, lambda: graph_input)

    @app.post("/api/runs/{run_id}/decision")
    def decision(run_id: str, body: Decision):
        existing(run_id)
        if body.action not in ("approve", "reject", "edit", "reanswer"):
            raise HTTPException(400, "Unknown choice.")
        return start(run_id, lambda: svc().answer_input(run_id, "approval", body.model_dump()))

    @app.post("/api/runs/{run_id}/resume")
    def resume(run_id: str, body: Confirm):
        existing(run_id)
        return start(run_id, lambda: svc().resume_input(run_id))

    @app.post("/api/runs/{run_id}/undo")
    def undo(run_id: str, body: Confirm):
        existing(run_id)
        if not body.confirm:
            raise HTTPException(400, "Confirm the undo first.")
        with lock:
            if run_id in busy:
                raise HTTPException(409, "Wait for the run to stop before undoing it.")
            try:
                return svc().undo(run_id)
            except RunError as err:
                raise HTTPException(409, str(err)) from err

    return app


def _seed_target(service: RunService):
    """Give the pretend new system a few members who signed up there already."""
    if service.target.members() or service.store.runs():
        return
    for folder in datasets().values():
        path = folder / "existing_target.json"
        if path.is_file():
            service.target.seed(json.loads(path.read_text(encoding="utf-8")))


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    if not datasets():
        from . import datagen
        for name in datagen.LAYOUTS:
            datagen.build(name)
    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
