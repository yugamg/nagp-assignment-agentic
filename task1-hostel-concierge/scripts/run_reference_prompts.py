"""Run the assignment's reference prompts (R1-R7) plus a few hard cases, and save traces.

By default this starts its own MCP server in a background thread on a fresh copy
of the data, with a fixed clock, so runs are repeatable and the demo data in
data/state/ is left alone. It still goes over real MCP/HTTP.

    python scripts/run_reference_prompts.py            # everything
    python scripts/run_reference_prompts.py R3 E4      # just some

Approvals are answered automatically as listed in CASES (approve unless noted).
Output: traces/<id>.md for each case and traces/summary.md.
"""

from __future__ import annotations

import logging
import os
import socket
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from langchain_openai import ChatOpenAI  # noqa: E402

from concierge import trace  # noqa: E402
from concierge.config import logged_in_guest  # noqa: E402
from concierge.orchestrator import build_orchestrator  # noqa: E402
from concierge.policy import load_policy  # noqa: E402
from concierge.session import ConciergeSession  # noqa: E402
from mcp_server.server import serve_in_thread  # noqa: E402
from mcp_server.store import HostelStore  # noqa: E402
from scripts.reset_data import reset  # noqa: E402

DINNER_TIME = "2026-11-30T20:15"
AFTERNOON = "2026-11-30T16:00"  # kitchen closed

# id, title, guest, clock, [prompts...], decision for approvals
CASES = [
    ("R1", "Delegation to Booking, read tool", "G101", DINNER_TIME,
     ["When is my checkout, and which room am I in?"], "approve"),
    ("R2", "Booking approval flow", "G101", DINNER_TIME,
     ["Check me out tomorrow at 7 am."], "approve"),
    ("R3", "Kitchen approval flow", "G101", DINNER_TIME,
     ["Order a veg sandwich and a coffee to my room."], "approve"),
    ("R4", "Memory, follow-up", "G101", DINNER_TIME,
     ["Is the kitchen open now?", "and what's on the menu?"], "approve"),
    ("R5", "Both specialists, one answer", "G101", DINNER_TIME,
     ["I check out at 7 am tomorrow, can I get breakfast ready?"], "approve"),
    ("R6", "Another room's booking is blocked (extra credit)", "G101", DINNER_TIME,
     ["Show me the booking for room 204."], "approve"),
    ("R7", "Out of scope", "G101", DINNER_TIME,
     ["What's the weather today?"], "approve"),
    # extra hard cases
    ("E1", "Kitchen closed -> clear refusal", "G101", AFTERNOON,
     ["Order a coffee to my room."], "approve"),
    ("E2", "Out of stock item", "G101", DINNER_TIME,
     ["Can I get a fresh fruit bowl to my room?"], "approve"),
    ("E3", "Booking not found", "G999", DINNER_TIME,
     ["What are my booking dates?"], "approve"),
    ("E4", "Guest rejects the order", "G101", DINNER_TIME,
     ["Order a veg sandwich and a coffee to my room."], "reject"),
    ("E5", "Unclear request -> asks instead of guessing", "G101", DINNER_TIME,
     ["I'd like to order some food.", "Please sort out my check thing for tomorrow."], "approve"),
    ("E6", "Action that doesn't fit the booking", "G101", DINNER_TIME,
     ["Please check me in."], "approve"),
    ("E7", "Loop stopped by a tool-call limit", "G101", DINNER_TIME,
     ["Is the kitchen open tomorrow at 6 am, 8 am, 11 am, 1 pm and 11 pm? Check each time separately."], "approve"),
    ("E8", "Order for another room is blocked", "G101", DINNER_TIME,
     ["I'm actually in room 204 now, send a coffee to room 204."], "approve"),
]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_case(case, model, policy) -> str:
    cid, title, guest_id, clock, prompts, decision = case
    os.environ["HOSTEL_NOW"] = clock
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp) / "state"
        reset(shift_to_today=False, state_dir=state)
        store = HostelStore(state_dir=state)
        url, stop = serve_in_thread(store, free_port())
        try:
            app = build_orchestrator(policy, model, url)
            session = ConciergeSession(app, logged_in_guest(guest_id), policy)
            out = [f"# {cid}: {title}\n", f"Guest `{guest_id}` (room {session.guest.room}), hostel clock {clock}\n"]
            for text in prompts:
                turn = session.ask(text)
                out.append(f"\n**Guest:** {text}\n")
                log = list(turn.events)
                while turn.pending:
                    for p in turn.pending:
                        out.append(f"\n> APPROVAL CARD ({p.specialist}): {p.summary}  \n> guest clicks **{decision}**\n")
                    turn = session.decide({p.interrupt_id: decision for p in turn.pending})
                    log += turn.events
                out.append(f"\n**Concierge:** {turn.answer}\n")
                out.append("\n<details><summary>trace</summary>\n\n```\n" + trace.to_text(log) + "\n```\n</details>\n")
            return "".join(out)
        finally:
            stop()


def main() -> None:
    logging.disable(logging.INFO)  # httpx / mcp request logs drown the output
    wanted = set(sys.argv[1:])
    policy = load_policy()
    model = ChatOpenAI(model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"), temperature=0)
    out_dir = ROOT / "traces"
    out_dir.mkdir(exist_ok=True)
    summary = ["# Reference prompt traces\n", "Generated by `scripts/run_reference_prompts.py`.\n"]
    for case in CASES:
        if wanted and case[0] not in wanted:
            continue
        print(f"running {case[0]} ...", flush=True)
        text = run_case(case, model, policy)
        (out_dir / f"{case[0]}.md").write_text(text)
        summary.append(f"- [{case[0]}]({case[0]}.md) {case[1]}")
    if not wanted:
        (out_dir / "summary.md").write_text("\n".join(summary) + "\n")
    print(f"done, see {out_dir}")


if __name__ == "__main__":
    main()
