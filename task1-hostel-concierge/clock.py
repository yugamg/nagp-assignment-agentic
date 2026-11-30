"""Single place that decides what "now" is.

Set HOSTEL_NOW=2026-12-01T08:15 in .env to freeze the clock. Handy for demos
(e.g. showing the kitchen closed at 16:00) and for making traces repeatable.
Both the MCP server and the agents read it, so they always agree on the time.
"""

import os
from datetime import datetime


def now() -> datetime:
    fixed = os.getenv("HOSTEL_NOW", "").strip()
    if fixed:
        return datetime.fromisoformat(fixed)
    return datetime.now().replace(second=0, microsecond=0)
