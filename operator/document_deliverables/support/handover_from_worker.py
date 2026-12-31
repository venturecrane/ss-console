"""A worker's finished files, checked by code and laid out as a staged hand-over for the one finish
(handover_staged.py, its ``StagedSeat`` and ``stage``). bin/ops-monitor calls it on the
lead's result.

    python -m document_deliverables.support.handover_from_worker <row id> <result.json> --seat-app hermes-<slug>
        --repo <checkout> [--home ~/workrunner] [--pack law_ca]

CHECK FIRST (result_check.py): before anything is held, code's checks run on the result and write
``<home>/check.json``. A result that fails holds nothing, leaves no ``staged/``, prints
``STAGED <row> check_failed`` and exits nonzero; the monitor sends the worker back with check.json's path. One whose
every finding is ``facts_not_verified`` (the independent read could not be had) ends ``verify_unavailable`` instead:
nothing held, the lead not sent back, the monitor tries again next tick.
What is held is the check's own bytes (the filing scrub's), never the worker's raw files. ``stage_result`` is
the only way ``staged/`` is made, so a staged result proves the check passed.

``result.json``: ``{"form": "new_document" | "revision" | "answer", "files": [{"path", "name"?, "folder_name"?,
"file_id"?}], "answer": [...], "claims": [...], "bills"?: [...], "rows"?: [...], "message"?: "<the reply the lead
wrote>"}`` (result_check.py says what each is). Each file keeps the lead's name, type and folder; a revision's base
is the live file by the id the lead names, its sha256 read by code (result_check ``resolve``). Prints
``STAGED <row> <ending>``: ``staged_for_check`` is ready for the finish command it wrote into ``staged.json``.

AFTER A NEW EMAIL (the finish filed, then found a new firm email before the reply: handover_finish ``AWAITING``),
a result is the lead's new reply only (:func:`restage_message`): no files, nothing filed again, the reply read for
asks as every reply is (:func:`reply_read`).

AFTER A FILING CUT SHORT (the finish could not prove one filing landed: finish_from ``CUT_MARK``), a result is
checked and staged afresh against the matter as it is now (matter_copies.py): each file the cut-short finish did
file is carried, named in the record by its real id and never filed again; a file the matter holds is refused with
where it sits; the same files as the cut-short staging are refused. Once it passes, the old finish is set aside
(``finish-cut-<n>``, its receipts kept) and the new staging's finish files only the rest.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from document_deliverables.support import (
    finish_from,
    handover_finish,
    handover_staged,
    lead_says,
    matter_copies,
    result_check,
)
from document_deliverables.support.handover_finish import STAGE_LOCK  # the finish's own name for the lock, one home
from document_deliverables.support.lead_seat import MESSAGE
from document_deliverables.support.seat_calls import SeatCall
from document_deliverables.support.seat_home import write_whole


CHECK_FAILED = "check_failed"
#: Every refusal is that the independent read could not be had (result_verify.py): nothing is held and the lead is
#: not sent back, since nothing in the document is wrong; bin/ops-monitor tries again on its next tick.
VERIFY_UNREAD = "facts_not_verified"
VERIFY_UNAVAILABLE = "verify_unavailable"
#: Whether the matter already holds a new file could not be read (matter_copies ``UNREAD``): nothing held, the lead
#: not resumed, checked again next tick (bin/ops-monitor ``unreached``) up to verify_wait ``WAIT_S`` from the first,
#: then filed as new with a note (matter_copies ``IDENTITY_UNPROVEN``).
MATTER_UNREAD = "matter_unread"
#: The refusals that say only that a read could not be had: the facts, or the reply (reply_question ``NOT_READ``).
UNREAD = (VERIFY_UNREAD, "reply_not_read")


#: The request holds more than one task, each with a matter of its own: its files are saved with hand_finish.py. An
#: answer, which files nothing, is taken: the way out of a save that stopped for good with part of it saved.
SEVERAL = "request_holds_tasks_use_hand_finish"


def refusal(checked: result_check.Checked) -> str:
    """The ending of a check that did not pass, "" for one that did."""
    if checked.ok:
        return ""
    codes = {str(f.get("code")) for f in checked.findings}
    if codes <= set(UNREAD):
        return VERIFY_UNAVAILABLE
    return MATTER_UNREAD if codes <= {*UNREAD, matter_copies.UNREAD} else CHECK_FAILED


def _refusals(home: Path) -> list[dict[str, Any]]:
    """What the last check refused, as check.json has it; none when it passed, or does not read."""
    try:
        return json.loads((home / result_check.CHECK_JSON).read_text(encoding="utf-8"))["findings"]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def refused(home: Path) -> str:
    """The codes of what the last check refused, for SMD's line: codes alone, no file's name and no client's words."""
    codes = sorted({str(f["code"]) for f in _refusals(home)})
    return f" The save refused: {', '.join(codes)}." if codes else ""


def nothing_made(work: Path) -> bool:
    """Whether the Worker's hand-back is a document's with no document in it: work it could not make."""
    try:
        result = json.loads((work / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False  # none, or half of one: the save says so
    return isinstance(result, dict) and result.get("form") != "answer" and not result.get("files")


def sent_back(home: Path, end: str) -> str:
    """What the check refused, for the Worker to fix: one line a finding, its code
    and its own words. "", so SMD's, when ``end`` is not :data:`CHECK_FAILED`, when any finding is not the Worker's to
    fix, when check.json does not read, or once a filing was cut short (:data:`RESTAGE`, matter_copies ``UNCHANGED``):
    some of it may be saved, so "not saved" may be untrue."""
    found = _refusals(home) if end == CHECK_FAILED and not (home / RESTAGE).exists() else []
    if any(f.get("fixable") is False or f["code"] in (matter_copies.UNCHANGED, *matter_copies.CUT_ENDS) for f in found):
        return ""
    return "\n".join(
        f"WRONG: not saved, {f['code']} {f.get('file') or ''}: {lead_says.said(f)['say']}".replace(" :", ":")
        for f in found
    )


def stage_result(
    seat: SeatCall, home: Path, owed_id: str, result: dict[str, Any], pack: str = "law_ca",
    check: Callable[..., result_check.Checked] | None = None,
) -> str:  # fmt: skip
    """Check the result (result_check), then hold each checked file through a staged seat and ``stage`` it: the
    record and manifest the finish reads. A result staged again (the worker sent back) replaces the last one,
    until the finish has begun. A result that fails the check holds nothing and ends ``check_failed``.

    All of it under the row's stage lock (``<home>/.stage.lock``, handover_finish ``STAGE_LOCK``), which the finish
    takes too, with the finish re-tested once the lock is held: a stage and a finish never interleave. Any error
    leaves check.json failed (``check_crashed``) and nothing staged. ``check``: what stands in result_check ``run``'s
    place; none given, it is that check."""
    home.mkdir(parents=True, exist_ok=True)
    with open(home / STAGE_LOCK, "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return "stage_busy"
        done = False
        try:
            end = _stage_locked(seat, home, owed_id, result, pack, check)
            done = True
            return end
        finally:
            if not done:
                shutil.rmtree(home / handover_staged.OUT, ignore_errors=True)
                result_check.crashed(home)
            fcntl.flock(lock, fcntl.LOCK_UN)


def _stage_locked(
    seat: SeatCall, home: Path, owed_id: str, result: dict[str, Any], pack: str,
    check: Callable[..., result_check.Checked] | None = None,
) -> str:  # fmt: skip
    finish = home / handover_staged.FINISH_HOME
    cut = cut_short(home)
    if finish.exists() and not nothing_reached(finish) and (cut is None or finish_from.cut_mark(finish) is None):
        return restage_message(home, result)
    if cut is None:
        shutil.rmtree(finish, ignore_errors=True)  # a finish that filed and sent nothing
    shutil.rmtree(home / handover_staged.OUT, ignore_errors=True)
    shutil.rmtree(home / result_check.CHECKED, ignore_errors=True)
    (home / "hand-work.task").touch()  # the lead holds this row: bin/ops-workrunner-run leaves no task for it again
    row = seat("handover_row", {"owed_id": owed_id})  # a read: the staged seat passes it through as it is
    if not row.get("ok"):
        return f"handover_row_{row.get('error') or 'unread'}"
    if result.get("files") and len((row["row"].get("envelope") or {}).get("tasks") or []) > 1:
        return SEVERAL  # before anything is held: this route files every document on the row's one matter
    checked = (check or result_check.run)(home, row["row"], result, pack=pack, owed=owed_id, seat=seat)
    if cut is not None and any(f.get("code") == matter_copies.UNCHANGED for f in checked.findings):
        write_whole(home / RESTAGE, json.dumps({**cut, "again": True}, indent=1, sort_keys=True))  # the next is SMD's
    if no := refusal(checked):
        return no
    if cut is not None and finish.exists():  # passed: the cut-short finish set aside, its receipts kept
        finish.rename(home / f"{handover_staged.FINISH_HOME}-cut-{time.time_ns()}")
    result = {**result, "files": checked.files}  # code's names and the checked bytes, never the worker's
    held = handover_staged.hold(seat, home)
    matter = str(row["row"].get("matter_id") or "")

    def deliver(s: SeatCall, _home: Path, _owed: str) -> str:
        files = []
        for f in result.get("files") or []:
            if f.get("file_id"):
                args = {"matter_id": matter, "file_id": f["file_id"], "base_sha256": f["base_sha256"]}
                got = s("file_version", {**args, "path": f["path"]})
            else:
                args = {"matter_id": matter, "folder_id": "", "folder_name": f["folder_name"], "name": f["name"]}
                got = s("file", {**args, "path": f["path"]})
            keys = ("file_id", "name", "bytes", "sha256")
            files.append({k: got[k] for k in keys} | ({"revises": f["file_id"]} if f.get("file_id") else {}))
        files += [dict(r) for r in checked.carried]  # filed by the finish cut short: named, never filed again
        record = {"owed_id": owed_id, "form": result["form"], "files": files, "answer": result.get("answer") or []}
        if str(result.get(MESSAGE) or "").strip():  # the lead's own reply; with none the seat sends its sentence
            record[MESSAGE] = str(result[MESSAGE])
        from document_deliverables.support import handover_job

        chron = handover_job.chronology_record(home, row["row"], filed=bool(files))  # the seat's page allowance
        if isinstance(chron, str):
            return f"not_staged:chronology:{chron}"
        record |= chron
        got = s("handover_deliver", {"record": record})
        return f"deliver_{got.get('error')}"

    def could_not(_s: SeatCall, _home: Path, _owed: str, code: str, why: str) -> str:
        return f"not_staged:{code}:{why}"  # nothing ended on the seat: the agent leaves the row for a person

    return handover_staged.stage(held, home, owed_id, matter, deliver, could_not)


#: In the row's home: what a filing cut short left (:func:`cut_short`), kept until a later finish delivers.
RESTAGE = "restage.json"


def cut_short(home: Path) -> dict[str, Any] | None:
    """What a finish cut short left, for the next staging (matter_copies ``Against``): ``carried``, each file it
    filed by its sha256 (a receipt), ``staged``, the sorted sha256s of every file of its staging, and ``name``, the
    file it could not prove. Read from the finish and its staging while the cut mark stands, then kept in the row's
    home; None when no finish was cut short, or neither its staging nor that keep can be read (the finish is then
    left as it is)."""
    finish, out = home / handover_staged.FINISH_HOME, home / handover_staged.OUT
    mark, prior = finish_from.cut_mark(finish), _kept(home)
    if mark is None:
        settled = not finish.exists() or nothing_reached(finish)  # set aside, or a later finish that filed nothing
        return prior if settled else None
    try:
        m = json.loads((out / handover_staged.FINISH).read_text(encoding="utf-8"))
        record = json.loads((out / "record.json").read_text(encoding="utf-8"))
        receipts = json.loads((finish / finish_from.FINISH_FILED).read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        return prior  # its staging is gone once a later result was checked: what was read from it then
    held = {str(f["dry_file_id"]) for f in m["filings"]}
    carried = {str(f["sha256"]): f for f in record.get("files") or [] if str(f.get("file_id")) not in held}
    for n, f in enumerate(m["filings"]):
        if (r := receipts.get(str(n))) and not r.get("in_flight"):
            keys = ("file_id", "name", "bytes", "sha256")
            carried[str(r["sha256"])] = {k: r.get(k) for k in keys} | (
                {"revises": f["file_id"]} if f["kind"] == "version" else {}
            )
    staged = sorted({*(str(f["sha256"]) for f in m["filings"]), *carried})
    again = bool(prior and prior.get("staged") == staged and prior.get("again"))  # refused unchanged once already
    cut = {"carried": carried, "staged": staged, "name": str(mark.get("name") or ""), "again": again}
    write_whole(home / RESTAGE, json.dumps(cut, indent=1, sort_keys=True))
    return cut


def _kept(home: Path) -> dict[str, Any] | None:
    try:
        got = json.loads((home / RESTAGE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def nothing_reached(finish: Path) -> bool:
    """A finish whose every filing ended before anything reached the matter, and that sent nothing: its folder
    holds only a filing record with no entry left in it (``finish_from.file_all`` drops each one the seat refused
    unsent). A newer result from the lead is then staged in its place: one filing refused before sending must
    never pin the old work (2026-12-18, a revision redone for two later emails was held to the staging before
    them). The folder lookup's own records (matter_folders ``CHOSEN``, ``UNREAD_AT``) file nothing. Anything else
    there, or a record that cannot be read, is a finish that may have begun."""
    from document_deliverables.support.finish_from import FINISH_FILED
    from document_deliverables.support.matter_folders import CHOSEN, UNREAD_AT

    for p in finish.iterdir():
        if p.name in (CHOSEN, UNREAD_AT):
            continue
        if p.name != FINISH_FILED:
            return False
        try:
            if json.loads(p.read_text(encoding="utf-8") or "{}"):
                return False
        except (OSError, ValueError):
            return False
    return True


#: A message restaged after a new email may carry no files: those are filed once already, and new work for the new
#: email is staged on its own row.
FILED_ALREADY = "filed_already_send_message_only"


def restage_message(home: Path, result: dict[str, Any]) -> str:
    """After the finish filed and found a new firm email (handover_finish ``AWAITING``): the lead's new reply kept
    as ``<home>/message.json`` for the finish to send, checked as every reply is (result_check
    ``message_findings``, against the names really filed). Without that mark the finish has begun: nothing taken."""
    from document_deliverables.support.finish_from import FINISH_FILED

    finish = home / handover_staged.FINISH_HOME
    if not (finish / handover_finish.AWAITING).exists():
        return "finish_begun"
    if result.get("files"):
        return FILED_ALREADY
    try:
        receipts = json.loads((finish / FINISH_FILED).read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        receipts = {}
    names = [str(r.get("name") or "") for r in receipts.values() if isinstance(r, dict)]
    said = str(result.get(MESSAGE) or "")
    found = result_check.message_findings(said, names)
    if found:
        return found[0]["code"]
    if asked := reply_read(home, result):
        return asked
    record = {MESSAGE: said, "at": time.time()}
    write_whole(home / handover_finish.MESSAGE_JSON, json.dumps(record, indent=1))
    return handover_staged.ENDING


def reply_read(home: Path, result: dict[str, Any]) -> str:
    """ "" when the restaged reply was read and asks nothing (reply_question.py); else ``reply_asks`` or, past the
    row's bound, ``reply_asks_bound``, or ``reply_not_reread`` (unread where one asked before; its sentences in the quote file, check_bound ``QUOTES``), or
    :data:`VERIFY_UNAVAILABLE` (not read now: tried again next tick; once the check is set aside, "" and it is sent
    unread, recorded in reply_question ``RECORD``). The same read as a check's, of the reply alone: check.json, which
    the finish holds its filings to, is not touched."""
    from document_deliverables.support import reply_question, verify_gate
    from document_deliverables.support.result_cites import Saved

    if not reply_question.pending(home, result):
        return ""  # the checking agent is off, or this very text was read clean already
    saved = Saved(home, result_check.prepared(home))
    (found, notes, _skipped), _n = verify_gate.read(home, {}, result, [], saved, {}, {}, False)
    codes = {f.get("code") for f in found} & {reply_question.BOUND, reply_question.CLOSED, reply_question.ASKS}
    codes = codes or {f.get("code") for f in reply_question.unread(home, {}, result, notes)[0]}
    for code in (reply_question.BOUND, reply_question.CLOSED, reply_question.ASKS):
        if code in codes:
            return code  # its sentences are lines of the quote file
    return VERIFY_UNAVAILABLE if codes else ""


def main(argv: list[str] | None = None) -> int:
    from document_deliverables.support.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.handover_from_worker")
    ap.add_argument("owed_id")
    ap.add_argument("result")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", default=str(Path.home() / "workrunner"))
    ap.add_argument("--pack", default="law_ca")
    a = ap.parse_args(argv)
    home = Path(a.home) / a.owed_id
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=home / "readback")
    end = stage_result(seat, home, a.owed_id, json.loads(Path(a.result).read_text(encoding="utf-8")), a.pack)
    print(f"STAGED {a.owed_id} {end}")
    return 0 if end == handover_staged.ENDING else 1


if __name__ == "__main__":
    raise SystemExit(main())
