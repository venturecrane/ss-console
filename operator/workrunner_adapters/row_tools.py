"""The lead's reach into its own rows on the seat, over calls that already exist. Reads only: nothing here files,
sends or ends a row (the finish does, bin/ops-monitor).

    python -m workrunner_adapters.row_tools <verb> <row> [args] [--seat-app A] [--repo R] [--home ~/workrunner]

* ``thread <row>``: the request and its whole thread laid out again (``inputs/request/``), and every message in
  the conversation since the claim, with its files, in ``thread/`` (``answer_thread``, ``answer_file``).
* ``new <row> --since <ISO UTC>``: how many messages FROM THE FIRM arrived in the row's conversation since then.
  The firm is the requester's own mail domain; the Operator's replies, SMD's, other senders and other threads do
  not count. bin/ops-monitor asks it before staging and before the finish.
* ``list <row>``: every file on the row's matter (``matter_listing``) in ``matter/listing.json``.
* ``fetch <row> <file id>...``: those files, as the firm has them now, in ``matter/files/`` (``pull_files``).
* ``read <row> <file id> <pages e.g. 3-5,9>``: the pages already saved for that file's bytes (the seat's page store,
  then the workspace's), each in ``pages/<file id>/<n>.txt``. A page not saved is named: open the file yourself.
* ``related <row>``: this sender's other requests the workspace has had, newest first, each with where its request,
  its thread and its work are, and how it ended (the monitor's line in ``~/outbox``). Needs ``thread`` first, which
  records the sender.
* ``check <row> <result.json>``: code's check (result_check.run) on a result before it is ended, ``check.json``.

Each verb works only on a row this workspace holds a task for (``~/inbox/[task-]monitor-*-<row>.md``), that no
person holds (still_ours.held_by_person) and that the seat still gives as the workspace's. Prints file paths,
counts and codes, never client text; the last line is ``<VERB> <row> <code or count>``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from workrunner_adapters import still_ours
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import write_whole as _write_whole

VERBS = ("thread", "new", "list", "fetch", "read", "related", "check")
#: The sender of a row's request, as ``thread`` read it: what ``related`` matches on.
REQUESTER = "requester"


def write_whole(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_whole(path, text)


def own_task(ops_home: Path, rid: str) -> bool:
    inbox = ops_home / "inbox"
    return any(inbox.glob(f"monitor-*-{rid}.md")) or any(inbox.glob(f"task-monitor-*-{rid}.md"))


def gate(seat: SeatCall, home: Path, rid: str) -> dict[str, Any] | str:
    """The row as the seat gives it now, or the code refusing the verb."""
    ops_home = still_ours.ops_home(home)
    if not own_task(ops_home, rid):
        return "not_this_sessions_row"
    if still_ours.held_by_person(ops_home, rid):
        return "held_by_person"
    return still_ours.read(seat, rid)


def _domain(address: str) -> str:
    """The mail domain of an address, written bare or as ``Name <a@b>``."""
    return parseaddr(address)[1].rpartition("@")[2].strip().lower()


def from_firm(got: dict[str, Any]) -> list[dict[str, Any]]:
    """The messages of an ``answer_thread`` answer sent by the firm: the requester's own domain."""
    firm = _domain(str(got.get("requester") or ""))
    msgs = [m for m in got.get("messages") or [] if isinstance(m, dict)]
    return [m for m in msgs if firm and _domain(str(m.get("sender") or "")) == firm]


def new_from_firm(seat: SeatCall, row: dict[str, Any], since: str) -> int | str:
    got = seat("answer_thread", {"request_ref": str(row.get("request_ref") or ""), "since": since})
    if not got.get("ok"):
        return f"thread_{got.get('error') or 'unread'}"
    return len(from_firm(got))


def thread(seat: SeatCall, home: Path, row: dict[str, Any]) -> str:
    from workrunner_adapters.handover_job import lay_out_request_again

    if not lay_out_request_again(seat, row, home / "inputs" / "request"):
        return "mail_unread"
    since = str(row.get("claimed_at") or "")
    got = seat("answer_thread", {"request_ref": str(row.get("request_ref") or ""), "since": since}) if since else {}
    out = home / "thread"
    files = out / "files"
    files.mkdir(parents=True, exist_ok=True)
    msgs = [m for m in got.get("messages") or [] if isinstance(m, dict)] if got.get("ok") else []
    for m in msgs:
        for a in m.get("attachments") or []:
            aid = str(a.get("attachment_id") or "")
            name = Path(str(a.get("name") or aid)).name
            dest = files / f"{str(m.get('graph_message_id'))[-12:]}-{name}"
            if aid and not dest.exists():
                seat(
                    "answer_file", {"graph_message_id": m["graph_message_id"], "attachment_id": aid, "dest": str(dest)}
                )
    write_whole(out / "after-claim.json", json.dumps({"requester": got.get("requester"), "messages": msgs}, indent=1))
    if parseaddr(str(got.get("requester") or ""))[1]:
        write_whole(home / REQUESTER, parseaddr(str(got["requester"]))[1].lower() + "\n")
    print(home / "inputs" / "request")
    print(out / "after-claim.json")
    return str(len(msgs))


def listing(seat: SeatCall, home: Path, row: dict[str, Any]) -> str:
    if not row.get("matter_id"):
        return "no_matter"
    got = seat("matter_listing", {"matter_id": str(row["matter_id"])})
    if not got.get("ok"):
        return f"listing_{got.get('error') or 'unread'}"
    write_whole(home / "matter" / "listing.json", json.dumps(got.get("files") or [], indent=1))
    print(home / "matter" / "listing.json")
    return str(len(got.get("files") or []))


def _listed(home: Path) -> dict[str, dict[str, Any]]:
    try:
        return {str(f.get("id")): f for f in json.loads((home / "matter" / "listing.json").read_text("utf-8"))}
    except (OSError, ValueError):
        return {}


def fetch(seat: SeatCall, home: Path, row: dict[str, Any], ids: list[str]) -> str:
    if not row.get("matter_id"):
        return "no_matter"
    listed = _listed(home)
    names = {i: f"{i} {Path(str((listed.get(i) or {}).get('name') or i)).name}" for i in ids}
    dest = home / "matter" / "files"
    dest.mkdir(parents=True, exist_ok=True)
    got = seat("pull_files", {"matter_id": str(row["matter_id"]), "files": names, "dest": str(dest)})
    if not got.get("ok"):
        return f"fetch_{got.get('error') or 'refused'}"
    for fid, sha in (got.get("sha256") or {}).items():
        print(f"{dest / names[fid]} {sha}")
    return str(len(got.get("sha256") or {}))


def _pages(text: str) -> list[int]:
    from workrunner_adapters.prepare_ondemand import parse_pages

    return parse_pages(text)


def read(seat: SeatCall, home: Path, fid: str, pages: list[int]) -> str:
    from workrunner_adapters import order_pages
    from workrunner_adapters.prepare_reads import _SeatStore

    found = sorted((home / "matter" / "files").glob(f"{fid} *"))
    if not found:
        return "fetch_first"
    sha = hashlib.sha256(found[0].read_bytes()).hexdigest()
    got = order_pages.chained(_SeatStore(seat), root=home.parent / "page-store").readings(sha, pages)
    name = found[0].name.partition(" ")[2]
    for n, text in sorted(got.items()):
        write_whole(home / "pages" / fid / f"{n}.txt", f"=== {name} | page {n} ===\n{text}\n")
        print(home / "pages" / fid / f"{n}.txt")
    unsaved = [n for n in pages if n not in got]
    if unsaved:
        print(f"not saved, open {found[0]} yourself: pages {','.join(map(str, unsaved))}")
    return f"saved {len(got)} unsaved {len(unsaved)}"


def _ending(ops_home: Path, rid: str) -> str:
    for out in sorted((ops_home / "outbox").glob(f"task-monitor-*-{rid}.md")):
        lines = [x for x in out.read_text(encoding="utf-8", errors="replace").splitlines() if x.startswith("MONITOR ")]
        if lines:
            return lines[-1].split()[2] if len(lines[-1].split()) > 2 else "ended"
    return "open"


def related(home: Path) -> str:
    """This sender's other rows on the workspace, by its recorded address, newest first."""
    try:
        who = (home / REQUESTER).read_text(encoding="utf-8").strip()
    except OSError:
        return "thread_first"
    ops_home = still_ours.ops_home(home)
    others = []
    for h in home.parent.iterdir():
        try:
            same = h != home and (h / REQUESTER).read_text(encoding="utf-8").strip() == who
        except OSError:
            same = False
        if same:
            others.append(h)
    others.sort(key=lambda h: (h / REQUESTER).stat().st_mtime, reverse=True)
    for h in others[:20]:
        work = sorted((ops_home / "work").glob(f"*/handover-{h.name}"))
        print(
            f"{h.name} {_ending(ops_home, h.name)} {h / 'inputs' / 'request'} {h / 'thread'} {work[0] if work else ''}"
        )
    return str(len(others))


def check(home: Path, row: dict[str, Any], result: Path) -> str:
    from workrunner_adapters import result_check

    done = result_check.run(home, row, json.loads(result.read_text(encoding="utf-8")), owed=str(row.get("id") or ""))
    print(home / result_check.CHECK_JSON)
    return "ok" if done.ok else f"failed {len(done.findings)}"


def run(verb: str, seat: SeatCall, home: Path, rid: str, rest: list[str], since: str = "") -> str:
    row = gate(seat, home, rid)
    if isinstance(row, str):
        return row
    if verb == "new":
        return str(new_from_firm(seat, row, since))
    if verb == "thread":
        return thread(seat, home, row)
    if verb == "list":
        return listing(seat, home, row)
    if verb == "fetch":
        return fetch(seat, home, row, rest)
    if verb == "related":
        return related(home)
    if verb == "read":
        return read(seat, home, rest[0], _pages(rest[1])) if len(rest) == 2 else "usage"
    return check(home, row, Path(rest[0])) if rest else "usage"


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.row_tools")
    ap.add_argument("verb", choices=VERBS)
    ap.add_argument("row")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--since", default="")
    ap.add_argument("--seat-app", default=os.environ.get("OPS_SEAT_APP", ""))
    ap.add_argument("--repo", default=str(Path.home() / "dev" / "ss-console"))
    ap.add_argument("--home", default=str(Path.home() / "workrunner"))
    a = ap.parse_args(argv)
    home = Path(a.home) / a.row
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=home / "readback")
    end = run(a.verb, seat, home, a.row, a.rest, a.since)
    print(f"{a.verb.upper()} {a.row} {end}")
    return 0 if end[:1].isdigit() or end.startswith(("ok", "saved")) else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["VERBS", "from_firm", "gate", "new_from_firm", "run"]
