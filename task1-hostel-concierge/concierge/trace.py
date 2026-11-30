"""A small per-turn trace so you can see who did what.

Events are appended from the orchestrator, the specialist wrappers and the MCP
interceptor. A ContextVar holds the current list; LangGraph copies the context
into its worker threads, and since they all share the same list object, events
from nested agents land in the same place.
"""

from __future__ import annotations

import json
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from datetime import datetime


@dataclass
class Event:
    kind: str  # guest | model | delegate | specialist_reply | tool_call | tool_result | blocked | approval | limit | answer
    agent: str
    text: str
    data: dict = field(default_factory=dict)
    at: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))


_current: ContextVar[list[Event] | None] = ContextVar("concierge_trace", default=None)
_resuming: ContextVar[bool] = ContextVar("concierge_resuming", default=False)


def start(resuming: bool = False) -> list[Event]:
    """Begin a fresh event list for one turn. `resuming` = this turn continues after an approval."""
    events: list[Event] = []
    _current.set(events)
    _resuming.set(resuming)
    return events


def resuming() -> bool:
    return _resuming.get()


def add(kind: str, agent: str, text: str, **data) -> None:
    events = _current.get()
    if events is not None:
        events.append(Event(kind, agent, text, data))


ICONS = {
    "guest": "GUEST", "model": "llm", "delegate": "-->", "specialist_reply": "<--",
    "tool_call": "mcp>", "tool_result": "mcp<", "blocked": "BLOCK", "approval": "APPROVAL",
    "limit": "LIMIT", "answer": "ANSWER",
}


def to_text(events: list[Event]) -> str:
    lines = []
    for e in events:
        line = f"[{e.at}] {ICONS.get(e.kind, e.kind):>8}  {e.agent:<12} {e.text}"
        if e.data:
            line += "\n" + " " * 33 + json.dumps(e.data, ensure_ascii=False)[:600]
        lines.append(line)
    return "\n".join(lines)


def to_dicts(events: list[Event]) -> list[dict]:
    return [asdict(e) for e in events]
