"""A STAGED hand-over: the whole request done, nothing filed and no reply sent, until a person's check files it.

Why (2026-12-15): a $0 proof showed the automatic hand-over's second reader passed 8 of 9 flawed end-to-end
results. Until that gate is proven, a workspace's hand-over runs every step as it does live, but every filing
is HELD the way a dry sitting holds it (dry_sitting.py ``DrySeat``: each document copied into
``<home>/staged/filed/`` with the size and sha256 a read-back would give) and the seat's delivery, which sends
the Operator's one reply, is never called. The switch is per workspace, ``handover.file`` in
ops-machine/workspaces.json: ``"live"`` files and replies as before; ``"staged"``, a missing key, or a
registry that cannot be read holds (fail safe). :func:`file_mode` reads it.

A staged run ends ``staged_for_check`` (the claim ends done; bin/ops-workrunner-run) and leaves, in the row's
home ``~/workrunner/<owed id>/staged/``:

* ``staged.json``: the outcome, the matter, every held filing (name, sha256, size, and its target: the file id
  it is a new version of, or the folder it is made in), the record the seat's delivery would be given, and the
  reply text code would send (workspace_broker/handover_reply.py ``compose``);
* ``record.json``, ``filed/`` and ``dry-manifest.json`` (``lane: handover``): what finish_from.py's checked
  route files from;
* one hand-work task in ``~/inbox`` (the ``pending-<stamp>-<owed id>.md`` form ops-start takes), naming the
  finish command. The hourly triage lists a staged row not finished within an hour
  (bin/lib/work_health_workspace_tasks.py).

THE FINISH (:func:`finish_handover`, reached only through finish_from.py ``finish``, lane ``handover``):
refused while the claim is open, or when the staged outputs are not the bytes the run left
(finish_from ``check_outputs``) or the row is no longer the workspace's; then each document filed once,
intent written before it is sent and read back by sha256 (finish_from ``file_all``, receipts in
``<home>/finish/``), then the seat's delivery once with the real file ids, which records it and sends the
one reply. A second run finds the row delivered and does nothing.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner_adapters.dry_sitting import FINISH, READ_OPS, DrySeat
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_handover import HANDOVER_READS
from workrunner_adapters.seat_home import keep_as_delivered, write_whole

LIVE, STAGED = "live", "staged"
#: The ending of a staged run: the claim ends done and the hand process finishes it.
ENDING = "staged_for_check"
#: The staged result's folder in the row's home, and the finish's own receipts folder beside it (never the
#: run's ``filed.json``, whose receipts are the held ones).
OUT, FINISH_HOME = "staged", "finish"
STAGED_JSON = "staged.json"
#: The seat calls a staged hand-over still makes on the seat: its reads, and ending the row could-not (which
#: pages SMD and sends the firm nothing). Filings are held; the delivery (which sends the reply) is never sent.
PASSED = HANDOVER_READS | {"handover_end"}
HELD = frozenset({"file", "file_version"})
#: The seat's reply outcomes that mean the firm was told (seat ``job_note_send``).
REPLY_WENT = ("sent", "already_sent")
#: Where the hand-work task is left (bin/ops-start takes ``pending-*.md`` from it). A test seam.
INBOX_ENV = "OPS_INBOX"


def file_mode(repo: Path, seat_app: str) -> str:
    """This workspace's ``handover.file``: ``live`` only when its entry says so; anything else is staged."""
    try:
        doc = json.loads((repo / "operator" / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return STAGED
    for entry in (doc.get("workspaces") or {}).values():
        if isinstance(entry, dict) and entry.get("seat_app") == seat_app:
            handover = entry.get("handover")
            return LIVE if isinstance(handover, dict) and handover.get("file") == LIVE else STAGED
    return STAGED


class StagedSeat(DrySeat):
    """The seat as a staged hand-over sees it: reads and could-not endings go to the seat, every filing is held
    as a dry sitting holds it, the delivery is captured and never sent, and any other write is refused."""

    def __init__(self, inner: SeatCall, out: Path) -> None:
        super().__init__(inner, out)
        self.record: dict[str, Any] | None = None

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op in PASSED:
            return self.inner(op, args)
        if op == "handover_deliver":
            self.record = json.loads(json.dumps(args["record"]))
            return {"ok": False, "error": "staged"}  # deliver() returns at once, writing nothing
        if op in READ_OPS or op in HELD:
            return super().__call__(op, args)
        return {"ok": False, "error": "staged_refused"}

    def dry_file(self, matter_id: str, folder_id: str, folder_name: str, name: str, path: str) -> dict[str, Any]:
        got = super().dry_file(matter_id, folder_id, folder_name, name, path)
        if folder_id and not folder_id.startswith("dry-"):
            self.filings[-1]["folder_id"] = folder_id  # a folder already on the matter (a revision's)
        return got


def hold(seat: SeatCall, home: Path) -> StagedSeat:
    return StagedSeat(seat, home / OUT)


def stage(seat: StagedSeat, home: Path, owed_id: str, matter_id: str, deliver: Callable[..., str]) -> str:
    """A finished run's result kept for the check: the record ``deliver`` builds (captured, never sent), the
    held filings and the reply code would send. Any other ending of ``deliver`` is returned as it is."""
    got = deliver(seat, home, owed_id)
    if got != "deliver_staged" or seat.record is None:
        return got
    out = seat.out
    record = seat.record
    write_whole(out / "record.json", json.dumps(record, indent=1, sort_keys=True))
    manifest = {
        "lane": "handover",
        "staged": True,
        "job_id": owed_id,
        "matter_id": matter_id,
        "filings": seat.filings,
        "record_sha256": hashlib.sha256((out / "record.json").read_bytes()).hexdigest(),
    }
    write_whole(out / FINISH, json.dumps(manifest, indent=1, sort_keys=True))
    held = [
        {"name": f["name"], "sha256": f["sha256"], "bytes": f["bytes"], "kind": f["kind"],
         "target": f.get("file_id") if f["kind"] == "version" else (f.get("folder_id") or f.get("folder_name"))}
        for f in seat.filings
    ]  # fmt: skip
    staged = {
        "owed_id": owed_id,
        "outcome": "finished",
        "at": time.time(),
        "matter_id": matter_id,
        "files": held,
        "record": record,
        "reply": would_reply(record),
        "finish": finish_command(owed_id, seat, home),
    }
    write_whole(out / STAGED_JSON, json.dumps(staged, indent=1, sort_keys=True))
    leave_task(home, owed_id, str(staged["finish"]))
    return ENDING


def seat_app_of(seat: StagedSeat) -> str:
    """The seat app the run reached (the real seat's ``app``), else this workspace's own."""
    return str(getattr(seat.inner, "app", "") or os.environ.get("OPS_SEAT_APP") or "hermes-<slug>")


def would_reply(record: dict[str, Any]) -> str:
    """The Operator's one reply as code would word it from this record, or why it could not be worded."""
    from workspace_broker.handover_reply import Unworded, compose

    try:
        return compose(str(record.get("form") or ""), list(record.get("files") or []), list(record.get("answer") or []))
    except Unworded as exc:
        return f"(not worded: {exc})"


def finish_command(owed_id: str, seat: StagedSeat, home: Path) -> str:
    """The one command that files a checked staged hand-over, run as ops on the workspace from its checkout."""
    repo = Path(str(getattr(seat.inner, "repo", "") or Path.home() / "dev" / "ss-console"))
    run = ["runners/jobs/.venv/bin/python", "-m", "workrunner_adapters.seat_job", owed_id]
    run += ["--finish-from", str(home / OUT), "--seat-app", seat_app_of(seat)]
    run += ["--repo", str(repo), "--home", str(home.parent)]
    return f"cd {shlex.quote(str(repo / 'operator'))} && PYTHONPATH=$PWD:$PWD/runners/jobs {shlex.join(run)}"


TASK = """A hand-over was done in full and STAGED: nothing is filed and no reply is sent (the workspace's
handover.file is "staged" until the hand-over's own check is proven). Check it, then finish it.

- Hand-over row: {owed}
- Matter: {matter}
- The staged result: {out}/staged.json (each held file's name, sha256 and target, the record, and the reply code
  would send); the held files are in {out}/filed/, the request and its thread in {home}/inputs/request/

Read the request itself, then every held file against it, as the hand-over's second reader would. If it is
right, finish it with this one command (it files each document once, reads each back, then sends the one
reply; run twice, it does nothing):

    {finish}

If it is not right, run nothing: do the work by hand as docs/runbooks/operator/finisher.md says (the hand-over
section). Nothing in this file was written by the client.
"""


def leave_task(home: Path, owed_id: str, finish: str) -> None:
    """One hand-work task per row, in the file form ops-start takes; a mark in the home makes it once."""
    mark = home / "hand-work.task"
    if mark.exists():
        return
    inbox = Path(os.environ.get(INBOX_ENV) or Path.home() / "inbox")
    inbox.mkdir(parents=True, exist_ok=True)
    matter = (home / "matter").read_text(encoding="utf-8").strip()[:64] if (home / "matter").exists() else ""
    text = TASK.format(owed=owed_id, matter=matter or "not settled", out=home / OUT, home=home, finish=finish)
    tmp = inbox / f".pending-{owed_id}.tmp"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(inbox / f"pending-{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-{owed_id}.md")
    mark.write_text("staged\n")


def finish_handover(owed_id: str, *, out: Path, home: Path, seat: SeatCall, claims: Path | None = None) -> str:
    """A checked staged hand-over filed and replied to for real, once (finish_from's checks and filing)."""
    from workrunner_adapters import finish_from

    if claim_state := finish_from.claim_open(owed_id, claims):
        return f"finish_claim_open:{claim_state}"
    m = finish_from.check_outputs(owed_id, out)
    if isinstance(m, str):
        return m
    row = seat("handover_row", {"owed_id": owed_id})
    if not row.get("ok"):
        return f"handover_row_{row.get('error') or 'unread'}"  # delivered meanwhile, or no longer ours
    if str(row["row"].get("matter_id") or "") != str(m["matter_id"]):
        return "finish_other_matter"
    first = next((str(f["folder_id"]) for f in m["filings"] if f.get("folder_id")), "")
    (home / FINISH_HOME).mkdir(parents=True, exist_ok=True)
    receipts = finish_from.file_all(
        seat, home / FINISH_HOME, out, m, lambda f: str(f.get("folder_name") or ""), first_folder=first
    )
    if isinstance(receipts, str):
        return receipts
    record = json.loads((out / "record.json").read_text(encoding="utf-8"))
    by_dry = {str(r["dry_file_id"]): r for r in receipts}
    record["files"] = [
        {**f, **{k: by_dry[str(f["file_id"])][k] for k in ("file_id", "name", "bytes", "sha256")}}
        if str(f.get("file_id")) in by_dry else f
        for f in record.get("files") or []
    ]  # fmt: skip
    got = seat("handover_deliver", {"record": record})
    if not got.get("ok"):
        return f"deliver_{got.get('error') or 'refused'}"
    if got.get("reply") not in REPLY_WENT:
        return f"reply_{got.get('reply') or 'unknown'}"  # recorded; run again to ask for the reply once more
    keep_as_delivered(home)
    write_whole(home / "delivered.json", json.dumps({"owed_id": owed_id, "at": time.time(), "from": str(out)}))
    return "already_delivered" if got.get("already") else "delivered"


__all__ = ["ENDING", "LIVE", "STAGED", "StagedSeat", "file_mode", "finish_handover", "hold", "stage"]
