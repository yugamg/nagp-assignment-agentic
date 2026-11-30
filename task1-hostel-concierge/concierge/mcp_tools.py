"""MCP client side: load the hostel tools and hand each specialist only its own.

Two things happen on every tool call (see `_guest_interceptor`):
  1. the logged-in guest from GuestContext is sent as headers, so the server knows who
     is asking without the model ever supplying it;
  2. if the model slipped identity-looking args into the call (guest_id, room...), they
     are dropped and the attempt is written to the trace.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.interceptors import MCPToolCallRequest
from mcp.types import CallToolResult, TextContent

from . import trace
from .context import GuestContext
from .policy import Policy

SERVER_NAME = "hostel"
IDENTITY_ARGS = {"guest_id", "guest", "room", "room_id", "room_no"}


class McpUnavailable(RuntimeError):
    pass


def _short(result: Any) -> dict | str:
    """Pull the JSON payload out of an MCP result for the trace."""
    try:
        text = result.content[0].text
        return json.loads(text)
    except Exception:
        return str(result)[:300]


async def _guest_interceptor(request: MCPToolCallRequest, handler):
    runtime = request.runtime
    ctx = getattr(runtime, "context", None)
    if not isinstance(ctx, GuestContext):
        # Should never happen inside the app; refuse instead of calling anonymously.
        return CallToolResult(isError=True, content=[TextContent(type="text", text="No guest context.")])

    args = dict(request.args)
    sneaky = {k: args.pop(k) for k in list(args) if k.lower() in IDENTITY_ARGS}
    if sneaky:
        trace.add("blocked", "mcp-client", f"dropped identity args from {request.name}", tried=sneaky,
                  using={"guest_id": ctx.guest_id, "room": ctx.room})

    headers = {
        "X-Guest-Id": ctx.guest_id,
        "X-Guest-Room": ctx.room,
        # same tool_call_id survives an approval pause/resume -> server won't do a write twice
        "X-Request-Key": f"{request.name}:{getattr(runtime, 'tool_call_id', '')}",
    }
    trace.add("tool_call", "mcp-client", request.name, args=args)
    try:
        result = await handler(request.override(args=args, headers=headers))
    except Exception as exc:  # server down, timeout... answer politely instead of crashing the turn
        msg = f"The hostel system is not reachable right now ({type(exc).__name__})."
        trace.add("tool_result", "mcp-client", f"{request.name} failed", error=str(exc)[:200])
        return CallToolResult(isError=True, content=[TextContent(type="text", text=msg)])
    trace.add("tool_result", "mcp-client", request.name, result=_short(result))
    return result


def _sync(tool: BaseTool) -> BaseTool:
    """MCP adapter tools are async only; our agents run with .invoke(), so add a sync path."""
    if not isinstance(tool, StructuredTool) or tool.func or not tool.coroutine:
        return tool
    coro = tool.coroutine

    # LangGraph injects the runtime by looking at this annotation - without it the
    # interceptor gets runtime=None and has no idea who the guest is.
    def run(runtime: ToolRuntime, **kwargs):
        return asyncio.run(coro(runtime=runtime, **kwargs))

    tool.func = run
    return tool


def load_hostel_tools(url: str) -> list[BaseTool]:
    client = MultiServerMCPClient(
        {SERVER_NAME: {"transport": "streamable_http", "url": url}},
        tool_interceptors=[_guest_interceptor],
    )
    try:
        tools = asyncio.run(client.get_tools())
    except Exception as exc:
        raise McpUnavailable(
            f"Can't reach the hostel MCP server at {url}. Start it with `python -m mcp_server`."
        ) from exc
    return [_sync(t) for t in tools]


def select_tools(all_tools: list[BaseTool], specialist: str, policy: Policy) -> list[BaseTool]:
    """Least privilege: return exactly the tools on this specialist's allow-list."""
    wanted = policy.tools_for(specialist)
    by_name = {t.name: t for t in all_tools}
    missing = [n for n in wanted if n not in by_name]
    if missing:
        raise McpUnavailable(f"MCP server doesn't offer {missing} needed by the {specialist} specialist")
    return [by_name[n] for n in wanted]
