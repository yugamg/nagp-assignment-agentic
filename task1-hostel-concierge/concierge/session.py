"""One guest chat session on top of the orchestrator graph.

The important bit is approvals. When a specialist hits an approval-gated tool,
HumanInTheLoopMiddleware raises an interrupt. It bubbles up through the
specialist-as-tool call and pauses the orchestrator graph (state is in its
checkpointer). While something is pending, `ask()` refuses new messages; the
only way forward is `decide()`, which resumes the same thread.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from langgraph.types import Command

from . import trace
from .context import GuestContext
from .policy import Policy


@dataclass
class PendingApproval:
    interrupt_id: str
    specialist: str
    tool: str
    args: dict
    summary: str


@dataclass
class Turn:
    answer: str | None
    pending: list[PendingApproval] = field(default_factory=list)
    events: list[trace.Event] = field(default_factory=list)


class ConciergeSession:
    def __init__(self, app, guest: GuestContext, policy: Policy, thread_id: str | None = None) -> None:
        self.app = app
        self.guest = guest
        self.policy = policy
        self.thread_id = thread_id or f"{guest.guest_id}-{uuid.uuid4().hex[:8]}"
        self.pending: list[PendingApproval] = []

    @property
    def _config(self) -> dict:
        return {"configurable": {"thread_id": self.thread_id}}

    def ask(self, text: str) -> Turn:
        events = trace.start()
        if self.pending:
            msg = "Please approve or reject the pending action first."
            trace.add("approval", "app", msg)
            return Turn(answer=None, pending=self.pending, events=events)
        trace.add("guest", "guest", text)
        result = self.app.invoke({"messages": [{"role": "user", "content": text}]},
                                 self._config, context=self.guest)
        return self._finish(result, events)

    def decide(self, decisions: dict[str, str], note: str = "") -> Turn:
        """decisions maps interrupt_id -> "approve" | "reject"."""
        events = trace.start(resuming=True)
        if not self.pending:
            return Turn(answer="There is nothing waiting for approval.", events=events)
        resume = {}
        for p in self.pending:
            choice = decisions.get(p.interrupt_id, "reject")  # anything unanswered counts as a no
            trace.add("approval", "guest", f"{choice.upper()}: {p.summary}")
            decision = {"type": "approve"} if choice == "approve" else {
                "type": "reject", "message": note or "The guest rejected this action. Do not retry."}
            resume[p.interrupt_id] = {"decisions": [decision]}
        self.pending = []
        result = self.app.invoke(Command(resume=resume), self._config, context=self.guest)
        return self._finish(result, events)

    def history(self) -> list:
        state = self.app.get_state(self._config)
        return state.values.get("messages", []) if state else []

    def _finish(self, result: dict, events: list[trace.Event]) -> Turn:
        interrupts = result.get("__interrupt__") or []
        if interrupts:
            self.pending = [self._to_pending(i) for i in interrupts]
            for p in self.pending:
                trace.add("approval", p.specialist, f"PAUSED, waiting for guest: {p.summary}", args=p.args)
            return Turn(answer=None, pending=self.pending, events=events)

        answer = result["messages"][-1].content
        answer = answer if isinstance(answer, str) else str(answer)
        trace.add("answer", "orchestrator", answer)
        return Turn(answer=answer, events=events)

    def _to_pending(self, interrupt) -> PendingApproval:
        request = interrupt.value["action_requests"][0]
        owner = self.policy.owner_of(request["name"]) or "unknown"
        return PendingApproval(
            interrupt_id=interrupt.id,
            specialist=f"{owner}-agent",
            tool=request["name"],
            args=request["args"],
            summary=request.get("description", request["name"]).replace("Needs your approval\n\n", ""),
        )
