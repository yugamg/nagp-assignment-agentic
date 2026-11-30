"""Business rules in the MCP server's store: the 'hard cases' that must never depend on the LLM."""

import json

from conftest import orders

ME = ("G101", "305")


def test_own_booking(store):
    r = store.get_booking(*ME)
    assert r["ok"] and r["booking"]["room"] == "305" and r["booking"]["status"] == "checked-in"


def test_other_room_is_refused(store):
    r = store.get_booking(*ME, requested_room="204")
    assert r == {**r, "ok": False, "error": "not_your_room"}
    assert "Lena" not in json.dumps(r)  # nothing about the other guest leaks


def test_booking_not_found(store):
    r = store.get_booking("G999", "?")
    assert r["error"] == "booking_not_found"


def test_room_header_must_match_guest(store):
    # right guest id, wrong room -> treated as not found, not as someone else's booking
    assert store.get_booking("G101", "204")["error"] == "booking_not_found"


def test_checkout_tomorrow_7am_is_scheduled(store):
    r = store.request_checkout(*ME, checkout_at="2026-12-01T07:00")
    assert r["ok"] and r["booking"]["scheduled_checkout"] == "2026-12-01T07:00"


def test_checkout_refusals(store):
    assert store.request_checkout("G103", "112", "2026-12-01T07:00")["error"] == "already_checked_out"
    assert store.request_checkout("G104", "210", "2026-12-04T07:00")["error"] == "not_checked_in"
    assert store.request_checkout(*ME, "2026-12-05T07:00")["error"] == "after_booking_end"
    assert store.request_checkout(*ME, "2026-12-01T15:00")["error"] == "outside_checkout_hours"
    assert store.request_checkout(*ME, "yesterday-ish")["error"] == "bad_time"


def test_check_in_rules(store):
    assert store.request_check_in(*ME)["error"] == "already_checked_in"
    assert store.request_check_in("G104", "210")["error"] == "too_early"  # arrives 3 Dec
    assert store.request_check_in("G105", "401")["ok"]  # arrives today


def test_kitchen_open_and_closed(store, monkeypatch):
    assert store.kitchen_status()["open"] is True  # 20:00 dinner
    monkeypatch.setenv("HOSTEL_NOW", "2026-11-30T16:00")
    s = store.kitchen_status()
    assert s["open"] is False and s["next_opening"]["meal"] == "dinner"


def test_menu_has_peanuts_and_an_out_of_stock_item(store):
    items = store.get_menu()["items"]
    assert any("peanuts" in i["allergens"] for i in items)
    assert any(i["stock"] == 0 and not i["in_stock"] for i in items)


def test_order_ok_decrements_stock(store):
    r = store.place_order(*ME, items=[{"item_id": "M01", "quantity": 1}, {"item_id": "M02", "quantity": 1}])
    assert r["ok"] and r["order"]["room"] == "305" and r["order"]["total"] == 270
    menu = {i["id"]: i for i in store.get_menu()["items"]}
    assert menu["M01"]["stock"] == 11


def test_order_refused_when_kitchen_closed(store, monkeypatch):
    monkeypatch.setenv("HOSTEL_NOW", "2026-11-30T16:00")
    r = store.place_order(*ME, items=[{"item_id": "M02", "quantity": 1}])
    assert r["error"] == "kitchen_closed" and "19:00" in r["message"]
    assert orders(store) == []


def test_order_refused_when_out_of_stock(store):
    r = store.place_order(*ME, items=[{"item_id": "M06", "quantity": 1}])
    assert r["error"] == "out_of_stock" and "Fruit Bowl" in r["message"]


def test_order_name_must_match_id(store):
    r = store.place_order(*ME, items=[{"item_id": "M04", "name": "Veg Sandwich"}])
    assert not r["ok"]


def test_breakfast_can_be_scheduled_for_tomorrow(store):
    r = store.place_order(*ME, items=[{"item_id": "M05"}], deliver_at="2026-12-01T06:30")
    assert r["ok"] and r["order"]["meal"] == "breakfast"
    assert store.place_order(*ME, items=[{"item_id": "M05"}], deliver_at="2026-12-01T05:00")["error"] == "kitchen_closed"


def test_checked_out_guest_cannot_order(store):
    assert store.place_order("G103", "112", items=[{"item_id": "M02"}])["error"] == "not_in_house"


def test_same_request_key_is_not_applied_twice(store):
    a = store.place_order(*ME, items=[{"item_id": "M02"}], request_key="place_order:call-1")
    b = store.place_order(*ME, items=[{"item_id": "M02"}], request_key="place_order:call-1")
    assert a["order"]["order_id"] == b["order"]["order_id"]
    assert len(orders(store)) == 1
