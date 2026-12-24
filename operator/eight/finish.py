"""The finished work saved once and replied to once, by today's finish (handover_from_worker ``stage_result``, then
finish_from ``finish``), which is safe to ask again after a kill. ``ready_to_save`` stands in result_check's place: it
strips hidden data, leaves out a file the matter holds, and keeps two stops, a full SSN and result_bar's accuracy.

:class:`Route` is the rest of what the Coordinator asks of the seat, the money and the firm's own programs where
``monitor.eight`` is ``true``. standalone.py answers the same from ``plumbing``, and saves and replies here."""

from __future__ import annotations

import contextlib
import io
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from records_contract import file_marks, first_copy

from workrunner_adapters import finish_from, handover_finish, handover_from_worker, handover_job, handover_staged
from workrunner_adapters import lead_spend, prepare_reads, row_recipe, side_run
from workrunner_adapters import (
    matter_copies,
    result_bar,
    result_check,
    result_preferences,
    revision_base,
    row_tools,
    still_ours,
)
from workrunner_adapters.dry_sitting import FINISH
from workrunner_adapters.seat_calls import RealSeat, SeatCall

from eight.record import Record

#: The client wrote after the thread was last read, and nothing is saved yet.
NEW_EMAIL = "new_email_from_the_client"
DONE = ("delivered", "already_delivered")
#: The seat out of reach, a filing still on its way, or the reply not out yet: asked again, nothing is done twice.
NOT_YET = ("seat_unreachable", "seat_error", "seat_draining", "connection_", "broken_pipe_error", "timeout_expired",
           "timeout_error", "finish_held_by_person", "finish_stage_running", "stage_busy", "finish_seat_older",
           "finish_upload_pending", "finish_folders_pending", "matter_unread", "mailbox_unread", "no_mailbox",
           "seat_turn_open", "row_unread", "answered_unread")  # fmt: skip
#: The seat's word that the client changed a file after it was fetched, nothing saved.
CHANGED = ("revise_delivered_changed", "file_delivered_file_changed")
FETCH_AGAIN = (
    "WRONG: not saved: the client has changed a document you made a new version of. `fetch` each document you revise "
    "again, make your changes in the new copy, and hand that back. Keep every change of theirs."
)


def not_yet(code: str) -> bool:
    return code.startswith("reply_") or any(c in code for c in NOT_YET)


def ready_to_save(home: Path, row: dict[str, Any], result: dict[str, Any], *, pack: str, owed: str,
                  seat: SeatCall) -> result_check.Checked:  # fmt: skip
    """result_check ``run``'s place in the staging: the files named, stripped and held, and check.json written."""
    prep = result_check.prepared(home)
    raw, found = result_check.resolve(home, row, result, prep, owed)
    revision_base.start_over(home, result, result_check._live(home, row, prep), found)
    if raw and not row.get("matter_id"):
        found.append({"code": "no_case_set_it_first_with_row_tools_matter"})
    files = []
    for f in raw:
        data = file_marks.scrub(f.data) if file_marks.is_office(f.name) else f.data
        if file_marks.is_office(f.name) and file_marks.left_after_scrub(data):
            found.append({"code": file_marks.CODE, "file": f.name})
        files.append(result_check.File(f.src, data, f.name, f.folder, f.file_id, f.base_sha256, f.base))
    texts = result_check.exhibit_check.Texts()
    hits = [f for f in files if result_check._SSN.search(result_check._plain(f, texts))]  # as today: only Word refused
    found += [{"code": "ssn_in_file", "file": f.name} for f in hits if result_check.word(f.name)]
    found += result_check.message_findings(str(result.get("message") or ""), [])  # its Social Security numbers alone
    barred, unbarred, _bases, _skipped = result_bar.check(home, row, result, files)  # one filed already counts too
    files, copied, notes, carried = matter_copies.keep(raw, files, matter_copies.on_seat(seat, row, home))
    held = {c["file"] for c in copied if c["code"] == matter_copies.COPY}  # on the matter once already: not again
    if held and len(held) < len(files):
        files = [f for f in files if f.name not in held]
        copied, barred = ([c for c in found_on if c.get("file") not in held] for found_on in (copied, barred))
    notes += [{"code": "ssn_in_file", "file": f.name} for f in hits if not result_check.word(f.name)]
    notes += result_preferences.checked(home, result)  # kept for after the delivery; never refuses
    done = result_check._written(home, found + copied + barred, notes + unbarred, files, [])
    done.carried = carried
    return done


def read_now(rec: Record, seat: SeatCall) -> str:
    """The conversation laid out as it is now; ``ok`` once no email is newer. Its words are kept out of the log."""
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
    out = rec.home / handover_staged.OUT
    end = finish_from.finish(rec.row, out=out, home_root=rec.home.parent, seat=seat, held=held)
    return "delivered" if end.startswith("delivered") else end


class Route:
    TOOLS = """
You run from the checkout {repo}. The request is laid out in {home}/inputs/ (the conversation in inputs/request/).
Your reach into the client's file, the conversation, the Document Library and the User Profile is row_tools; its verbs
are explained at the top of {repo}/operator/workrunner_adapters/row_tools.py:
  cd {repo}/operator && PYTHONPATH=$PWD:$PWD/runners/jobs runners/jobs/.venv/bin/python -m workrunner_adapters.row_tools <verb> {row}
Start with `thread {row}`, the whole conversation as it is now. `library {row}` names the Library's kinds, and
`library {row} <kind> --for "<person>"` lays one out: the person's own papers where they have them, else the firm-wide
ones, in base/ and examples/; other people's in others/, the last resort; the User Profile beside them in rules.txt and
examples/voice.txt. `prepare {row}` reads the whole file, and `recipe` makes some kinds of document whole: the top of
row_tools.py names them. Both run on in the background. The work goes in {work}/.
Nobody resumes you. Where a tool's line says to end, to be resumed, to give an OUTCOME or READY TO FILE, or to run
`check`, do not: wait and ask the tool again, or hand back."""

    def __init__(self, rec: Record, seat: Any) -> None:
        self.rec, self.call = rec, seat

    @staticmethod
    def open_seat(rec: Record) -> Any:
        said = lambda line: print(line, file=sys.stderr)  # noqa: E731 - one word for the log, as the seat takes it
        return RealSeat(rec.place.seat_app, rec.place.repo, log=said, scratch=rec.home / "readback")

    @staticmethod
    def agent_settings(repo: Path) -> Path:
        return repo / "operator" / "ops-machine" / "finisher" / "lead-settings.json"

    def held(self) -> bool:
        return still_ours.held_by_person(self.rec.place.home, self.rec.row)

    def ours(self) -> str:
        """``ok`` while the row is open, the workspace's, and the Operator's own turn on the email is over."""
        row = still_ours.read(self.call, self.rec.row)
        if isinstance(row, str):
            return row
        if self.held():
            return "finish_held_by_person"
        return "seat_turn_open" if handover_job.seat_turn(row, self.rec.home) == "open" else "ok"

    def lay(self, step: str) -> str:
        """The conversation laid out before a Lead's ``step``: the claim did it for the first."""
        return read_now(self.rec, self.call) if self.rec.state.get("again") else "ok"

    def busy(self) -> bool:
        """Whether a run was left going that the work needs."""
        return (side_run.holder(self.rec.home) or ("",))[0] == row_recipe.KIND

    def finish(self) -> str:
        return finish(self.rec, self.call, self.held)

    def sent_back(self, code: str) -> str:
        """What the save refused, in words for the Worker; "" when it is SMD's. A document the client has changed since
        is made again, from the copy it has now."""
        back = handover_from_worker.sent_back(self.rec.home, code)
        if code in CHANGED and self._nothing_saved():
            for f in json.loads((self.rec.home / handover_staged.OUT / FINISH).read_text(encoding="utf-8"))["filings"]:
                if f["kind"] == "version":
                    first_copy.start_over(self.rec.home, f["file_id"])
        elif f"not saved, {revision_base.NOT_LIVE}" not in back:
            return back
        return "\n".join([*(line for line in back.splitlines() if revision_base.NOT_LIVE not in line), FETCH_AGAIN])

    def _nothing_saved(self) -> bool:
        done = self.rec.home / handover_staged.FINISH_HOME
        cut = (self.rec.home / handover_from_worker.RESTAGE).exists()
        return not cut and (not done.exists() or handover_from_worker.nothing_reached(done))

    def reserve(self, least: float) -> tuple[Path, float] | None:
        """Half of what is left, set aside: what today's lead spent on the request before the switch counts too."""
        left = prepare_reads.conversation_left(self.rec.home)
        return None if left < least else (prepare_reads.reserve(self.rec.home, "eight", left / 2), left / 2)

    def settle(self, out: Path, session: str, begun: str) -> None:
        cost = lead_spend.spent(lead_spend.projects_dir(), session, begun)
        if cost is not None:  # else it stays counted at all it was given
            prepare_reads.settle(out, cost)
