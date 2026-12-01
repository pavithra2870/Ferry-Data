"""Call MCP tools through the official SDK client, and record each call in the trace."""
import asyncio
import logging

from mcp.client import Client
from mcp.server import MCPServer

from .tracing import Tracer

# Tool errors are returned to the caller and traced; the SDK's own log lines are noise here.
logging.getLogger("mcp").setLevel(logging.CRITICAL)


class ToolFailed(Exception):
    pass


def call(server: MCPServer, tool: str, arguments: dict, tracer: Tracer, summary=None) -> dict:
    """`summary` replaces bulky arguments or results in the trace."""
    async def run():
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)

    shown = summary if summary is not None else {k: v for k, v in arguments.items() if k != "approval_token"}
    with tracer.span("tool", f"{server.name}.{tool}", shown) as span:
        result = asyncio.run(run())
        if result.is_error:
            message = result.content[0].text.removeprefix(f"Error executing tool {tool}: ")
            raise ToolFailed(message)
        data = result.structured_content or {}
        span.output = _short(data)
    return data


def _short(data):
    if isinstance(data, dict):
        return {k: _short(v) for k, v in data.items()}
    if isinstance(data, list) and len(data) > 5:
        return [*map(_short, data[:5]), f"... {len(data) - 5} more"]
    if isinstance(data, list):
        return [_short(v) for v in data]
    return data
