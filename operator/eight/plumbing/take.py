"""A request handed over by the Operator, or a scheduled run, made into a record here, before any agent sees it.

    python -m eight.plumbing.take <row> --seat-app A --repo R --home ~/workrunner [--routine <entry>]

It writes the request's matter, its cost limit, its conversation and, last, its ROUTE, the mark that it was taken here.
The mail, the file and the Library are not laid out here: the Lead does that with its tool. With ``--routine`` nobody
asked for the work: the seat is asked nothing, and the route alone is written, with the entry of ready_made.py it starts.

Prints ``WORKRUNNER_END <row> <code>``, which bin/ops-workrunner-run waits for; at ``to_monitor`` it leaves the task
bin/ops-monitor finds the request by.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any

from eight.plumbing import Seat, cost, ops
from eight.plumbing.thread import ROW_ID, whole

STANDALONE, ROUTINE = "standalone", "routine"
TAKEN, DELIVERED = "to_monitor", "already_delivered"
#: The seat's own words for a request that is not ours to do, as the claim's caller knows them.
CLOSED = {"already_delivered": DELIVERED, "not_the_workspaces": "handover_not_ours"}
CONVERSATION, MATTER, ROUTE = "conversation", "matter", "route"


def _record(home: Path) -> Path:
    """The request's record, out of the agents' reach (record.py)."""
    return home.parent.parent / "state" / "monitor" / "eight" / home.name


def route(home: Path) -> str:
    """``standalone`` for a request taken here, ``routine <entry>`` for a scheduled run, else ""."""
    path = _record(home) / ROUTE
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


def routine(home: Path) -> str:
    """The entry (ready_made.py) that a scheduled run taken here starts; "" for a request."""
    word, _, name = route(home).partition(" ")
    return name if word == ROUTINE else ""


def take(seat: Seat, home: Path, settings: dict[str, Any]) -> str:
    """:data:`TAKEN`, or why not. Safe to ask again: the limit stays as first written, and a conversation the seat
    could not name the first time is written once it can."""
    if (home / "delivered.json").exists():
        return DELIVERED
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
    ap.add_argument("--routine", default="", help="a scheduled run, by the name of its entry")
    a = ap.parse_args(argv)
    if not ROW_ID.fullmatch(a.row):
        ap.error("not a request's id")
    from eight.plumbing.seat import open_seat

    home, repo, end = Path(a.home) / a.row, Path(a.repo), TAKEN
    if a.routine:
        whole(_record(home) / ROUTE, f"{ROUTINE} {a.routine}\n")
    else:
        end = take(open_seat(a.seat_app, repo, home), home, cost.settings(repo, a.seat_app))
    print(f"WORKRUNNER_END {a.row} {end}")
    return 0 if end in (TAKEN, DELIVERED) else 1


if __name__ == "__main__":
    raise SystemExit(main())
