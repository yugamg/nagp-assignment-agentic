"""Browser chat for the concierge, with approval buttons and a trace per turn.

    streamlit run streamlit_app.py

The MCP server must already be running (python -m mcp_server).
"""

from __future__ import annotations

import json

import streamlit as st

from clock import now
from concierge import trace
from concierge.config import build_app, load_settings, logged_in_guest
from concierge.mcp_tools import McpUnavailable
from concierge.policy import ROOT, load_policy
from concierge.session import ConciergeSession, Turn

st.set_page_config(page_title="Sunrise Hostel Concierge", page_icon=":sunrise:", layout="wide")

KIND_STYLE = {
    "guest": ("🧑", "Guest"), "model": ("🧠", "LLM"), "delegate": ("➡️", "Delegation"),
    "specialist_reply": ("⬅️", "Specialist reply"), "tool_call": ("🔧", "MCP call"),
    "tool_result": ("📦", "MCP result"), "blocked": ("⛔", "Blocked"), "approval": ("✋", "Approval"),
    "limit": ("🛑", "Limit"), "answer": ("💬", "Answer"),
}


@st.cache_resource(show_spinner="Connecting to the hostel MCP server...")
def get_app(model: str, mcp_url: str):
    settings = load_settings()
    return build_app(settings, load_policy())


def guest_directory() -> dict[str, str]:
    guests = json.loads((ROOT / "data" / "guests.json").read_text())["guests"]
    options = {g["id"]: f"{g['name']} - room {g['room']} ({g['status']})" for g in guests}
    options["G999"] = "Unknown guest (no booking)"
    return options


def render_trace(events: list[trace.Event]) -> None:
    for e in events:
        icon, label = KIND_STYLE.get(e.kind, ("•", e.kind))
        st.markdown(f"{icon} **{label}** · `{e.agent}` — {e.text}")
        if e.data:
            st.json(e.data, expanded=False)


def remember(turn: Turn) -> None:
    st.session_state.turns.append(turn)
    if turn.answer:
        st.session_state.messages.append({"role": "assistant", "content": turn.answer, "events": turn.events})
    elif turn.pending:
        st.session_state.messages.append({"role": "assistant", "content": None, "events": turn.events})


# ---------------- sidebar: "login" + info ----------------

settings = load_settings()
with st.sidebar:
    st.header("Sunrise Hostel")
    directory = guest_directory()
    ids = list(directory)
    default = ids.index(settings.guest.guest_id) if settings.guest.guest_id in ids else 0
    guest_id = st.selectbox("Logged in as (demo login)", ids, index=default, format_func=directory.get)
    guest = logged_in_guest(guest_id)
    st.caption(f"Context passed to every agent and tool: `guest_id={guest.guest_id}`, `room={guest.room}`")
    st.caption(f"Hostel clock: {now():%a %d %b %Y, %H:%M}")

    show_trace = st.toggle("Show trace", value=True)
    if st.button("New conversation", use_container_width=True):
        st.session_state.pop("session", None)

    with st.expander("Policy (config/policy.json)"):
        st.json(json.loads((ROOT / "config" / "policy.json").read_text()))

try:
    app, policy = get_app(settings.model, settings.mcp_url)
except McpUnavailable as exc:
    st.error(str(exc))
    st.stop()

session: ConciergeSession | None = st.session_state.get("session")
if session is None or session.guest != guest:
    st.session_state.session = session = ConciergeSession(app, guest, policy)
    st.session_state.messages = []
    st.session_state.turns = []

# ---------------- chat ----------------

st.title("🌅 Sunrise Hostel Concierge")
st.caption("Ask about your booking or the kitchen. Check-in, checkout and orders need your approval.")

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        if msg["content"]:
            st.markdown(msg["content"])
        elif msg["role"] == "assistant":
            st.markdown("_✋ This needs your approval before anything happens._")
        if show_trace and msg.get("events"):
            with st.expander("Trace", expanded=False):
                render_trace(msg["events"])

if session.pending:
    st.warning("The conversation is paused until you decide.", icon="✋")
    for p in session.pending:
        with st.container(border=True):
            st.caption(f"{p.specialist} wants to run `{p.tool}`")
            st.markdown(f"#### {p.summary}")
            with st.expander("Exact tool arguments"):
                st.json(p.args)
    c1, c2, _ = st.columns([1, 1, 2])
    for button, choice, label in ((c1, "approve", "✅ Approve"), (c2, "reject", "❌ Reject")):
        if button.button(label, type="primary" if choice == "approve" else "secondary", use_container_width=True):
            summaries = "; ".join(p.summary for p in session.pending)
            st.session_state.messages.append({"role": "user", "content": f"**{choice.title()}d:** {summaries}"})
            with st.spinner("Resuming the conversation..."):
                remember(session.decide({p.interrupt_id: choice for p in session.pending}))
            st.rerun()

prompt = st.chat_input("Type a message", disabled=bool(session.pending))
if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.spinner("Concierge is on it..."):
        remember(session.ask(prompt))
    st.rerun()
