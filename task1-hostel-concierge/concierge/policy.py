"""Loads config/policy.json: tool allow-lists, which tools need approval, and call limits."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_POLICY = ROOT / "config" / "policy.json"

SPECIALISTS = ("booking", "kitchen")


@dataclass(frozen=True)
class AgentLimits:
    model_calls: int
    tool_calls: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Policy:
    allow_lists: dict[str, tuple[str, ...]]
    approval_required: frozenset[str]
    limits: dict[str, AgentLimits]

    def tools_for(self, specialist: str) -> tuple[str, ...]:
        if specialist not in self.allow_lists:
            raise KeyError(f"No allow-list for '{specialist}'")
        return self.allow_lists[specialist]

    def owner_of(self, tool_name: str) -> str | None:
        for specialist, names in self.allow_lists.items():
            if tool_name in names:
                return specialist
        return None


def load_policy(path: str | Path | None = None) -> Policy:
    path = Path(path or os.getenv("CONCIERGE_POLICY") or DEFAULT_POLICY)
    raw = json.loads(path.read_text())

    allow = {name: tuple(tools) for name, tools in raw["allow_lists"].items()}
    # A tool listed under two specialists would quietly break least-privilege.
    seen: dict[str, str] = {}
    for specialist, tools in allow.items():
        for tool in tools:
            if tool in seen:
                raise ValueError(f"Tool '{tool}' is allowed for both {seen[tool]} and {specialist}")
            seen[tool] = specialist

    approvals = frozenset(raw.get("approval_required", []))
    unknown = approvals - set(seen)
    if unknown:
        raise ValueError(f"approval_required lists unknown tools: {sorted(unknown)}")

    limits = {
        agent: AgentLimits(model_calls=int(cfg["model_calls"]), tool_calls=dict(cfg.get("tool_calls", {})))
        for agent, cfg in raw["limits"].items()
    }
    return Policy(allow_lists=allow, approval_required=approvals, limits=limits)
