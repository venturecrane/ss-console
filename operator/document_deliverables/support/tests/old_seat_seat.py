"""The seat's half of test_negotiation_old_seat.py, run as a program in the interpreter of a tree that holds a seat's
release: that release's own view and plan code over its own made-up seat (its tests' ``negotiation_ws_kit``), and its
own writer given a record. Every matter, name, amount and sentence is invented.

stdin ``{"act": "plan"}``: each slot's plan, as the release prints it, with what its papers say.
stdin ``{"act": "enter", "slot", "plan", "records": {name: record}}``: for each record, a fresh seat with the same
slot, its dry run, its confirm, and what the firm then has."""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import negotiation_ws_kit as kit  # pyright: ignore[reportMissingImports] - the release's own, on its PYTHONPATH
import pytest
from operator_connector_sdk import seat_limit
from tasks import arrivals  # pyright: ignore[reportMissingImports] - the release's own
from tasks.negotiation import view  # pyright: ignore[reportMissingImports] - the release's own
from workspace_broker import negotiation_ledger as ledger

M1, M2, M3 = (f"{n}{n}{n}{n}{n}{n}{n}{n}-1111-4111-8111-111111111111" for n in (1, 2, 3))
NUMBERS = {M1: "915260", M2: "930191", M3: "930192"}
#: What each matter's offer paper says, and its amount.
SAYS = {m: f"We are authorized to offer ${15 + n},000 to resolve all claims." for n, m in enumerate((M1, M2, M3))}
AMOUNT = {m: 15_000 + 1_000 * n for n, m in enumerate((M1, M2, M3))}
#: The Operator's setting that lets this seat write.
MAY_WRITE = "personas: [{slug: operator, entitlements: {exposure: {internal_write: autonomous}}}]"
CHATTER = "Following up on the lost wage records. Thank you."


class Out:
    """What ``capsys`` is to the kit, outside a test."""

    def __init__(self) -> None:
        self.text = io.StringIO()

    def readouterr(self) -> Any:
        said = self.text.getvalue()
        self.text.seek(0)
        self.text.truncate()
        return SimpleNamespace(out=said)


def _long(lines: int) -> str:
    return "\r\n".join(f"{CHATTER} Item {n}." for n in range(lines))


def _offer(seat: Any, mid: str, lines: int = 1) -> None:
    body = kit.carrier_email(f"{SAYS[mid]}\r\n\r\n{_long(lines)}")
    seat.sb.add_file(f"offer-{NUMBERS[mid]}", "Offer", body, "2026-10-05T18:00:00Z", mid=mid)


def _plain(seat: Any, n: int, body: str, mid: str = M1, hour: int = 9) -> None:
    seat.sb.add_file(f"plain-{n:02d}", f"CLM-{n:04d}", kit.carrier_email(body, 6), f"2026-10-06T{hour:02d}:{n:02d}:00Z", mid=mid)  # fmt: skip


def _emails(seat: Any, count: int, *mids: str) -> None:
    """Plain emails, in turn: one that moves money, one that does not, one the look will not answer for."""
    for n in range(count):
        said = ("They will not pay our demand.", "Please confirm the deposition date.", "No answer is given for this.")
        _plain(seat, n, f"{said[n % 3]} {n}\r\n\r\n{_long(n % 4)}", mids[n % len(mids)])


def _handled(seat: Any, mid: str) -> None:
    """What is saved on the matter now was handled by an earlier slot."""
    arrivals.commit("negotiation", mid, seat.sb.list_files(mid), data=seat.state)


def _mixed(seat: Any) -> None:
    _offer(seat, M1)
    _emails(seat, 7, M1)


def _two_calls(seat: Any) -> None:
    _offer(seat, M1)
    _offer(seat, M2)
    _emails(seat, 26, M1, M2)


def _over_the_money(seat: Any) -> None:
    _offer(seat, M1, 400)
    _offer(seat, M2, 900)
    _emails(seat, 6, M1, M2)


def _earlier(seat: Any) -> None:
    old = kit.carrier_email("We are authorized to offer $9,000 to resolve all claims.", 1)
    seat.sb.add_file("earlier-offer", "Offer", old, "2026-10-01T18:00:00Z")
    near = kit.carrier_email("Our letter follows by separate email.")
    seat.sb.add_file("near-email", "CLM-0042", near, "2026-10-05T18:20:00Z")
    seat.sb.add_file("far-email", "CLM-0042", kit.carrier_email(CHATTER, 3), "2026-10-03T18:20:00Z")
    _handled(seat, M1)
    _offer(seat, M1)
    _emails(seat, 3, M1)


def _no_emails(seat: Any) -> None:
    _offer(seat, M1)
    _offer(seat, M2)


def _only_emails(seat: Any) -> None:
    _emails(seat, 4, M1)


def _three_matters(seat: Any) -> None:
    for n, mid in enumerate((M1, M2, M3)):
        _offer(seat, mid, 30 + 7 * n)
    _emails(seat, 9, M1, M2, M3)


SLOTS = {f.__name__.strip("_"): f for f in (_mixed, _two_calls, _over_the_money, _earlier, _no_emails, _only_emails, _three_matters)}  # fmt: skip


def _seat(slot: str, tmp: Path, patch: pytest.MonkeyPatch, out: Out) -> tuple[Any, str, dict[str, Any]]:
    """A fresh seat at the slot: (the seat, the task, the plan its own release prints)."""
    made = itertools.count(1)
    patch.setattr(ledger, "_ulid", lambda: f"01J0000000000000000000{next(made):04d}")
    patch.setattr(ledger, "_iso_utc", lambda *_a: "2026-10-20T15:00:00Z")
    patch.setattr(view, "today", lambda: "2026-10-20", raising=False)
    (tmp / "limit.yaml").write_text(MAY_WRITE)
    patch.setattr(seat_limit, "SETTINGS", str(tmp / "limit.yaml"))
    seat = kit.Seat(tmp, patch)
    for mid, number in NUMBERS.items():
        seat.sb.matter(mid, number)
        arrivals.commit("negotiation", mid, [], data=seat.state)
    SLOTS[slot](seat)
    task = seat.submit()
    seat.take(task)
    return seat, task, seat.plan(task, out)


def _entry(mid: str) -> dict[str, Any]:
    """The offer as a careful reader lists it, its paper named by what it says."""
    said = kit.event([("", 0)], SAYS[mid], "offer", AMOUNT[mid], "2026-10-05")
    return {**said, "sources": [{"says": SAYS[mid], "message": 0}]}


def _enter(seat: Any, task: str, record: dict[str, Any], out: Out) -> dict[str, Any]:
    dry = seat.dry(task, record, out)
    code, done = seat.enter(task, record, out, dry=dry)
    kept = {str(p.relative_to(seat.state)): json.loads(p.read_text()) for p in sorted(seat.state.rglob("*.json"))}
    return {"exit": code, "dry_run": dry, "confirm": done, "writes": seat.sb.writes, "tabs": seat.sb.tabs,
            "notices": seat.notices(task), "state": kept}  # fmt: skip


def main() -> None:
    ask, out, said = json.load(sys.stdin), Out(), {}
    told = [(s, s) for s in SLOTS] if ask["act"] == "plan" else [(name, ask["slot"]) for name in ask["records"]]
    with contextlib.redirect_stdout(out.text):
        for name, slot in told:
            with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as patch:
                seat, task, plan = _seat(slot, Path(tmp), patch, out)
                if ask["act"] == "plan":
                    said[name] = {"task": task, "plan": plan, "entries": {m: _entry(m) for m in NUMBERS}}
                    continue
                assert plan == ask["plan"], "the same slot is planned the same way"
                said[name] = _enter(seat, task, ask["records"][name], out)
    print(json.dumps({"at": view.__file__, "said": said}))


if __name__ == "__main__":
    main()
