"""The orchestrator: the only agent the guest talks to and the only one with memory.

It has no business tools. Its two tools *are* the specialists (see `specialist_as_tool`).
This is where delegation happens.
"""

from __future__ import annotations

from langchain.agents import create_agent
from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, tool
from langgraph.checkpoint.memory import InMemorySaver

from . import trace
from .context import GuestContext, facts_prompt
from .guardrails import TraceAnswers, limit_middleware
from .mcp_tools import load_hostel_tools, select_tools
from .policy import Policy
from .specialists import build_specialist

ORCHESTRATOR_PROMPT = """You are the concierge of Sunrise Hostel, chatting with a guest who is already
logged in to the hostel app. You help only with two things:
- their booking (room, dates, status, check-in, checkout) -> ask_booking_specialist
- the kitchen (opening hours, menu, stock, food orders to their room) -> ask_kitchen_specialist

Rules:
- You have no hostel data yourself. Delegate by actually calling the specialist tool - never write
  "I'll ask the specialist" or describe a delegation in text. Never answer booking or kitchen
  facts from memory or guesswork. If the guest's request itself touches both areas (e.g. checkout timing
  and food), call both specialists and merge their answers into one reply. Otherwise call only
  the one that's needed: the app already gives every specialist the guest's identity and room,
  so a food order "to my room" needs only the kitchen specialist - don't call the booking
  specialist for it, and don't add booking details the guest didn't ask for.
- Specialists can't see this chat. Write each delegation as a complete, standalone instruction:
  include every detail the guest gave (items, quantities, times like "tomorrow 7 am") and
  anything from earlier turns it depends on. Call the guest "the signed-in guest"; don't add
  names, ids or room numbers of your own.
- Questions about another room's booking: pass that exact request to the booking specialist (it
  is checked in code) - don't decide it yourself. Orders "to room X" where X is not the guest's
  room: the kitchen only delivers to the guest's own room, so tell the guest that instead of
  ordering. Never tell the guest something went to a room other than their own.
- Requests vs. plans: "Check me out tomorrow at 7 am", "check me in", "order X" are requests -
  delegate them as actions (the specialist proposes it and the app asks the guest to approve).
  "I check out at 7 am tomorrow, can I get breakfast?" only *mentions* a plan - ask the booking
  specialist to confirm it fits the booking, without performing a checkout.
- Only ask the guest yourself when something basic is missing: nothing said about what to order,
  can't tell if they mean check-in or checkout, or no time for a checkout. If the guest names
  any item, even loosely ("a coffee", "something to eat with eggs"), delegate straight away -
  the kitchen matches it to its menu and will say if it can't. Same for opening hours. Use the conversation so far for follow-ups
  like "and the menu?".
- Never say something happened (order placed, checked out) unless a specialist confirmed it. If
  the guest rejected an action, or a specialist refused, say so plainly.
- If a specialist reply starts with "[limit reached]", tell the guest the request was stopped by a
  safety limit and suggest asking again more simply. Don't retry it.
- Anything unrelated to the booking or the kitchen (weather, taxis, general chat): politely say
  you can only help with their booking and the kitchen.
- Be warm and brief. The guest doesn't know about specialists or tools - never mention them."""


def specialist_as_tool(agent, name: str, label: str, description: str) -> BaseTool:
    """Wrap a specialist agent so the orchestrator calls it like any other tool."""

    @tool(name, description=description)
    def delegate(instruction: str, runtime: ToolRuntime[GuestContext]) -> str:
        # The specialist only gets the instruction + the trusted guest context. No chat history.
        # After an approval LangGraph re-enters this function and the specialist resumes
        # from its checkpoint (earlier tool calls are not repeated).
        note = " (resumed after approval)" if trace.resuming() else ""
        trace.add("delegate", "orchestrator", f"-> {label}{note}: {instruction}", tool_call_id=runtime.tool_call_id)
        result = agent.invoke({"messages": [{"role": "user", "content": instruction}]}, context=runtime.context)
        reply = result["messages"][-1].content
        reply = reply if isinstance(reply, str) else str(reply)
        trace.add("specialist_reply", label, reply)
        return reply

    return delegate


def build_orchestrator(policy: Policy, model, mcp_url: str | None = None, *, tools: list[BaseTool] | None = None,
                       checkpointer=None):
    """Wire everything up. `tools` can be injected (tests); otherwise they're loaded from MCP."""
    all_tools = tools if tools is not None else load_hostel_tools(mcp_url)

    booking = build_specialist("booking", model, select_tools(all_tools, "booking", policy), policy)
    kitchen = build_specialist("kitchen", model, select_tools(all_tools, "kitchen", policy), policy)

    delegates = [
        specialist_as_tool(
            booking, "ask_booking_specialist", "booking-agent",
            "Booking specialist: the signed-in guest's room, check-in/checkout dates and status; "
            "check-in and checkout requests. Not needed for food orders (the kitchen already knows "
            "the room). Give a complete, standalone instruction.",
        ),
        specialist_as_tool(
            kitchen, "ask_kitchen_specialist", "kitchen-agent",
            "Kitchen specialist: opening hours, whether the kitchen is open, menu, stock, allergens, "
            "and food orders to the guest's room. Give a complete, standalone instruction.",
        ),
    ]
    middleware = [
        facts_prompt(ORCHESTRATOR_PROMPT),
        *limit_middleware("orchestrator", policy.limits["orchestrator"]),
        TraceAnswers("orchestrator"),
    ]
    return create_agent(
        model=model,
        tools=delegates,
        system_prompt=ORCHESTRATOR_PROMPT,
        middleware=middleware,
        context_schema=GuestContext,
        checkpointer=checkpointer or InMemorySaver(),  # short-term memory lives here only
        name="orchestrator",
    )
