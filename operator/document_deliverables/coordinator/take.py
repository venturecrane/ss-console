"""A request handed by the Operator, or a scheduled run, made into a record here, before any agent sees it.

    python -m document_deliverables.coordinator.take <row> --seat-app A --repo R --home ~/workrunner [--routine <entry>]

It writes the request's matter, its cost limit, its conversation and, last, its ROUTE, the mark that it was taken here.
With ``--routine`` the seat is asked nothing: the route alone is written, with the entry of ready_made.py it starts.
Prints ``WORKRUNNER_END <row> <code>``, which bin/ops-coordinator-run waits for; at ``to_monitor`` it leaves the task
bin/ops-supervisor finds the request by.
"""

from __future__ import annotations

import argparse
import hashlib
import re
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from document_deliverables.coordinator import limit, thread
from document_deliverables.plumbing import AFTER_CLAIM, REQUEST_DIR, Seat, firm
from document_deliverables.seat import ops
from document_deliverables.coordinator.thread import ROW_ID, Say, text_of, whole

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
    return text_of(_record(home) / ROUTE).strip()


def routine(home: Path) -> str:
    """The entry (ready_made.py) that a scheduled run taken here starts; "" for a request."""
    word, _, name = route(home).partition(" ")
    return name if word == ROUTINE else ""


def take(seat: Seat, home: Path, settings: dict[str, Any]) -> str:
    """:data:`TAKEN`, or why not. Safe to ask again: the limit stays as first written, and a conversation the seat
    could not name the first time is written once it can."""
    if (home / "delivered.json").exists():
        return DELIVERED
    got = ops.handed_row(seat, owed_id=home.name)
    if not got["ok"]:
        return CLOSED.get(got["error"], f"handover_row_{got['error']}")
    row = got["row"]
    if not (home / limit.LIMIT).is_file():
        whole(home / limit.LIMIT, f"{firm.request_limit(settings, row):.2f}\n")
    whole(home / MATTER, str(row.get("matter_number") or row.get("matter_id") or ""))
    said = str(row.get("conversation_id") or "") or f"row:{home.name}"
    whole(home / CONVERSATION, hashlib.sha256(said.encode()).hexdigest()[:20] + "\n")
    whole(_record(home) / ROUTE, STANDALONE + "\n")  # last: cut short before it, the request is simply taken again
    return TAKEN


def conversation(home: Path) -> str:
    """The email conversation the request is in, as one word. One not known is a conversation of its own."""
    return text_of(home / CONVERSATION).strip() or home.name


def related(home: Path, say: Say) -> bool:
    """This sender's other requests on this workspace and anyone's still open, newest first, and how each ended."""
    asked = [h for h in home.parent.iterdir() if ROW_ID.fullmatch(h.name) and (h / AFTER_CLAIM).is_file()]
    by = {h.name: parseaddr(str(thread.after(h).get("requester") or ""))[1].lower() for h in asked}
    if not (who := by.pop(home.name, "")):
        say("Run `thread` first: it finds who is asking.")
        return False
    root = home.parent.parent
    going = {h.name for h in home.parent.iterdir() if any((root / "inbox").glob(f"task-monitor-*-{h.name}.md"))}
    same = [home.parent / h for h in by if h in going or by[h] == who]
    same.sort(key=lambda h: (h.name in going, (h / AFTER_CLAIM).stat().st_mtime), reverse=True)
    for h in same[:20]:
        outs = (root / "outbox").glob(f"task-monitor-*-{h.name}.md")
        ended = [e for out in outs for e in re.findall(r"^MONITOR \S+ (\S+)", out.read_text(errors="replace"), re.M)]
        still = f"open, {'before' if h.name < home.name else 'after'} this one"
        say(f"{h.name} {still if h.name in going else (ended or ['ended'])[-1]}: {h / REQUEST_DIR}, {h / AFTER_CLAIM}")
    say(f"{len(same)} other request(s). They tell you what was asked and how they like things; every "
        "fact in the work still comes from this matter's own file." if same else "No other request.")  # fmt: skip
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.coordinator.take")
    ap.add_argument("row")
    for flag in ("--seat-app", "--repo", "--home"):
        ap.add_argument(flag, required=True)
    ap.add_argument("--routine", default="", help="a scheduled run, by the name of its entry")
    a = ap.parse_args(argv)
    if not ROW_ID.fullmatch(a.row):
        ap.error("not a request's id")
    from document_deliverables.seat.door import open_seat

    home, repo, end = Path(a.home) / a.row, Path(a.repo), TAKEN
    if a.routine:
        whole(_record(home) / ROUTE, f"{ROUTINE} {a.routine}\n")
    else:
        end = take(open_seat(a.seat_app, repo, home), home, firm.settings(repo, a.seat_app))
    print(f"WORKRUNNER_END {a.row} {end}")
    return 0 if end in (TAKEN, DELIVERED) else 1


if __name__ == "__main__":
    raise SystemExit(main())
