"""MCP server for validation. No side effects.

    python -m ferry.mcp_servers.validator
"""
from mcp.server import MCPServer
from pydantic import BaseModel

from ..validation import RULES, Issue, validate_record


class RowIssues(BaseModel):
    index: int
    issues: list[Issue]


class BatchReport(BaseModel):
    checked: int
    failed: list[RowIssues]


class Rule(BaseModel):
    code: str
    kind: str
    description: str


class Rules(BaseModel):
    rules: list[Rule]


def build() -> MCPServer:
    server = MCPServer("validator")

    @server.tool()
    def validate_batch(records: list[dict[str, str]], approved: list[list[str]] | None = None) -> BatchReport:
        """Check records against the new system's rules. Values are never changed.

        `approved` lists, per record, the exceptions a person approved for it.
        """
        approved = approved or []
        failed = [RowIssues(index=i, issues=issues) for i, record in enumerate(records)
                  if (issues := validate_record(record, approved=approved[i] if i < len(approved) else ()))]
        return BatchReport(checked=len(records), failed=failed)

    @server.tool()
    def list_rules() -> Rules:
        """The rules validate_batch applies."""
        return Rules(rules=[Rule(**r) for r in RULES])

    return server


if __name__ == "__main__":
    build().run()
