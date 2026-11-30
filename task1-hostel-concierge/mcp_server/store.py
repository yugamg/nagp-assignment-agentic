"""Hostel data + business rules. No LLM stuff in here.

Seed data lives in data/*.json and is never modified. On first use it is copied
to data/state/, and every write goes there, so `python scripts/reset_data.py`
gets you back to a clean demo.

Every public method returns a plain dict. Business refusals (kitchen closed,
out of stock, wrong booking status...) come back as {"ok": False, ...} with a
message that can be shown to a guest, instead of raising. That way an agent can
never crash on a normal "no".
"""

from __future__ import annotations

import json
import shutil
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable

from clock import now as default_clock

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
SEED_FILES = ("guests.json", "menu.json", "kitchen_hours.json")

MAX_QTY_PER_ITEM = 5
CHECKOUT_WINDOW = (time(6, 0), time(11, 0))  # front desk handles checkouts in this window


def refuse(code: str, message: str) -> dict:
    return {"ok": False, "error": code, "message": message}


def _hhmm(value: str) -> time:
    return datetime.strptime(value, "%H:%M").time()


def _pretty(d: date | datetime) -> str:
    if isinstance(d, datetime):
        return d.strftime("%a %d %b, %H:%M")
    return d.strftime("%a %d %b %Y")


class HostelStore:
    def __init__(
        self,
        data_dir: Path = DATA_DIR,
        state_dir: Path | None = None,
        clock: Callable[[], datetime] = default_clock,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.state_dir = Path(state_dir) if state_dir else self.data_dir / "state"
        self.clock = clock
        self._lock = threading.Lock()
        self._ensure_state()

    # ---------- file handling ----------

    def _ensure_state(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        for name in SEED_FILES:
            target = self.state_dir / name
            if not target.exists():
                shutil.copy(self.data_dir / name, target)
        orders = self.state_dir / "orders.json"
        if not orders.exists():
            orders.write_text(json.dumps({"orders": [], "processed": {}}, indent=2))

    def _read(self, name: str) -> dict:
        return json.loads((self.state_dir / name).read_text())

    def _write(self, name: str, payload: dict) -> None:
        (self.state_dir / name).write_text(json.dumps(payload, indent=2))

    # ---------- identity ----------

    def _find_guest(self, guests: list[dict], guest_id: str, room: str) -> dict | None:
        """The guest comes from the app's context (headers), never from the model."""
        for guest in guests:
            if guest["id"] == guest_id and guest["room"] == room:
                return guest
        return None

    def _not_found(self) -> dict:
        return refuse(
            "booking_not_found",
            "I couldn't find a booking linked to your account. Please check with the front desk.",
        )

    # ---------- booking ----------

    def get_booking(self, guest_id: str, room: str, requested_room: str | None = None) -> dict:
        if requested_room and requested_room.strip() != room:
            return refuse(
                "not_your_room",
                f"For privacy I can only share the booking for your own room ({room}). "
                f"Room {requested_room.strip()} belongs to another guest.",
            )
        guest = self._find_guest(self._read("guests.json")["guests"], guest_id, room)
        if guest is None:
            return self._not_found()
        booking = {k: guest[k] for k in ("name", "room", "check_in", "check_out", "status")}
        # saves the model doing date maths (it gets "tomorrow" wrong surprisingly often)
        today = self.clock().date()
        booking["today"] = today.isoformat()
        booking["days_until_checkout"] = (date.fromisoformat(guest["check_out"]) - today).days
        if guest.get("scheduled_checkout"):
            booking["scheduled_checkout"] = guest["scheduled_checkout"]
        return {"ok": True, "booking": booking}

    def request_check_in(self, guest_id: str, room: str, request_key: str | None = None) -> dict:
        with self._lock:
            if (done := self._already_processed(request_key)) is not None:
                return done
            data = self._read("guests.json")
            guest = self._find_guest(data["guests"], guest_id, room)
            if guest is None:
                return self._not_found()

            today = self.clock().date()
            check_in = date.fromisoformat(guest["check_in"])
            check_out = date.fromisoformat(guest["check_out"])
            if guest["status"] == "checked-in":
                return refuse("already_checked_in", f"You are already checked in to room {room}.")
            if guest["status"] == "checked-out":
                return refuse("already_checked_out", "This booking is already checked out.")
            if today < check_in:
                return refuse(
                    "too_early",
                    f"Your booking starts on {_pretty(check_in)}, so check-in isn't possible yet.",
                )
            if today > check_out:
                return refuse("booking_ended", "This booking's dates have already passed.")

            guest["status"] = "checked-in"
            self._write("guests.json", data)
            result = {
                "ok": True,
                "message": f"Checked in to room {room}. Enjoy your stay!",
                "booking": {"room": room, "status": "checked-in", "check_out": guest["check_out"]},
            }
            self._remember(request_key, result)
            return result

    def request_checkout(
        self, guest_id: str, room: str, checkout_at: str, request_key: str | None = None
    ) -> dict:
        try:
            when = datetime.fromisoformat(checkout_at.strip().replace(" ", "T"))
        except ValueError:
            return refuse("bad_time", f"I couldn't understand the checkout time '{checkout_at}'.")

        with self._lock:
            if (done := self._already_processed(request_key)) is not None:
                return done
            data = self._read("guests.json")
            guest = self._find_guest(data["guests"], guest_id, room)
            if guest is None:
                return self._not_found()

            current = self.clock()
            booked_out = date.fromisoformat(guest["check_out"])
            if guest["status"] == "checked-out":
                return refuse("already_checked_out", "You have already checked out of this booking.")
            if guest["status"] == "booked":
                return refuse(
                    "not_checked_in",
                    "You haven't checked in yet, so there is nothing to check out of.",
                )
            if when < current - timedelta(minutes=5):
                return refuse("time_in_past", f"{_pretty(when)} is already in the past.")
            if when.date() > booked_out:
                return refuse(
                    "after_booking_end",
                    f"Your booking ends on {_pretty(booked_out)}; checkout can't be later than that. "
                    "Extending a stay needs the front desk.",
                )
            start, end = CHECKOUT_WINDOW
            if not (start <= when.time() <= end):
                return refuse(
                    "outside_checkout_hours",
                    f"Checkouts are handled between {start:%H:%M} and {end:%H:%M}.",
                )

            if when <= current:
                guest["status"] = "checked-out"
                guest.pop("scheduled_checkout", None)
                message = f"You are checked out of room {room}. Safe travels!"
            else:
                guest["scheduled_checkout"] = when.isoformat(timespec="minutes")
                message = f"Checkout for room {room} is scheduled for {_pretty(when)}."
            self._write("guests.json", data)
            result = {
                "ok": True,
                "message": message,
                "booking": {"room": room, "status": guest["status"],
                            "scheduled_checkout": guest.get("scheduled_checkout")},
            }
            self._remember(request_key, result)
            return result

    # ---------- kitchen ----------

    def _meal_at(self, moment: datetime) -> dict | None:
        for meal in self._read("kitchen_hours.json")["meals"]:
            if _hhmm(meal["opens"]) <= moment.time() < _hhmm(meal["closes"]):
                return meal
        return None

    def _next_opening(self, moment: datetime) -> dict:
        meals = self._read("kitchen_hours.json")["meals"]
        for meal in meals:
            if moment.time() < _hhmm(meal["opens"]):
                return {"meal": meal["meal"], "opens": meal["opens"], "day": "today"}
        return {"meal": meals[0]["meal"], "opens": meals[0]["opens"], "day": "tomorrow"}

    def kitchen_status(self, at: str | None = None) -> dict:
        moment = self.clock()
        if at:
            try:
                moment = datetime.fromisoformat(at.strip().replace(" ", "T"))
            except ValueError:
                return refuse("bad_time", f"I couldn't understand the time '{at}'.")
        meal = self._meal_at(moment)
        status = {
            "ok": True,
            "checked_at": moment.isoformat(timespec="minutes"),
            "open": meal is not None,
            "hours": self._read("kitchen_hours.json")["meals"],
        }
        if meal:
            status["serving"] = meal["meal"]
            status["closes_at"] = meal["closes"]
        else:
            status["next_opening"] = self._next_opening(moment)
        return status

    def get_menu(self) -> dict:
        menu = self._read("menu.json")
        items = [{**item, "in_stock": item["stock"] > 0} for item in menu["items"]]
        return {"ok": True, "currency": menu["currency"], "items": items}

    def place_order(
        self,
        guest_id: str,
        room: str,
        items: list[dict],
        deliver_at: str | None = None,
        request_key: str | None = None,
    ) -> dict:
        if not items:
            return refuse("empty_order", "The order has no items.")

        with self._lock:
            if (done := self._already_processed(request_key)) is not None:
                return done
            guest = self._find_guest(self._read("guests.json")["guests"], guest_id, room)
            if guest is None:
                return self._not_found()
            if guest["status"] != "checked-in":
                return refuse(
                    "not_in_house",
                    "Room orders are only for guests who are currently checked in.",
                )

            current = self.clock()
            when = current
            if deliver_at:
                try:
                    when = datetime.fromisoformat(deliver_at.strip().replace(" ", "T"))
                except ValueError:
                    return refuse("bad_time", f"I couldn't understand the delivery time '{deliver_at}'.")
                if when < current - timedelta(minutes=5) or when > current + timedelta(hours=24):
                    return refuse("bad_time", "Orders can be placed for now or up to 24 hours ahead.")

            meal = self._meal_at(when)
            if meal is None:
                nxt = self._next_opening(when)
                label = "now" if when == current else f"at {_pretty(when)}"
                return refuse(
                    "kitchen_closed",
                    f"The kitchen is closed {label}. It next opens for {nxt['meal']} "
                    f"at {nxt['opens']} ({nxt['day']}).",
                )

            menu = self._read("menu.json")
            by_id = {item["id"]: item for item in menu["items"]}
            lines, problems = [], []
            for entry in items:
                item = by_id.get(str(entry.get("item_id", "")).upper())
                qty = int(entry.get("quantity", 1))
                named = str(entry.get("name") or "").strip().lower()
                if item is None:
                    problems.append(f"'{entry.get('item_id')}' is not on the menu")
                elif named and named != item["name"].lower():
                    # the guest approved what they saw by name, so the id has to match it
                    problems.append(f"item {item['id']} is {item['name']}, not '{entry.get('name')}'")
                elif qty < 1 or qty > MAX_QTY_PER_ITEM:
                    problems.append(f"quantity for {item['name']} must be 1-{MAX_QTY_PER_ITEM}")
                elif item["stock"] == 0:
                    problems.append(f"{item['name']} is out of stock")
                elif item["stock"] < qty:
                    problems.append(f"only {item['stock']} x {item['name']} left")
                else:
                    lines.append((item, qty))
            if problems:
                code = "out_of_stock" if any("stock" in p or "left" in p for p in problems) else "invalid_items"
                return refuse(code, "Can't place this order: " + "; ".join(problems) + ".")

            for item, qty in lines:
                item["stock"] -= qty
            self._write("menu.json", menu)

            book = self._read("orders.json")
            order_id = f"ORD-{1001 + len(book['orders'])}"
            order = {
                "order_id": order_id,
                "guest_id": guest_id,
                "room": room,
                "meal": meal["meal"],
                "deliver_at": when.isoformat(timespec="minutes"),
                "items": [{"item_id": i["id"], "name": i["name"], "quantity": q,
                           "price": i["price"], "allergens": i["allergens"]} for i, q in lines],
                "total": sum(i["price"] * q for i, q in lines),
                "currency": menu["currency"],
                "status": "placed",
                "placed_at": current.isoformat(timespec="minutes"),
            }
            book["orders"].append(order)
            if request_key:
                book["processed"][request_key] = {"ok": True, "order": order}
            self._write("orders.json", book)
            return {"ok": True, "message": f"Order {order_id} placed for room {room}.", "order": order}

    # ---------- idempotency ----------
    # The client sends a key per tool call. If an approval resume ever replays a
    # write, we hand back the first result instead of doing it twice.

    def _already_processed(self, key: str | None) -> dict | None:
        if not key:
            return None
        return self._read("orders.json")["processed"].get(key)

    def _remember(self, key: str | None, result: dict) -> None:
        if not key:
            return
        book = self._read("orders.json")
        book["processed"][key] = result
        self._write("orders.json", book)
