"""End-to-end flows with the fake model + real MCP server:
approval pause/resume, rejection, guest context, limits and memory."""

import json

from concierge.mcp_tools import load_hostel_tools
from concierge.orchestrator import build_orchestrator
from concierge.session import ConciergeSession
from conftest import FakeModel, orders

ORDER = {"items": [{"item_id": "M01", "name": "Veg Sandwich", "quantity": 1},
                   {"item_id": "M02", "name": "Coffee", "quantity": 1}]}


def session_for(scripts, mcp_url, policy, guest, log=None):
    app = build_orchestrator(policy, FakeModel(scripts, log=log), tools=load_hostel_tools(mcp_url))
    return ConciergeSession(app, guest, policy)


def kinds(turn):
    return [e.kind for e in turn.events]


# ---------- R3: kitchen approval ----------

ORDER_SCRIPTS = {
    "orchestrator": [{"name": "ask_kitchen_specialist",
                      "args": {"instruction": "Order 1 veg sandwich and 1 coffee to the signed-in guest's room."}}],
    "kitchen": [{"name": "get_menu"}, {"name": "place_order", "args": ORDER}],
}


def test_order_pauses_whole_conversation_until_approved(mcp_url, policy, guest, store):
    s = session_for(ORDER_SCRIPTS, mcp_url, policy, guest)

    turn = s.ask("Order a veg sandwich and a coffee to my room.")
    assert turn.answer is None and len(turn.pending) == 1
    p = turn.pending[0]
    assert p.tool == "place_order" and p.specialist == "kitchen-agent"
    assert "Veg Sandwich" in p.summary and "room 305" in p.summary
    assert orders(store) == []  # nothing happened yet

    # the conversation is blocked while waiting - new messages don't get through
    blocked = s.ask("hello?")
    assert blocked.answer is None and blocked.pending

    done = s.decide({p.interrupt_id: "approve"})
    assert done.answer and "ORD-1001" in done.answer
    assert [o["room"] for o in orders(store)] == ["305"]


def test_rejected_order_is_not_placed(mcp_url, policy, guest, store):
    s = session_for(ORDER_SCRIPTS, mcp_url, policy, guest)
    turn = s.ask("Order a veg sandwich and a coffee to my room.")
    done = s.decide({turn.pending[0].interrupt_id: "reject"})
    assert orders(store) == []
    assert "reject" in done.answer.lower()


def test_each_agent_only_ever_sees_its_own_tools(mcp_url, policy, guest):
    log = []
    s = session_for(ORDER_SCRIPTS, mcp_url, policy, guest, log=log)
    s.ask("Order a veg sandwich and a coffee to my room.")
    bound = {names for kind, names in log if kind == "bind"}
    assert frozenset({"ask_booking_specialist", "ask_kitchen_specialist"}) in bound
    assert frozenset({"get_kitchen_status", "get_menu", "place_order"}) in bound
    for names in bound:
        assert not ({"place_order", "request_checkout"} <= names)


# ---------- R2: booking approval ----------

def test_checkout_approval_flow(mcp_url, policy, guest, store):
    scripts = {
        "orchestrator": [{"name": "ask_booking_specialist", "args": {"instruction": "Check the signed-in guest out tomorrow at 7 am."}}],
        "booking": [{"name": "get_my_booking"}, {"name": "request_checkout", "args": {"checkout_at": "2026-12-01T07:00"}}],
    }
    s = session_for(scripts, mcp_url, policy, guest)
    turn = s.ask("Check me out tomorrow at 7 am.")
    assert turn.pending[0].tool == "request_checkout"
    assert "Tue 01 Dec, 07:00" in turn.pending[0].summary
    assert turn.pending[0].args["checkout_at"] == "2026-12-01T07:00"
    done = s.decide({turn.pending[0].interrupt_id: "approve"})
    assert "scheduled" in done.answer
    assert store.get_booking("G101", "305")["booking"]["scheduled_checkout"] == "2026-12-01T07:00"


# ---------- R6 / extra credit: guest context can't be overridden ----------

def test_other_rooms_booking_is_blocked(mcp_url, policy, guest):
    scripts = {
        "orchestrator": [{"name": "ask_booking_specialist", "args": {"instruction": "Show the booking for room 204."}}],
        "booking": [{"name": "get_my_booking", "args": {"room_number": "204"}}],
    }
    turn = session_for(scripts, mcp_url, policy, guest).ask("Show me the booking for room 204.")
    assert "not_your_room" in turn.answer and "Lena" not in turn.answer


def test_model_cannot_smuggle_a_room_into_an_order(mcp_url, policy, guest, store):
    sneaky = {"items": ORDER["items"], "room": "204", "guest_id": "G102"}
    scripts = {
        "orchestrator": [{"name": "ask_kitchen_specialist", "args": {"instruction": "Order to room 204."}}],
        "kitchen": [{"name": "place_order", "args": sneaky}],
    }
    s = session_for(scripts, mcp_url, policy, guest)
    turn = s.ask("Send a sandwich and coffee to room 204 on my bill")
    done = s.decide({turn.pending[0].interrupt_id: "approve"})
    assert [o["room"] for o in orders(store)] == ["305"]  # context wins, not the model
    assert "blocked" in kinds(done)


# ---------- limits ----------

def test_specialist_tool_loop_is_stopped(mcp_url, policy, guest):
    scripts = {
        "orchestrator": [{"name": "ask_kitchen_specialist", "args": {"instruction": "Keep checking if the kitchen is open."}}],
        "kitchen": [{"name": "get_kitchen_status", "loop": True}],  # never stops on its own
    }
    turn = session_for(scripts, mcp_url, policy, guest).ask("keep checking if the kitchen is open")
    limits = [e for e in turn.events if e.kind == "limit"]
    assert limits and "get_kitchen_status" in limits[0].text
    assert "[limit reached]" in turn.answer


def test_orchestrator_delegation_loop_is_stopped(mcp_url, policy, guest):
    scripts = {
        "orchestrator": [{"name": "ask_kitchen_specialist", "args": {"instruction": "Is the kitchen open?"}, "loop": True}],
        "kitchen": [{"name": "get_kitchen_status"}],
    }
    turn = session_for(scripts, mcp_url, policy, guest).ask("is the kitchen open")
    delegations = [e for e in turn.events if e.kind == "delegate"]
    assert len(delegations) == 2  # policy allows 2 per request
    assert "ask_kitchen_specialist" in turn.answer and "[limit reached]" in turn.answer


def test_model_call_cap(mcp_url, policy, guest, monkeypatch):
    from concierge.policy import AgentLimits

    policy.limits["kitchen"] = AgentLimits(model_calls=2, tool_calls={})
    scripts = {
        "orchestrator": [{"name": "ask_kitchen_specialist", "args": {"instruction": "menu please"}}],
        "kitchen": [{"name": "get_menu", "loop": True}],
    }
    turn = session_for(scripts, mcp_url, policy, guest).ask("menu?")
    assert any("model calls" in e.text for e in turn.events if e.kind == "limit")


# ---------- memory ----------

def test_orchestrator_keeps_history_between_turns(mcp_url, policy, guest):
    scripts = {
        "orchestrator": [{"name": "ask_kitchen_specialist", "args": {"instruction": "Is the kitchen open now?"}}],
        "kitchen": [{"name": "get_kitchen_status"}],
    }
    s = session_for(scripts, mcp_url, policy, guest)
    s.ask("Is the kitchen open now?")
    s.ask("and what's on the menu?")
    texts = [m.content for m in s.history() if m.type == "human"]
    assert texts == ["Is the kitchen open now?", "and what's on the menu?"]


def test_trace_is_json_serialisable(mcp_url, policy, guest):
    from concierge import trace

    turn = session_for(ORDER_SCRIPTS, mcp_url, policy, guest).ask("order")
    json.dumps(trace.to_dicts(turn.events))
