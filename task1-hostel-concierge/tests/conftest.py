"""Shared fixtures. No OpenAI key needed: a scripted fake model drives the agents,
and a real MCP server runs in a background thread on a free port with its own data copy."""

from __future__ import annotations

import json
import shutil
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from langchain_core.messages import AIMessage, ToolMessage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from concierge.context import GuestContext  # noqa: E402
from concierge.policy import load_policy  # noqa: E402
from mcp_server.server import create_server  # noqa: E402
from mcp_server.store import HostelStore  # noqa: E402

FROZEN_NOW = "2026-11-30T20:00"  # dinner time, kitchen open


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    monkeypatch.setenv("HOSTEL_NOW", FROZEN_NOW)


@pytest.fixture
def store(tmp_path) -> HostelStore:
    data = tmp_path / "data"
    data.mkdir()
    for name in ("guests.json", "menu.json", "kitchen_hours.json"):
        shutil.copy(ROOT / "data" / name, data / name)
    return HostelStore(data_dir=data)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def mcp_url(store):
    port = _free_port()
    app = create_server(store, port=port).streamable_http_app()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def policy():
    return load_policy()


@pytest.fixture
def guest() -> GuestContext:
    return GuestContext(guest_id="G101", room="305")


def orders(store: HostelStore) -> list[dict]:
    return json.loads((store.state_dir / "orders.json").read_text())["orders"]


class FakeModel:
    """Stands in for every agent. It knows which agent it is from the tools bound to it,
    and follows a tiny script per agent: a list of tool calls to make, one per model call,
    then a final text answer that echoes the last tool result."""

    def __init__(self, scripts: dict[str, list[dict]], names=(), log=None) -> None:
        self.scripts = scripts
        self.names = frozenset(names)
        self.log = log if log is not None else []

    def bind_tools(self, tools, **kwargs):
        names = {getattr(t, "name", None) or t["function"]["name"] for t in tools}
        self.log.append(("bind", frozenset(names)))
        return FakeModel(self.scripts, names, self.log)

    @property
    def role(self) -> str:
        if "ask_kitchen_specialist" in self.names:
            return "orchestrator"
        if "place_order" in self.names:
            return "kitchen"
        return "booking"

    def invoke(self, messages, *args, **kwargs):
        script = self.scripts.get(self.role, [])
        # how many tool calls has this agent already made in this run?
        made = sum(1 for m in messages if isinstance(m, AIMessage) and m.tool_calls)
        if made < len(script) or script and script[-1].get("loop"):
            step = script[min(made, len(script) - 1)]
            call = {"name": step["name"], "args": step.get("args", {}), "id": f"{self.role}-{made}", "type": "tool_call"}
            return AIMessage(content="", tool_calls=[call])
        last = messages[-1]
        body = last.content if isinstance(last, ToolMessage) else "ok"
        return AIMessage(content=f"[{self.role}] {body}")
