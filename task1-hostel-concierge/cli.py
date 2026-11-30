"""Terminal chat with the Sunrise Hostel concierge.

    python cli.py              # as the guest in .env (default G101, room 305)
    python cli.py --guest G999 # someone with no booking
    python cli.py --trace      # print the trace after every turn

Commands: /trace (toggle trace), /new (fresh conversation), /quit
"""

from __future__ import annotations

import argparse

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

from concierge import trace
from concierge.config import build_app, load_settings, logged_in_guest
from concierge.mcp_tools import McpUnavailable
from concierge.session import ConciergeSession, Turn

console = Console()


def show(turn: Turn, session: ConciergeSession, with_trace: bool) -> None:
    if with_trace:
        console.print(Panel(trace.to_text(turn.events), title="trace", border_style="dim"))
    if turn.answer:
        console.print(f"[bold green]Concierge:[/] {turn.answer}\n")
    if turn.pending:
        decisions = {}
        for p in turn.pending:
            console.print(Panel(
                f"{p.summary}\n\n[dim]{p.specialist} -> {p.tool}({p.args})[/]",
                title="Approval needed", border_style="yellow",
            ))
            choice = Prompt.ask("Approve this?", choices=["approve", "reject"], default="reject")
            decisions[p.interrupt_id] = choice
        show(session.decide(decisions), session, with_trace)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--guest", help="guest id to log in as (default: GUEST_ID from .env)")
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()

    settings = load_settings()
    guest = logged_in_guest(args.guest) if args.guest else settings.guest
    try:
        app, policy = build_app(settings)
    except McpUnavailable as exc:
        console.print(f"[red]{exc}[/]")
        return

    session = ConciergeSession(app, guest, policy)
    with_trace = args.trace
    console.print(Panel(
        f"Logged in as guest {guest.guest_id}, room {guest.room}.\n"
        "Ask about your booking or the kitchen. /trace /new /quit",
        title="Sunrise Hostel concierge", border_style="cyan",
    ))
    while True:
        try:
            text = Prompt.ask("[bold cyan]You[/]").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text == "/quit":
            break
        if text == "/trace":
            with_trace = not with_trace
            console.print(f"trace {'on' if with_trace else 'off'}")
            continue
        if text == "/new":
            session = ConciergeSession(app, guest, policy)
            console.print("Started a new conversation.")
            continue
        with console.status("thinking..."):
            turn = session.ask(text)
        show(turn, session, with_trace)


if __name__ == "__main__":
    main()
