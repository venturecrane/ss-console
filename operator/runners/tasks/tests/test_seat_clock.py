"""The seat clock the goldens run on reaches every place the Broker reads the time, wherever that code lives."""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from host_matrix_kit import CLOCK, freeze_broker_clock

NOW = datetime.fromtimestamp(CLOCK, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def test_every_time_stamp_the_broker_makes_is_the_seat_clocks(tmp_path: Path, monkeypatch: Any) -> None:
    """FALSIFIER: move a stamp to a module the clock does not reach and it reads today's date. The stamps are found by
    what is loaded, not by a list of packages, so the next move is caught too."""
    from bin.lib.golden_broker import build_broker

    broker = build_broker(tmp_path, tmp_path / "audit" / "audit.db", {})
    freeze_broker_clock(monkeypatch, SimpleNamespace(clock=lambda: CLOCK))

    stamps = {
        f"{module}.{name}": stamp()
        for module, mod in list(sys.modules.items())
        for name in ("iso_utc", "_iso_utc")
        if callable(stamp := getattr(mod, name, None))
    }
    assert len(stamps) > 10
    assert {where: at for where, at in stamps.items() if at != NOW} == {}

    broker.ledger.append({"action_type": "LLM_TURN_COMPLETED", "actor": "agent", "actor_role": "agent"})
    with sqlite3.connect(tmp_path / "audit" / "audit.db") as conn:
        assert [ts for (ts,) in conn.execute("SELECT ts FROM audit_log")] == [NOW]
