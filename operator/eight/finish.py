"""The finished work saved once and replied to once, by today's finish (handover_from_worker ``stage_result``, then
finish_from ``finish``), which is safe to ask again after a kill. ``ready_to_save`` stands where result_check's rules
do today: it strips hidden data, leaves out a file the matter already holds, and keeps one of its stops, a full Social
Security number in a Word file. It judges nothing else."""

from __future__ import annotations

import contextlib
import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from records_contract import file_marks

from workrunner_adapters import (
    finish_from,
    handover_finish,
    handover_from_worker,
    handover_staged,
    matter_copies,
    result_check,
)
from workrunner_adapters import row_tools, still_ours
from workrunner_adapters.seat_calls import SeatCall

from eight.record import Record

#: The client wrote after the thread was last read, and nothing is saved yet.
NEW_EMAIL = "new_email_from_the_client"
DONE = ("delivered", "already_delivered")
#: The seat is not reachable now, or a filing is still on its way (bin/ops-monitor ``unreached``), or the reply is not
#: out yet: asked again, nothing is saved or sent twice.
NOT_YET = ("seat_unreachable", "seat_error", "seat_draining", "connection_", "broken_pipe_error", "timeout_expired",
           "timeout_error", "finish_held_by_person", "finish_stage_running", "stage_busy", "finish_seat_older",
           "finish_upload_pending", "finish_folders_pending", "matter_unread", "mailbox_unread", "no_mailbox",
           "seat_turn_open", "row_unread", "answered_unread")  # fmt: skip


def not_yet(code: str) -> bool:
    return code.startswith("reply_") or any(c in code for c in NOT_YET)


def ready_to_save(home: Path, row: dict[str, Any], result: dict[str, Any], *, pack: str, owed: str,
                  seat: SeatCall) -> result_check.Checked:  # fmt: skip
    """result_check ``run``'s place in the staging: the files named, stripped and held, and check.json written."""
    raw, found = result_check.resolve(home, row, result, result_check.prepared(home), owed)
    if raw and not row.get("matter_id"):
        found.append({"code": "no_matter_set"})
    files = []
    for f in raw:
        data = file_marks.scrub(f.data) if file_marks.is_office(f.name) else f.data
        if file_marks.is_office(f.name) and file_marks.left_after_scrub(data):
            found.append({"code": file_marks.CODE, "file": f.name})
        files.append(result_check.File(f.src, data, f.name, f.folder, f.file_id, f.base_sha256, f.base))
    texts = result_check.exhibit_check.Texts()
    hits = [f for f in files if result_check._SSN.search(result_check._plain(f, texts))]  # as today: only Word refused
    found += [{"code": "ssn_in_file", "file": f.name} for f in hits if result_check.word(f.name)]
    files, copied, notes, carried = matter_copies.keep(raw, files, matter_copies.on_seat(seat, row, home))
    held = {c["file"] for c in copied if c["code"] == matter_copies.COPY}  # on the matter once already: not again
    if held and len(held) < len(files):
        files, copied = [f for f in files if f.name not in held], [c for c in copied if c["file"] not in held]
    notes += [{"code": "ssn_in_file", "file": f.name} for f in hits if not result_check.word(f.name)]
    done = result_check._written(home, found + copied, notes, files, [])
    done.carried = carried
    return done


def read_now(rec: Record, seat: SeatCall) -> str:
    """The conversation laid out as it is now, which is what row_tools ``read_since`` goes by; ``ok`` once no email in
    it is newer. What the verb prints is the client's words, so it is kept out of the log."""
    row = still_ours.read(seat, rec.row)
    if isinstance(row, str):
        return row
    with contextlib.redirect_stdout(io.StringIO()):
        row_tools.thread(seat, rec.home, row)
    new = row_tools.new_mail(seat, row, row_tools.read_since(rec.home, row), rec.home)
    return "ok" if new == 0 else "mailbox_unread"


def replied_since(rec: Record) -> bool:
    """Today's finish found a reply sent since the claim: its mark, since asked again after a kill it says so no more."""
    mark = rec.home / handover_finish.REQUEUED
    return mark.exists() and mark.read_text(encoding="utf-8").strip() == handover_finish.LAID


def finish(rec: Record, seat: SeatCall, held: Callable[[], bool]) -> str:
    """One try; the ending's code."""
    try:
        result = json.loads((rec.work / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "result_unreadable"
    end = handover_from_worker.stage_result(seat, rec.home, rec.row, result, check=ready_to_save)
    if end not in (handover_staged.ENDING, "finish_begun"):
        return end
    if not (rec.home / handover_staged.FINISH_HOME).exists():
        row = still_ours.read(seat, rec.row)
        if isinstance(row, str):
            return row
        new = row_tools.new_mail(seat, row, row_tools.read_since(rec.home, row), rec.home)
        if new:
            return f"seat_error_{new}" if isinstance(new, str) else NEW_EMAIL
    end = finish_from.finish(
        rec.row, out=rec.home / handover_staged.OUT, home_root=rec.home.parent, seat=seat, held=held
    )
    return "delivered" if end.startswith("delivered") else end
