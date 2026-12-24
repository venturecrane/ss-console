"""Whether this seat could take its mail through the control now: every gate read, and one invented email taken on a
copy of the record that is thrown away. It asks no model, and changes nothing on the seat but one line: the commit at
which the firm's workspace says it is ready itself (``commit``, sent by control/ready.py once every gate there is
open). It is kept beside the switch, whose ``on`` is refused until it names the seat's own release
(``runners/jobs/jobs/lane_proof_cli.py``).

``not_ready`` names what stands in the way. What it cannot see from here is in no list: whether Graph and the practice
system answer as they should shows in the shadow records.
"""

from __future__ import annotations

import json
import re
import sqlite3
import tempfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from control import live
from control.coordinator import attach, schema
from control.coordinator.coordinator import PROTOCOL, Coordinator
from control.live import switch
from control.live.seat import ReadsNothing, Seat, SystemClock, open_seat
from control.live.switch import WORKSPACE_READY
from control.ports import Message, PortFailed, Ports, PracticeSystem

RELEASE = Path("/app/OVERLAY_REF")
#: A loop that has not looked for this long is not running.
TICKED_S = 300.0
_COMMIT = re.compile(r"[0-9a-f]{40}")
#: The authored limits on how much of a kind of work a firm may ask for in a cycle: the control applies none, so a seat
#: that any of them would stop is not ready.
ALLOWANCE = "_allowance_per_"


def _allowances(at: Any) -> list[str]:
    if isinstance(at, dict):
        here = [k for k, v in at.items() if ALLOWANCE in str(k) and v is not None]
        return here + [k for v in at.values() for k in _allowances(v)]
    return [k for v in at for k in _allowances(v)] if isinstance(at, list) else []


def _lifted() -> bool:
    """Whether the seat's authored limits go on past an allowance, which then stops nothing on the older path either."""
    live.join_broker()
    from shared.logic_in_code import live_path
    from workspace_broker import job_measures

    return job_measures.lifted(live_path())


def _customer() -> dict[str, Any]:
    from shared.customer_config import CustomerConfig
    from shared.logic_in_code import live_path

    return CustomerConfig.from_volume(live_path()).raw


def by_graph(customer: dict[str, Any]) -> bool:
    """Whether a seat reads its mail by the one path the control stands on (``shared/msgraph_poller.py``)."""
    email = (customer.get("connectors") or {}).get("Email") or {}
    return email.get("enabled") is True and email.get("adapter") == "msgraph"


class _Silent:
    """A mailbox and a practice system that answer nothing."""

    def __getattr__(self, _name: str) -> Any:
        def silent(*_a: Any, **_k: Any) -> Any:
            raise PortFailed("not_asked")

        return silent


def dry_listing(seat: Seat) -> bool:
    """One invented email from the first person on the roster, listed as shadow on a copy."""
    people = [p for p in (*seat.reading.firm.roster, *seat.reading.firm.admins)]
    sender = next((f"probe{p}" if p.startswith("@") else p for p in people), "")
    with tempfile.TemporaryDirectory(prefix="control-ready-") as made:
        copy = Path(made) / "requests.db"
        if seat.store.is_file():
            source, to = schema.connect_read_only(seat.store), sqlite3.connect(copy)
            try:
                source.backup(to)
            finally:
                source.close()
                to.close()
        silent: Any = _Silent()
        email = Message(
            message_id="ready-probe",
            internet_message_id="<ready-probe@invalid>",
            conversation_id="ready-probe",
            sender=sender,
            received_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            subject="ready",
            text="ready",
            ours=False,
        )
        practice: PracticeSystem = silent
        control = Coordinator(copy, Path(made), Ports(practice, silent, ReadsNothing(), SystemClock()), seat.reading)
        try:
            return bool(sender) and control.listed(email, attach.SHADOW)["ok"]
        finally:
            control.close()


def workspace_said(commit: str, folder: Path | None = None) -> None:
    """Keep the commit at which the workspace is ready."""
    if not _COMMIT.fullmatch(commit):
        raise PortFailed("malformed_call")
    at = (folder or switch.folder()) / WORKSPACE_READY
    part = at.with_name(f".{at.name}.tmp")
    part.write_text(json.dumps({"commit": commit}), encoding="utf-8")
    part.replace(at)


def _workspace_at(release: str) -> bool:
    at = switch.folder() / WORKSPACE_READY
    return bool(release) and at.is_file() and json.loads(at.read_text(encoding="utf-8"))["commit"] == release


def _tick(store: Path) -> float | None:
    if not store.is_file():
        return None
    conn = schema.connect_read_only(store)
    try:
        row = conn.execute("SELECT last_tick_at FROM clock").fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def ready(opened: Callable[[], Seat] = open_seat, commit: str = "") -> dict[str, Any]:
    """``commit``: the workspace's own, when it is the one asking and is ready itself."""
    stands: list[str] = []

    def gate(name: str, look: Callable[[], Any]) -> Any:
        try:
            got = look()
        except Exception as exc:  # noqa: BLE001 - each gate says so by its own name
            stands.append(f"{name}:{getattr(exc, 'code', type(exc).__name__)}")
            return None
        if got is False:
            stands.append(name)
        return got

    said, store = switch.read(), live.store(live.home())
    release = RELEASE.read_text().strip() if RELEASE.is_file() else ""
    if said.value == switch.OFF:
        stands.append(f"switch:{said.why}")
    elif commit:
        workspace_said(commit)
    gate("workspace", lambda: _workspace_at(release))
    tick, now = gate("store", lambda: _tick(store)), SystemClock().now()
    gate("loop_ticking", lambda: tick is not None and now - tick < TICKED_S)
    customer = gate("customer", _customer) or {}
    if customer and not by_graph(customer):
        stands.append("mail_path")
    allowances = sorted(set(_allowances(customer)))
    if allowances and not _lifted():
        stands.append("allowances_not_applied")
    seat = gate("settings", opened)
    lines = 0
    if seat is not None:
        lines = len(seat.reading.firm.roster) + len(seat.reading.firm.admins)
        gate("roster", lambda: lines > 0)
        gate("broker", lambda: seat.mail.ask("sent", request_id="ready-probe") is not None)
        gate("stop_and_policy", lambda: seat.reading.checks.listing("ready-probe", "") is not None)
        gate("model_key", _keyed(said))
        gate("listing", lambda: dry_listing(seat))
        seat.practice.close()
    return {
        "ok": not stands,
        "protocol": PROTOCOL,
        "ready": not stands,
        "not_ready": stands,
        "release": release,
        "switch": {"value": said.value, "ceiling": said.ceiling, "why": said.why, "since": said.since},
        "schema": schema.VERSION,
        "last_tick_at": tick,
        "roster_lines": lines,
        "allowances": allowances,
    }


def _keyed(said: switch.Reading) -> Callable[[], bool]:
    def look() -> bool:
        from control.live.reasoner import credential, price

        return said.reader is not None and price(credential()[1], said.reader.model) is not None

    return look


__all__ = ["by_graph", "dry_listing", "ready"]
