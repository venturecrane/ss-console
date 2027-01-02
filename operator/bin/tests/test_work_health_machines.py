"""The one-machine rule in the hourly triage
(bin/lib/work_health_machines.py, work-health.py --machines, seat-readiness.py).

Each item has its falsifier beside it: the fixture where it went wrong (the
item appears) and the nearest one where it did not (it does not).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bin.lib import work_health_machines as mw

NOW = datetime(2026, 11, 16, 16, 30, tzinfo=timezone.utc)
SEAT = "example-office"


def _kinds(items) -> list[str]:
    return [i.kind for i in items]


def _machine(state: str, created: datetime) -> dict:
    return {"id": f"m{created.minute}", "state": state, "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ")}


def test_two_started_machines_are_an_item_after_the_grace() -> None:
    old = NOW - timedelta(days=3)
    assert mw.machine_items(SEAT, [_machine("started", old)], NOW) == []
    assert mw.machine_items(SEAT, [_machine("started", old), _machine("stopped", old)], NOW) == []
    (found,) = mw.machine_items(SEAT, [_machine("started", old), _machine("started", NOW - timedelta(hours=2))], NOW)
    assert found.kind == "machines" and found.what.startswith("2 machines are started")
    # A deploy replacing the machine: two for a moment is not an item.
    assert (
        mw.machine_items(SEAT, [_machine("started", old), _machine("started", NOW - timedelta(minutes=3))], NOW) == []
    )


def _cli():
    path = Path(__file__).resolve().parents[1] / "work-health.py"
    spec = importlib.util.spec_from_file_location("work_health_cli_machines", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["work_health_cli_machines"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_machine_check_runs_only_when_asked_and_an_unreadable_count_is_a_gap(monkeypatch) -> None:
    cli = _cli()
    calls: list[str] = []

    def unreadable(seat, repo):
        calls.append(seat)
        return None, "no fly CLI on this host"

    monkeypatch.setattr(cli.machines_wh, "read_machines", unreadable)
    items: list = []
    gaps: dict = {}
    cli._machine_check(SEAT, NOW, items, gaps)
    assert items == [] and gaps == {SEAT: ["machine count not checked: no fly CLI on this host."]}
    old = NOW - timedelta(days=1)
    monkeypatch.setattr(
        cli.machines_wh, "read_machines", lambda s, r: ([_machine("started", old), _machine("started", old)], "")
    )
    cli._machine_check(SEAT, NOW, items, gaps)
    assert _kinds(items) == ["machines"]
    assert "--machines" in cli._parser().format_help()


def test_seat_readiness_fails_on_two_started_machines(monkeypatch) -> None:
    path = Path(__file__).resolve().parents[1] / "seat-readiness.py"
    spec = importlib.util.spec_from_file_location("seat_readiness_machines", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["seat_readiness_machines"] = mod
    spec.loader.exec_module(mod)
    for states, status in (
        (["started"], mod.PASS),
        (["started", "started"], mod.FAIL),
        (["started", "stopped"], mod.PASS),
    ):
        listing = json.dumps([{"state": s} for s in states])
        monkeypatch.setattr(mod, "_run", lambda cmd, timeout=60, out=listing: (0, out))
        rep = mod.Report(SEAT)
        mod.check_machine(rep, "hermes-example-office", False)
        row = next(r for r in rep.rows if r.check == "one machine started")
        assert row.status == status, states
