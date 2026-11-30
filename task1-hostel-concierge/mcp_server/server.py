"""Sunrise Hostel MCP server: booking + kitchen tools over streamable HTTP.

Who the guest is never comes from tool arguments. The concierge app puts the
logged-in guest in two headers (X-Guest-Id, X-Guest-Room) on every call, and the
tools read them from the request. None of the tools has a guest_id parameter,
so the model has no way to pass one.
"""

from __future__ import annotations

import os

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from .store import HostelStore, refuse

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)


class OrderLine(BaseModel):
    item_id: str = Field(description="Menu item id from get_menu, e.g. M01")
    name: str = Field(default="", description="Item name exactly as on the menu (shown to the guest when approving)")
    quantity: int = Field(default=1, ge=1, le=5)


def _headers(ctx: Context) -> dict[str, str]:
    request = ctx.request_context.request
    return {k.lower(): v for k, v in request.headers.items()} if request is not None else {}


def _guest(ctx: Context) -> tuple[str, str] | None:
    h = _headers(ctx)
    guest_id, room = h.get("x-guest-id", "").strip(), h.get("x-guest-room", "").strip()
    return (guest_id, room) if guest_id and room else None


def _request_key(ctx: Context) -> str | None:
    return _headers(ctx).get("x-request-key") or None


NO_GUEST = refuse("no_guest_context", "No signed-in guest on this request.")


def create_server(store: HostelStore | None = None, host: str = "127.0.0.1", port: int = 8765) -> FastMCP:
    store = store or HostelStore()
    mcp = FastMCP("sunrise-hostel", host=host, port=port, stateless_http=True, json_response=True)

    # ---- booking tools ----

    @mcp.tool(annotations=READ)
    def get_my_booking(ctx: Context, room_number: str | None = None) -> dict:
        """Show the signed-in guest's booking: room, check-in date, checkout date and status.
        Leave room_number empty. If the guest asks about another room, pass that number and the
        server will refuse it; guests may only see their own booking."""
        if (who := _guest(ctx)) is None:
            return NO_GUEST
        return store.get_booking(*who, requested_room=room_number)

    @mcp.tool(annotations=WRITE)
    def request_check_in(ctx: Context) -> dict:
        """Check the signed-in guest in to their booked room. Needs guest approval before it runs.
        Refused if already checked in/out or before the booking start date."""
        if (who := _guest(ctx)) is None:
            return NO_GUEST
        return store.request_check_in(*who, request_key=_request_key(ctx))

    @mcp.tool(annotations=WRITE)
    def request_checkout(
        ctx: Context,
        checkout_at: str = Field(description="Exact local date and time, format YYYY-MM-DDTHH:MM"),
    ) -> dict:
        """Check the signed-in guest out, now or at a scheduled time. Needs guest approval before it
        runs. Refused if the guest is not checked in, the time is past, after the booking end date,
        or outside checkout hours (06:00-11:00)."""
        if (who := _guest(ctx)) is None:
            return NO_GUEST
        return store.request_checkout(*who, checkout_at=checkout_at, request_key=_request_key(ctx))

    # ---- kitchen tools ----

    @mcp.tool(annotations=READ)
    def get_kitchen_status(at: str | None = None) -> dict:
        """Is the kitchen open right now (or at a given time, YYYY-MM-DDTHH:MM)? Returns the meal
        being served, closing time, or when it next opens, plus the full meal hours."""
        return store.kitchen_status(at)

    @mcp.tool(annotations=READ)
    def get_menu() -> dict:
        """The kitchen menu: item ids, names, prices, allergens and current stock."""
        return store.get_menu()

    @mcp.tool(annotations=WRITE)
    def place_order(
        ctx: Context,
        items: list[OrderLine],
        deliver_at: str | None = Field(
            default=None,
            description="Leave empty for now. Or a local time within 24h, YYYY-MM-DDTHH:MM",
        ),
    ) -> dict:
        """Place a food order delivered to the signed-in guest's own room. Needs guest approval
        before it runs. Refused if the kitchen is closed at that time or an item is out of stock."""
        if (who := _guest(ctx)) is None:
            return NO_GUEST
        lines = [line.model_dump() for line in items]
        return store.place_order(*who, items=lines, deliver_at=deliver_at, request_key=_request_key(ctx))

    return mcp


def serve_in_thread(store: HostelStore, port: int):
    """Run the server in a daemon thread (tests and the trace script). Returns (url, stop)."""
    import threading
    import time

    import uvicorn

    app = create_server(store, port=port).streamable_http_app()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)

    def stop() -> None:
        server.should_exit = True
        thread.join(timeout=5)

    return f"http://127.0.0.1:{port}/mcp", stop


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    port = int(os.getenv("MCP_PORT", "8765"))
    server = create_server(port=port)
    print(f"Sunrise Hostel MCP server on http://127.0.0.1:{port}/mcp")
    server.run(transport="streamable-http")
