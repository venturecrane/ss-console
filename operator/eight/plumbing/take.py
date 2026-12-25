"""A request handed over by the Operator made into a record here, before any agent sees it.

    python -m eight.plumbing.take <row> --seat-app A --repo R --home ~/workrunner

It writes the request's matter, its cost limit, its conversation and, last, its ROUTE, the mark that it was taken here.
One without it, or with the receipts of the code before this, may have been saved or replied to already in a way that
cannot be read here, and is never worked on (:func:`begun_before`). The mail, the file and the Library are not laid out
here: the Lead does that with its tool.

Prints ``WORKRUNNER_END <row> <code>``, which bin/ops-workrunner-run waits for; at ``to_monitor`` it leaves the task
bin/ops-monitor finds the request by.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any

from eight.plumbing import OLD_RECEIPTS, STAGED, Seat, cost, ops
from eight.plumbing.thread import ROW_ID, whole

STANDALONE = "standalone"
TAKEN, DELIVERED, OTHER_ROUTE = "to_monitor", "already_delivered", "on_the_other_route"
#: The seat's own words for a request that is not ours to do, as the claim's caller knows them.
CLOSED = {"already_delivered": DELIVERED, "not_the_workspaces": "handover_not_ours"}
CONVERSATION, MATTER, ROUTE = "conversation", "matter", "route"


def _record(home: Path) -> Path:
    """The request's record, out of the agents' reach (record.py)."""
    return home.parent.parent / "state" / "monitor" / "eight" / home.name


def route(home: Path) -> str:
    """``standalone`` for a request taken here, else ""."""
    path = _record(home) / ROUTE
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


def begun_before(home: Path) -> bool:
    """A request the code before this began: it is SMD's, told once and closed, whatever it holds."""
    return not route(home) or (home / OLD_RECEIPTS).exists()


def _begun_elsewhere(home: Path) -> bool:
    """Whether the code before this has worked on it: something staged, saved or paid for, a record with no route, or a lead's
    folder that names it. What the old claim only laid out for reading is no receipt."""
    if any((home / name).exists() for name in (OLD_RECEIPTS, STAGED, cost.RUNS)):
        return True
    leads = home.parent.parent.glob("state/monitor/lead-*/homes")
    named = any(str(home) in p.read_text(encoding="utf-8").split() for p in leads)
    return named or (_record(home) / "state.json").exists()


def take(seat: Seat, home: Path, settings: dict[str, Any]) -> str:
    """:data:`TAKEN`, or why not. Safe to ask again: the limit stays as first written, and a conversation the seat
    could not name the first time is written once it can."""
    if (home / "delivered.json").exists():
        return DELIVERED
    if not route(home) and _begun_elsewhere(home):
        return OTHER_ROUTE
    got = ops.handover_row(seat, owed_id=home.name)
    if not got["ok"]:
        return CLOSED.get(got["error"], f"handover_row_{got['error']}")
    row = got["row"]
    if not (home / cost.LIMIT).is_file():
        whole(home / cost.LIMIT, f"{cost.limit(settings, row):.2f}\n")
    whole(home / MATTER, str(row.get("matter_number") or row.get("matter_id") or ""))
    said = str(row.get("conversation_id") or "") or f"row:{home.name}"
    whole(home / CONVERSATION, hashlib.sha256(said.encode()).hexdigest()[:20] + "\n")
    whole(_record(home) / ROUTE, STANDALONE + "\n")  # last: cut short before it, the request is simply taken again
    return TAKEN


def conversation(home: Path) -> str:
    """The email conversation the request is in, as one word: two requests of one conversation are done one after the
    other, the second having read the first's reply. One not known is a conversation of its own."""
    path = home / CONVERSATION
    return (path.read_text(encoding="utf-8").strip() if path.is_file() else "") or home.name


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eight.plumbing.take")
    ap.add_argument("row")
    for flag in ("--seat-app", "--repo", "--home"):
        ap.add_argument(flag, required=True)
    a = ap.parse_args(argv)
    if not ROW_ID.fullmatch(a.row):
        ap.error("not a request's id")
    from eight.plumbing.seat import open_seat

    home, repo = Path(a.home) / a.row, Path(a.repo)
    end = take(open_seat(a.seat_app, repo, home), home, cost.settings(repo, a.seat_app))
    end = TAKEN if end == OTHER_ROUTE else end  # it has its task already, by which the Coordinator tells SMD
    print(f"WORKRUNNER_END {a.row} {end}")
    return 0 if end in (TAKEN, DELIVERED) else 1


if __name__ == "__main__":
    raise SystemExit(main())
