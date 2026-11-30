"""Least privilege: each specialist gets only its own tools, and this is checked in code."""

import json

import pytest
from langchain_core.tools import StructuredTool

from concierge.mcp_tools import load_hostel_tools, select_tools
from concierge.policy import DEFAULT_POLICY, load_policy
from concierge.specialists import build_specialist
from conftest import FakeModel

BOOKING_TOOLS = {"get_my_booking", "request_check_in", "request_checkout"}
KITCHEN_TOOLS = {"get_kitchen_status", "get_menu", "place_order"}


def fake_tool(name):
    return StructuredTool.from_function(lambda: "x", name=name, description=name)


ALL = [fake_tool(n) for n in sorted(BOOKING_TOOLS | KITCHEN_TOOLS)]


def test_select_gives_each_specialist_only_its_tools(policy):
    assert {t.name for t in select_tools(ALL, "kitchen", policy)} == KITCHEN_TOOLS
    assert {t.name for t in select_tools(ALL, "booking", policy)} == BOOKING_TOOLS


def test_kitchen_specialist_cannot_get_a_booking_tool(policy):
    with pytest.raises(PermissionError, match="request_checkout"):
        build_specialist("kitchen", FakeModel({}), [fake_tool("get_menu"), fake_tool("request_checkout")], policy)


def test_booking_specialist_cannot_get_a_kitchen_tool(policy):
    with pytest.raises(PermissionError, match="place_order"):
        build_specialist("booking", FakeModel({}), [fake_tool("get_my_booking"), fake_tool("place_order")], policy)


def test_policy_rejects_a_tool_shared_by_both(tmp_path):
    raw = json.loads(DEFAULT_POLICY.read_text())
    raw["allow_lists"]["kitchen"].append("get_my_booking")
    bad = tmp_path / "policy.json"
    bad.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="both"):
        load_policy(bad)


def test_real_mcp_tool_list_is_split_cleanly(mcp_url, policy):
    tools = load_hostel_tools(mcp_url)
    assert {t.name for t in tools} == BOOKING_TOOLS | KITCHEN_TOOLS
    assert {t.name for t in select_tools(tools, "kitchen", policy)} == KITCHEN_TOOLS
    assert {t.name for t in select_tools(tools, "booking", policy)} == BOOKING_TOOLS
