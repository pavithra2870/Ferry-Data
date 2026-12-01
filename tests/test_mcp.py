import asyncio
import os
import sys

from mcp import StdioServerParameters
from mcp.client import Client

from ferry import datagen
from ferry.config import ROOT, SAMPLE_LIMIT
from ferry.mcp_servers import files, legacy_db, target, validator


def calls(server, *requests):
    async def run():
        async with Client(server) as client:
            tools = (await client.list_tools()).tools
            return tools, [await client.call_tool(name, args) for name, args in requests], client.protocol_version
    return asyncio.run(run())


def test_legacy_db_is_read_only_and_row_limited():
    db = datagen.DATA_DIR / "dev" / "legacy.db"
    before = db.read_bytes()
    tools, results, _ = calls(
        legacy_db.build(str(db)),
        ("list_tables", {}), ("describe_table", {"table": "members_old"}),
        ("sample_rows", {"table": "members_old", "limit": 9999}),
        ("profile_column", {"table": "members_old", "column": "dt_jn"}),
        ("sample_rows", {"table": "members_old; DROP TABLE members_old"}))
    assert {t.name for t in tools} == {"list_tables", "describe_table", "sample_rows", "profile_column"}
    assert all(t.input_schema and t.output_schema for t in tools)
    assert len(results[2].structured_content["rows"]) == SAMPLE_LIMIT
    assert results[3].structured_content["date_order"] == "dmy"
    assert results[4].is_error and "no table" in results[4].content[0].text
    assert db.read_bytes() == before


def test_files_stays_inside_its_folder():
    _, results, _ = calls(
        files.build(str(datagen.DATA_DIR / "dev")),
        ("list_files", {}), ("read_schema", {"file": "front_desk.csv"}),
        ("sample_rows", {"file": "../final/front_desk.csv"}), ("read_schema", {"file": "answers.json"}))
    assert [f["name"] for f in results[0].structured_content["files"]] == ["front_desk.csv"]
    assert "Full Name" in results[1].structured_content["columns"]
    assert results[2].is_error and results[3].is_error


def test_validator_and_target_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("FERRY_SECRET", "s")
    _, results, _ = calls(validator.build(), ("validate_batch", {"records": [{"phone": "1"}]}),
                          ("list_rules", {}))
    assert results[0].structured_content["failed"][0]["issues"]
    tools, results, _ = calls(
        target.build(str(tmp_path / "t.db")),
        ("get_schema", {}), ("commit_batch", {"run_id": "r", "batch_no": 1, "idempotency_key": "k",
                                              "approval_token": "x"}))
    assert {t.name for t in tools} == {"get_schema", "stage_batch", "commit_batch", "undo_run"}
    assert results[1].is_error and "not been staged" in results[1].content[0].text


def test_a_server_runs_over_stdio_with_the_current_spec():
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "ferry.mcp_servers.validator"], cwd=str(ROOT),
        env={**os.environ})
    tools, results, version = calls(params, ("list_rules", {}))
    assert not results[0].is_error and version == "2026-07-28"
