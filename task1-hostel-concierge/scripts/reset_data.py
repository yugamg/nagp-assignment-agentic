"""Reset the hostel's live state (data/state/) back to the seed files.

Dates in data/guests.json are written relative to its "as_of" day. By default the
reset shifts them so that as_of == today. That keeps the demo story intact on any
day: room 305 is mid-stay and checks out tomorrow, room 210 hasn't arrived, etc.

    python scripts/reset_data.py            # shift dates to today
    python scripts/reset_data.py --as-is    # keep the dates exactly as in the seed
"""

import argparse
import json
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clock import now  # noqa: E402

DATA = ROOT / "data"
STATE = DATA / "state"


def reset(shift_to_today: bool = True, state_dir: Path = STATE) -> int:
    if state_dir.exists():
        shutil.rmtree(state_dir)
    state_dir.mkdir(parents=True)
    for name in ("menu.json", "kitchen_hours.json"):
        shutil.copy(DATA / name, state_dir / name)

    guests = json.loads((DATA / "guests.json").read_text())
    days = (now().date() - date.fromisoformat(guests["as_of"])).days if shift_to_today else 0
    for g in guests["guests"]:
        for key in ("check_in", "check_out"):
            g[key] = (date.fromisoformat(g[key]) + timedelta(days=days)).isoformat()
    guests["as_of"] = (date.fromisoformat(guests["as_of"]) + timedelta(days=days)).isoformat()
    (state_dir / "guests.json").write_text(json.dumps(guests, indent=2))
    (state_dir / "orders.json").write_text(json.dumps({"orders": [], "processed": {}}, indent=2))
    return days


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--as-is", action="store_true", help="don't shift booking dates")
    args = parser.parse_args()
    shifted = reset(shift_to_today=not args.as_is)
    print(f"State reset in {STATE} (booking dates shifted by {shifted} day(s)).")
