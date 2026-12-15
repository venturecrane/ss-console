"""A job request passed to the workspace at intake goes STRAIGHT to the monitor agent's worker (2026-12-15).

The Captain's model: the firm asks, and the workspace's agents do it. A row of reason ``request``
(``workspace_broker/job_intake.py``) is never run through the walled general kind: a $0 proof on 2026-12-15
showed that route passing 8 of 9 flawed results. The work runner claims the row as it claims every hand-over
row (``ops-finisher-claim``, the same one claim per row), and ``handover_job.run_job`` hands a ``request`` row
here before any model runs:

- :func:`prepare` lays out the row's inputs in its home, as the walled run would (``handover_job.lay_out``:
  the request and its thread, the matter, the library, the rules; reads only, no model), writes the row's cap
  (``cap_usd``: the cap of the kind the request is, read from that kind's own ``kind.toml``, else the general
  kind's ``handover_job.DEFAULT_CAP_USD``) and its stop time (``stop_by``, epoch seconds: the kind's own wall,
  its ``[limits] wall_s``, else the work runner's general wall ``seat_job.WALL_S``, counted from now, or the
  row's deadline on the seat, whichever comes first), and answers ``to_monitor``. ``bin/ops-workrunner-run`` then leaves
  the row's hand-work task in ``~/inbox``, which the monitor agent opens a worker on (finisher/monitor-brief.md),
  and ``bin/ops-monitor`` holds that worker to ``cap_usd`` and stops it at ``stop_by``, so no worker runs on a
  row the seat no longer holds open.
- ``stage`` (the CLI below), run by the monitor agent once its worker ends READY TO FILE, stages the worker's
  result through the same held seat a staged run uses (``handover_staged.StagedSeat``): each document held on
  disk by its stable id, the record the seat's delivery would be given captured and never sent, and
  ``handover_staged.stage`` writing the staged result the checked finish files from
  (``workrunner_adapters.seat_job <row> --finish-from <home>/staged``). It files and sends nothing.

The worker's result, a JSON file the worker writes in its work folder::

    {"form": "new_document" | "revision" | "answer",
     "files": [{"path": "<absolute path>", "name": "<name as filed>"}            # a new document
               | {"path": "...", "revises": "<file id>", "base_sha256": "<the delivered file's sha256>"}],
     "answer": [{"sentence": "...", "page": 3, "file_name": "<matter file name>"}],
     "follow_ups": ["<message id>", ...]}

FOLLOW-UPS (12-15). A firm email on a request the workspace already holds (the same lane, matter and class)
gets the lane's "underway" answer and opens no second row; its id, sender, time and words are appended to the
held row's ``envelope.follow_ups`` on the seat (``workspace_broker/smd_owed.py`` ``record``), whichever thread
it came in. The worker reads them with ``follow-ups`` (the CLI below, which writes them to the row's home,
:data:`FOLLOW_UPS_FILE`) and names every one it took in under ``follow_ups``. :func:`stage_result` re-reads the
row from the seat: a follow-up the result does not name refuses the staging, ``not_staged:follow_up``, and its
words are written to :data:`FOLLOW_UPS_FILE` with the marker :data:`SEND_BACK` that bin/ops-monitor reads to
send the worker back (held to the same row cap and stop time, so never unbounded).

What the reply may say is ``workspace_broker/handover_reply.compose``'s, as for every hand-over; a result it
cannot word is not staged. Ids and codes only on stdout.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from workrunner_adapters import handover_job, handover_staged
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import write_whole

#: The row's reason this route takes (workspace_broker/handover.py ``REQUEST``).
REASON = "request"
ENDING = "to_monitor"
CAP_FILE = "cap_usd"
STOP_FILE = "stop_by"
#: The monitor agent's own cap, per session, in dollars: it opens workers and reads outcomes, never a document
#: (finisher/monitor-brief.md). Read by bin/ops-monitor, which stops it here and pages; its one home.
MONITOR_CAP_USD = 15.0
PACK_KINDS = Path(__file__).resolve().parents[1] / "packs" / "law_ca" / "kinds"
#: The row's follow-ups as the worker reads them, in the row's home (client words: the workspace only).
FOLLOW_UPS_FILE = "follow-ups.md"
#: Left beside :data:`FOLLOW_UPS_FILE` when a staging was refused for a follow-up: bin/ops-monitor sends the
#: worker back once and removes it. Ids only.
SEND_BACK = "follow-ups.send"
FOLLOW_UP = "not_staged:follow_up"
#: Left in the row's home when the shared check blocked its staging (handover_staged.CHECK_FILE holds the
#: findings): bin/ops-monitor sends the worker back once to fix them and removes it.
CHECK_SEND = "check.send"


def follow_ups(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The follow-ups the seat holds on the row, oldest first (``envelope.follow_ups``); [] when none."""
    held = (row.get("envelope") or {}).get("follow_ups")
    return [f for f in held if isinstance(f, dict) and str(f.get("message_id") or "")] if isinstance(held, list) else []


def missing_follow_ups(row: dict[str, Any], result: dict[str, Any]) -> list[dict[str, Any]]:
    """The row's follow-ups the worker's result does not name in its ``follow_ups``."""
    named = result.get("follow_ups")
    taken = {str(x) for x in named} if isinstance(named, list) else set()
    return [f for f in follow_ups(row) if str(f["message_id"]) not in taken]


def write_follow_ups(home: Path, found: list[dict[str, Any]], *, send_back: bool = False) -> None:
    """The follow-ups written to the row's home for its worker; with ``send_back``, the marker beside them."""
    home.mkdir(parents=True, exist_ok=True)
    parts = [
        "# Follow-ups the firm sent on this request\n\nName each message id below in your result.json "
        '"follow_ups" once you have taken it in.\n'
    ]
    for f in found:
        parts.append(
            f"\n## {f['message_id']}\n\n- From: {f.get('sender') or '(not recorded)'}\n"
            f"- Recorded: {f.get('at') or '(not recorded)'}\n\n{f.get('text') or '(its words were not recorded: read it from the mailbox by its id)'}\n"
        )
    write_whole(home / FOLLOW_UPS_FILE, "".join(parts))
    if send_back:
        write_whole(home / SEND_BACK, "".join(f"{f['message_id']}\n" for f in found))


def kind_of(row: dict[str, Any]) -> str:
    """The pack's kind a request is, from its lane and document class; "" for a request of no known kind."""
    from workrunner_adapters import seat_job

    klass = str(row.get("document_class") or "")
    if klass in seat_job.KIND_OF:
        return seat_job.KIND_OF[klass]
    lane = str((row.get("envelope") or {}).get("lane") or "")
    return {"demand": seat_job.DEMAND, "records": seat_job.RECORDS, "medchron": seat_job.CHRONOLOGY}.get(lane, "")


def _declared(row: dict[str, Any], kinds: Path):
    from workrunner.core.declaration import load

    kind = kind_of(row)
    declared = kinds / kind / "kind.toml"
    return load(declared) if kind and declared.is_file() else None


def wall_s(row: dict[str, Any], kinds: Path = PACK_KINDS) -> int:
    """The kind's own wall clock on the workspace (its kind.toml ``[limits] wall_s``), else the general one."""
    from workrunner_adapters import seat_job

    decl = _declared(row, kinds)
    return decl.wall_s if decl is not None and decl.wall_s > 0 else seat_job.WALL_S


def stop_by(row: dict[str, Any], now: float, kinds: Path = PACK_KINDS) -> int:
    """When the row's worker must be stopped, epoch seconds: the kind's wall from ``now``, or the row's own
    deadline on the seat (past it the seat ends the row), whichever comes first."""
    from datetime import datetime

    end = now + wall_s(row, kinds)
    due = str(row.get("deadline_at") or "")
    try:
        end = min(end, datetime.fromisoformat(due.replace("Z", "+00:00")).timestamp())
    except ValueError:
        pass  # no deadline recorded: the kind's wall alone
    return int(end)


def cap_usd(row: dict[str, Any], kinds: Path = PACK_KINDS) -> float:
    """The kind's own approved per-job cap (its kind.toml ``[cost] cap_micros``), else the general kind's."""
    decl = _declared(row, kinds)
    return decl.cap_micros / 1_000_000 if decl is not None else handover_job.DEFAULT_CAP_USD


def prepare(seat: SeatCall, home: Path, row: dict[str, Any]) -> str:
    """The row's inputs laid out and its cap written for the monitor agent's worker; no model runs."""
    write_whole(home / CAP_FILE, f"{cap_usd(row):.2f}\n")
    write_whole(home / STOP_FILE, f"{stop_by(row, time.time())}\n")
    if follow_ups(row):
        write_follow_ups(home, follow_ups(row))
    inputs = home / "inputs"
    if row.get("matter_id"):
        laid = handover_job.lay_out(seat, row, inputs)
        if not laid["ok"]:
            return handover_job.could_not(seat, home, str(row["id"]), "inputs_unreadable", str(laid.get("error")))
    else:
        # No matter settled at intake: the worker settles it from the request; the request alone is laid out.
        request, thread = handover_job.read_request(seat, row)
        asked, threaded, _held = handover_job.flow.REQUEST_FILES
        write_whole(inputs / "request" / asked, request + "\n")
        write_whole(inputs / "request" / threaded, thread + "\n")
    return ENDING


def _record(owed_id: str, result: dict[str, Any], held: handover_staged.StagedSeat, matter_id: str, home: Path):
    """The record the seat's delivery would be given, every document held first."""
    folder = f"Requested {time.strftime('%Y-%m-%d', time.localtime())} {owed_id[-6:]}"
    files = []
    for f in result.get("files") or []:
        if f.get("revises"):
            got = held.dry_file_version(matter_id, str(f["revises"]), str(f.get("base_sha256") or ""), str(f["path"]))
            files.append({**{k: got[k] for k in ("file_id", "name", "bytes", "sha256")}, "revises": str(f["revises"])})
        else:
            got = held.dry_file(matter_id, "", folder, str(f["name"]), str(f["path"]))
            files.append({k: got[k] for k in ("file_id", "name", "bytes", "sha256")})
    return {"owed_id": owed_id, "form": str(result.get("form") or ""), "files": files,
            "answer": list(result.get("answer") or [])}  # fmt: skip


def stage_result(owed_id: str, *, home_root: Path, seat: SeatCall, result: dict[str, Any]) -> str:
    """The worker's checked result staged for the checked finish, once; the ending code. Files nothing."""
    from workspace_broker.handover_reply import Unworded, compose

    home = home_root / owed_id
    if (home / "delivered.json").exists():
        return "already_delivered"
    if (home / handover_staged.OUT / handover_staged.STAGED_JSON).exists():
        return handover_staged.ENDING
    held = handover_staged.hold(seat, home)
    got = held("handover_row", {"owed_id": owed_id})
    if not got.get("ok"):
        return f"handover_row_{got.get('error') or 'unread'}"
    missing = missing_follow_ups(got["row"], result)
    if missing:
        # A follow-up the firm sent that the result never took in: not staged, and its words go to the worker.
        write_follow_ups(home, missing, send_back=True)
        return FOLLOW_UP
    matter_id = str(got["row"].get("matter_id") or "")
    if result.get("files") and not matter_id:
        return "not_staged:no_matter"  # a row with no settled matter may be answered, never filed to
    record = _record(owed_id, result, held, matter_id, home)
    try:
        compose(record["form"], record["files"], record["answer"])  # the one reply's words, or not staged
    except Unworded:
        return "not_staged:unworded"

    def deliver(seat_: SeatCall, _home: Path, _owed: str) -> str:
        sent = seat_("handover_deliver", {"record": record})
        return "delivered" if sent.get("ok") else f"deliver_{sent.get('error') or 'refused'}"

    named = result.get("follow_ups")
    taken = [str(x) for x in named] if isinstance(named, list) else []
    got_ = handover_staged.stage(held, home, owed_id, matter_id, deliver, handover_job.could_not,
                                 library_class=handover_job.library_name(got["row"]),
                                 follow_ups=taken)  # fmt: skip
    if got_ == handover_staged.NOT_STAGED_CHECK:
        found = json.loads((home / handover_staged.CHECK_FILE).read_text(encoding="utf-8"))
        if all(f.get("code") == "check_unavailable" for f in found):
            # Nothing of the firm's to check against (no example laid out, or no check for the pack): the worker
            # cannot fix that, so the row ends once and pages, never a loop to the cap.
            return handover_job.could_not(
                held, home, owed_id, "work_not_finished", "check_unavailable: no firm example"
            )
        # The shared check blocked a document the worker can fix: its findings are in the row's home.
        write_whole(home / CHECK_SEND, "check\n")
    return got_


def read_follow_ups(owed_id: str, *, home_root: Path, seat: SeatCall) -> int:
    """The row's follow-ups re-read from the seat and written to its home; prints their ids, never their words."""
    got = seat("handover_row", {"owed_id": owed_id})
    if not got.get("ok"):
        print(f"FOLLOW_UPS {owed_id} handover_row_{got.get('error') or 'unread'}")
        return 1
    found = follow_ups(got["row"])
    write_follow_ups(home_root / owed_id, found)
    print(f"FOLLOW_UPS {owed_id} {len(found)} {' '.join(str(f['message_id']) for f in found)}".rstrip())
    return 0


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_worker")
    ap.add_argument("action", choices=["stage", "follow-ups"])
    ap.add_argument("owed_id")
    ap.add_argument("--result", help="the worker's result.json (stage)")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", required=True, help="the work runner's homes (~/workrunner)")
    a = ap.parse_args(argv)
    scratch = Path(a.home) / a.owed_id / "readback"
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=scratch)
    if a.action == "follow-ups":
        return read_follow_ups(a.owed_id, home_root=Path(a.home), seat=seat)
    if not a.result:
        ap.error("stage needs --result")
    result = json.loads(Path(a.result).read_text(encoding="utf-8"))
    end = stage_result(a.owed_id, home_root=Path(a.home), seat=seat, result=result)
    print(f"WORKRUNNER_END {a.owed_id} {end}")
    return 0 if end == handover_staged.ENDING else 1


if __name__ == "__main__":
    raise SystemExit(main())
