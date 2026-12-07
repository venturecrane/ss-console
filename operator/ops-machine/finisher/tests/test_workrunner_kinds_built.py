"""A drafting class switched on for the work runner in workspaces.json has a kind in the pack to run it.

Switching on a class the pack cannot do would hold every request of it; this fails before that merges.
"""

from __future__ import annotations

import json
from pathlib import Path

from workrunner_adapters.seat_job import unbuilt

WORKSPACES = Path(__file__).resolve().parents[2] / "workspaces.json"


def test_every_switched_on_work_runner_kind_is_built() -> None:
    spaces = json.loads(WORKSPACES.read_text(encoding="utf-8"))["workspaces"]
    enabled = [k for ws in spaces.values() for k in ((ws.get("workrunner") or {}).get("enabled_kinds") or [])]
    assert unbuilt(enabled) == []
    assert unbuilt(["letter", "revise_letter"]) == ["letter", "revise_letter"]  # the check can fail
