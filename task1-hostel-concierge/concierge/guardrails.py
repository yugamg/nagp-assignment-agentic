"""Middleware that enforces the policy in code: call limits and human approval.

LangChain ships ModelCallLimitMiddleware / ToolCallLimitMiddleware; we only
subclass them so the stop message is something a guest can read
("Model call limits exceeded: run limit (5/5)" is not), and so the trace shows it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from langchain.agents.middleware import (
    AgentMiddleware,
    HumanInTheLoopMiddleware,
    ModelCallLimitMiddleware,
    ToolCallLimitMiddleware,
)
from langchain.agents.middleware.types import hook_config
from langchain_core.messages import AIMessage

from . import trace
from .policy import AgentLimits, Policy

LIMIT_PREFIX = "[limit reached]"


class ModelCallCap(ModelCallLimitMiddleware):
    def __init__(self, agent: str, run_limit: int) -> None:
        super().__init__(run_limit=run_limit, exit_behavior="end")
        self.agent = agent

    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime) -> dict[str, Any] | None:
        update = super().before_model(state, runtime)
        if update and update.get("jump_to") == "end":
            msg = (f"{LIMIT_PREFIX} The {self.agent} stopped: it used all {self.run_limit} "
                   "model calls allowed for one request.")
            trace.add("limit", self.agent, msg)
            update["messages"] = [AIMessage(content=msg)]
        else:
            trace.add("model", self.agent, f"model call {state.get('run_model_call_count', 0) + 1}/{self.run_limit}")
        return update


class ToolCallCap(ToolCallLimitMiddleware):
    def __init__(self, agent: str, tool_name: str, run_limit: int) -> None:
        super().__init__(tool_name=tool_name, run_limit=run_limit, exit_behavior="end")
        self.agent = agent

    @hook_config(can_jump_to=["end"])
    def after_model(self, state, runtime) -> dict[str, Any] | None:
        update = super().after_model(state, runtime)
        if update and update.get("jump_to") == "end":
            msg = (f"{LIMIT_PREFIX} The {self.agent} stopped: it tried to run '{self.tool_name}' "
                   f"more than {self.run_limit} time(s) in one request.")
            trace.add("limit", self.agent, msg)
            # keep the error ToolMessages, swap the last AIMessage for a readable one
            update["messages"] = [*update["messages"][:-1], AIMessage(content=msg)]
        return update


class TraceAnswers(AgentMiddleware):
    """Logs the specialist's own tool calls as the model asked for them (before approval)."""

    def __init__(self, agent: str) -> None:
        super().__init__()
        self.agent = agent

    @property
    def name(self) -> str:
        return f"TraceAnswers[{self.agent}]"

    def after_model(self, state, runtime) -> dict[str, Any] | None:
        last = state["messages"][-1]
        for call in getattr(last, "tool_calls", None) or []:
            trace.add("model", self.agent, f"wants to call {call['name']}", args=call["args"])
        return None


def limit_middleware(agent: str, limits: AgentLimits) -> list[AgentMiddleware]:
    mws: list[AgentMiddleware] = [ModelCallCap(agent, limits.model_calls)]
    mws += [ToolCallCap(agent, tool, n) for tool, n in limits.tool_calls.items()]
    return mws


def _nice_time(value: str | None) -> str:
    try:
        return datetime.fromisoformat(str(value).replace(" ", "T")).strftime("%a %d %b, %H:%M")
    except ValueError:
        return str(value)  # show it raw; the server will reject a bad time anyway


def _describe(tool_call, state, runtime) -> str:
    """Text shown on the approval card. Built from the real args, not from the model's prose."""
    name, args = tool_call["name"], tool_call["args"]
    room = runtime.context.room
    if name == "place_order":
        lines = ", ".join(f"{i.get('quantity', 1)} x {i.get('name') or i.get('item_id')}" for i in args.get("items", []))
        when = _nice_time(args.get("deliver_at")) if args.get("deliver_at") else "now"
        return f"Place a kitchen order to room {room}: {lines} (deliver: {when})"
    if name == "request_checkout":
        return f"Check out of room {room} at {_nice_time(args.get('checkout_at'))}"
    if name == "request_check_in":
        return f"Check in to room {room}"
    return f"Run {name} with {args}"


def approval_middleware(policy: Policy, tool_names: list[str]) -> HumanInTheLoopMiddleware | None:
    """Pause before any tool the policy marks as needing approval. Guest can approve or reject."""
    gated = [t for t in tool_names if t in policy.approval_required]
    if not gated:
        return None
    return HumanInTheLoopMiddleware(
        interrupt_on={t: {"allowed_decisions": ["approve", "reject"], "description": _describe} for t in gated},
        description_prefix="Needs your approval",
    )
