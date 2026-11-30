from __future__ import annotations

import json
import os
from dataclasses import dataclass

from dotenv import load_dotenv

from .context import GuestContext
from .policy import ROOT


@dataclass(frozen=True)
class Settings:
    model: str
    mcp_url: str
    guest: GuestContext


def logged_in_guest(guest_id: str) -> GuestContext:
    """Stand-in for the app's login: look the guest up in the guest directory.

    An unknown id still gets a context (room "?") so we can demo "booking not found".
    """
    guests = json.loads((ROOT / "data" / "guests.json").read_text())["guests"]
    for g in guests:
        if g["id"] == guest_id:
            return GuestContext(guest_id=g["id"], room=g["room"])
    return GuestContext(guest_id=guest_id, room="?")


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    return Settings(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        mcp_url=os.getenv("MCP_URL", "http://127.0.0.1:8765/mcp"),
        guest=logged_in_guest(os.getenv("GUEST_ID", "G101")),
    )


def build_app(settings: Settings, policy=None):
    """Real wiring: OpenAI model + tools from the MCP server."""
    from langchain_openai import ChatOpenAI

    from .orchestrator import build_orchestrator
    from .policy import load_policy

    policy = policy or load_policy()
    model = ChatOpenAI(model=settings.model, temperature=0)
    return build_orchestrator(policy, model, settings.mcp_url), policy
