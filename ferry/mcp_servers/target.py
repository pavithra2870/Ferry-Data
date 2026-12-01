"""MCP server for the new system. commit_batch and undo_run need an approval token.

    FERRY_TARGET_DB=var/target.db python -m ferry.mcp_servers.target
"""
import os

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

from ..schema import FIELDS, TargetField
from ..target import DuplicateBatch, TargetError, TargetStore

DUPLICATE = "DUPLICATE_BATCH: "


class Schema(BaseModel):
    entity: str
    fields: list[TargetField]


class Staged(BaseModel):
    batch_no: int
    rows: int
    idempotency_key: str


class Committed(BaseModel):
    batch_no: int
    inserted: int
    updated: int
    unchanged: int


class Undone(BaseModel):
    removed: int
    restored: int


def build(db_path: str) -> MCPServer:
    server = MCPServer("target")
    store = TargetStore(db_path)

    @server.tool()
    def get_schema() -> Schema:
        """The fields of the member record in the new system."""
        return Schema(entity="member", fields=FIELDS)

    @server.tool()
    def stage_batch(run_id: str, batch_no: int, plan_hash: str, records: list[dict[str, str]]) -> Staged:
        """Hold a batch in the staging area. Writes no members."""
        try:
            key = store.stage_batch(run_id, batch_no, plan_hash, records)
        except TargetError as err:
            raise ToolError(str(err)) from err
        return Staged(batch_no=batch_no, rows=len(records), idempotency_key=key)

    @server.tool()
    def commit_batch(run_id: str, batch_no: int, idempotency_key: str, approval_token: str) -> Committed:
        """Write a staged batch. Needs approval. A batch that was already written is refused."""
        try:
            counts = store.commit_batch(run_id, batch_no, idempotency_key, approval_token)
        except DuplicateBatch as err:
            raise ToolError(DUPLICATE + str(err)) from err
        except TargetError as err:
            raise ToolError(str(err)) from err
        return Committed(batch_no=batch_no, **counts)

    @server.tool()
    def undo_run(run_id: str, approval_token: str) -> Undone:
        """Reverse everything a run wrote. Needs approval."""
        try:
            return Undone(**store.undo_run(run_id, approval_token))
        except TargetError as err:
            raise ToolError(str(err)) from err

    return server


if __name__ == "__main__":
    build(os.environ["FERRY_TARGET_DB"]).run()
