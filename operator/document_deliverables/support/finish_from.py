"""FINISH FROM A DRY RUN: file a checked dry sitting's work for real, without doing the work again.

    python -m document_deliverables.coordinator.seat_task <task_id> --finish-from <dry out dir> --seat-app hermes-<slug>
        --repo <checkout> [--home ~/workrunner]

A dry sitting (dry_sitting.py) of a real waiting task does all of a chronology's work and files nothing; it
leaves ``<out>/filed/``, ``<out>/record.json`` and ``<out>/dry-manifest.json``. This does only what a real
sitting does after the work is done, against the real seat, with no model call:

1. Refuses, touching nothing, unless the dry run is this task's and is intact: the manifest names this task (a
   dry run made by matter has none), the seat's envelope for the task is the same matter and request, the
   record and every file in ``filed/`` are the bytes the dry run left (size and sha256), and the matter's
   file listing is the one the dry run pulled (no file added, removed or changed since:
   ``matter_changed_since_dry_run``).
2. Takes the task on the seat (``take``), then checks the record's pages against the cycle's pages left and
   approved (over: the allowance wait, as a real sitting) and its cost against the task's cap and the month's
   budget left (over: ``cost_limit:<setting>``, held for SMD), as the seat reads them now.
3. Files each document once, in the dry run's order, the way the seat driver files (seat_calls ``file`` and
   ``file_version`` with their read-back by sha256): each filing's intent is written to the task's
   ``filed.json`` before it is sent, so a run cut short is never filed twice (a new file cut short is a
   person's to look at, never searched for by name; a new version is checked by its own file id).
4. Records the delivery with the dry run's record, its file ids, folder and exhibits replaced by the real
   ones and its cost and pages as recorded: the seat's dry run, then ``--confirm`` with its digest, a
   lost answer sent once more with the same digest. That command sends the one code-worded reply.

A second run finds the task delivered and does nothing.

A STAGED HANDED REQUEST (its manifest says ``lane: handover``; handed_staged.py) is finished by its own route
(``handover_finish.finish_handover``): the same output checks and the same filing, once, read back, then the
row's delivery on the seat, which sends the one reply.

A DOCUMENT TASK (its manifest says ``lane: drafting``) is finished only from a dry-run folder that ALREADY
EXISTS. No new one can be made: since 2026-12-27 a dry run of a document task ends ``kind_not_built:<class>``
and leaves nothing to file. An existing folder of a drafting task (a first draft or a revision) is finished
the same way through its own kind of work (``finish_document``): no take (the drafting kind's task waits queued until
its delivery stops it), its envelope from the drafting queue, a revision's documents filed as new versions of
the delivered files with the bytes the dry run read them at (the seat's compare-and-stop refuses a file the
firm changed since), and the delivery recorded by the drafting kind's own path (document_delivery.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bin.lib.seat_names import known_fields
from document_deliverables.support import task_measures
from document_deliverables.support.dry_sitting import FINISH
from document_deliverables.support import matter_folders
from document_deliverables.support.matter_copies import CUT_SHORT, UNPROVEN
from document_deliverables.seat.calls.seat_calls import SeatCall
from document_deliverables.seat.calls.seat_doorway import NOTHING_SENT
from document_deliverables.seat.calls.seat_home import keep_as_delivered, write_whole
from document_deliverables.seat.calls.seat_upload import UPLOAD_PENDING

#: A sitting's receipts (seat_doorway.py, chron_doorway.py): a finish never files over them.
FILED = "filed.json"
#: The finish's own receipts, never mixed with a sitting's: while it exists the task is the finish's
#: (seat_task ``run_task`` ends ``finish_in_progress``, and the claim's restart guard reads it).
FINISH_FILED = "finish-filed.json"
#: A new file sent from the workspace's disk records its begin here, by filing, before its PUT (seat_upload.py).
BEGUN = "finish-begun"
#: Its ending while such a file reads no bytes yet: tried again next tick (ops-supervisor ``unreached``).
UPLOAD_WAIT = "finish_upload_pending"
#: A filing the finish could not prove landed, written as the finish ends with it (``CUT_SHORT``, ``UNPROVEN``): the
#: filing's place, name, kind and sha256. While it stands, a newer staging of the row carries what did land and files
#: only the rest (handed_from_worker ``stage_result``, matter_copies.py).
CUT_MARK = "cut-short.json"
#: The workspace's claims on this workspace (bin/ops-coordinator-take ``CLAIMS``): one record per task,
#: ``<task>.json``, whose ``state`` says whether a sitting may be on the task now or next tick.
CLAIMS_ENV = "OPS_FINISHER_CLAIMS"
#: A claim that has ended: nothing runs on the task and no tick starts it again.
CLAIM_ENDED = ("done", "held")


def claim_open(task_id: str, claims: Path | None = None) -> str | None:
    """Why a finish may not file this task now: the workspace's claim on it is open (running, pending, or
    released to be started again: retry, continue, asked, waiting), so a sitting may be filing it or start
    to. None when there is no claim or it has ended (done, held). An unreadable record is open: never a
    second filer on a guess."""
    where = claims or Path(os.environ.get(CLAIMS_ENV) or Path.home() / "finisher" / "claims")
    record = where / f"{task_id}.json"
    if not record.exists():
        return None
    try:
        state = str(json.loads(record.read_text(encoding="utf-8")).get("state") or "")
    except (OSError, ValueError):
        return "unreadable"
    return None if state in CLAIM_ENDED else state or "unknown"


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def listing_key(files: list[dict[str, Any]], dated: bool = True) -> dict[str, tuple[Any, Any]]:
    """A matter's listing as compared: each file id's size and last change (``dated``: a dry run listed before
    seat_take gave the change, its every ``updated`` empty, is compared by size)."""
    return {str(f.get("id")): (f.get("size"), f.get("updated") if dated else None) for f in files}


def check_outputs(task_id: str, out: Path) -> dict[str, Any] | str:
    """The dry run's manifest when it is this task's and its outputs are as it left them; else the code."""
    if not (out / FINISH).is_file():
        return "finish_no_dry_run"  # no dry run of a waiting task reached its delivery in that folder
    m = known_fields(json.loads((out / FINISH).read_text(encoding="utf-8")))
    if m.get("replay"):
        return "finish_replay_manifest"  # a dry run marked a replay of a past request (none is made now): never filed
    if m.get("dry") and m.get("waiting_at_dry") is not True:
        return "finish_not_waiting_at_dry"  # its task was not waiting when the dry run read it: a past request
    if m.get("task_id", m.get("job_id")) != task_id:
        return "finish_other_job"
    if not (out / "record.json").is_file() or sha256_of(out / "record.json") != m.get("record_sha256"):
        return "finish_record_changed"
    for f in m["filings"]:
        kept = out / "filed" / str(f["kept"])
        if not kept.is_file() or kept.stat().st_size != f["bytes"] or sha256_of(kept) != f["sha256"]:
            return "finish_filed_changed"
    return m


def check_dry_run(seat: SeatCall, task_id: str, out: Path) -> tuple[dict[str, Any], dict[str, Any]] | str:
    """(the dry run's manifest, the seat's envelope), or the code it is refused with. Writes nothing."""
    m = check_outputs(task_id, out)
    if isinstance(m, str):
        return m
    got = seat("chron_envelope", {"task": task_id})
    if got.get("error") == "not_queued":
        # Not in the queue: only a task the workspace itself holds may go on (the take's claim check, ``finish``),
        # from the copy its task dir keeps; a task the seat's daemon claimed is refused there.
        kept = seat("kept_envelope", {"task": task_id, "envelope_op": "chron_envelope"})
        got = {**kept, "kept": True} if kept.get("ok") else got
    if not got.get("ok"):
        return f"envelope_{got.get('error')}"
    env = {**got["task"], **({"_kept": True} if got.get("kept") else {})}
    if str(env["matter"]["id"]) != m["matter_id"] or str(env.get("request_ref") or "") != m["request_ref"]:
        return "finish_other_matter"
    listed = seat("matter_listing", {"matter_id": m["matter_id"]})
    if not listed.get("ok"):
        return f"listing_{listed.get('error')}"
    dated = any(f.get("updated") for f in m["listing_at_pull"])
    if listing_key(listed["files"], dated) != listing_key(m["listing_at_pull"], dated):
        return "matter_changed_since_dry_run"  # the work read another matter than the one filed to now
    return m, env


def limits_refusal(seat: SeatCall, task_id: str, env: dict[str, Any], record: dict[str, Any]) -> str | None:
    """The allowance and dollar limits as the seat reads them now; None when the record fits them."""
    facts = seat(
        "chron_facts",
        {"task": task_id, "matter_id": str(env["matter"]["id"]), "request_ref": str(env.get("request_ref") or ""),
         "cap_usd": env.get("cap_usd")},
    )  # fmt: skip
    if not facts.get("ok"):
        return f"facts_{facts.get('error')}"
    approved = seat("chron_approved", {"task": task_id})
    if not approved.get("ok"):
        return f"approved_{approved.get('error')}"
    limits, extra = facts["limits"], int(approved["approved_pages"])
    pages = sum(len(r["pages"]) for r in record.get("read") or [])
    left = int(limits["pages_left"])
    if pages > max(left, 0) + extra and limits.get("overage") == "proceed":
        # The firm's standing setting: the pages past the allowance approved on the seat, never a wait.
        need = pages - max(left, 0)
        got = seat("chron_approve_standing", {"task": task_id, "need": need, "pages": pages, "left": max(left, 0)})
        again = seat("chron_approved", {"task": task_id}) if got.get("ok") else {}
        extra = int(again["approved_pages"]) if again.get("ok") else extra
    if pages > max(left, 0) + extra:
        over = pages - max(left, 0) - extra
        seat("chron_hold_allowance", {"task": task_id, "pages": pages, "left": max(left, 0), "over": over})
        return f"waiting_allowance:{pages}_pages,{left}_left,{extra}_approved"
    stood = task_measures.chronology_limits(limits)
    task_measures.report(seat, "medchron", task_id, limits=stood, measures={"pages": pages})
    if limits.get("overage") == "proceed":
        return None  # the seat's limits.mode: proceed: the finish files; the read derives what it passed
    cents = int(record.get("cents") or 0)
    if cents > stood["cap_cents"]:
        return "cost_limit:per_job_cap"
    if cents > stood["budget_cents"] - stood["month_cents_used"]:
        return "cost_limit:monthly_budget"
    return None


def folder_today(f: dict[str, Any], clients: list[str], names: dict[str, Any]) -> str:
    """The folder a new file goes in, named as the firm names it today (the dry run's name carried its day)."""
    template = str(names.get("folder") or "MEDICAL CHRONOLOGY - {CLIENT} {MM-DD-YY}")
    client = next((c for c in clients if c in str(f.get("folder_name") or "")), "")
    if not client:
        return str(f.get("folder_name") or "")
    return template.replace("{CLIENT}", client).replace("{MM-DD-YY}", time.strftime("%m-%d-%y"))


def file_all(
    seat: SeatCall,
    home: Path,
    out: Path,
    m: dict[str, Any],
    folder_name_of: Callable[[dict[str, Any]], str],
    first_folder: str = "",
) -> list[dict[str, Any]] | str:
    """Every filing once, intent written before it is sent; the receipts in order, or the ending code.

    ``folder_name_of``: the folder a new file is made in today; ``first_folder``: a folder already on the
    matter that new files go in (a document revision's delivered folder)."""
    before = before_filing(seat, home, m)
    if before:
        return before
    path = home / FINISH_FILED
    held: dict[str, Any] = json.loads(path.read_text()) if path.exists() else {}
    folders: dict[str, str] = {}
    for n, f in enumerate(m["filings"]):
        key, got = str(n), held.get(str(n))
        if got and not got.get("in_flight"):
            folders.setdefault(str(f.get("folder_name")), str(got.get("folder_id") or ""))
            continue
        if got and f["kind"] == "version":
            back = seat("read_sha", {"matter_id": m["matter_id"], "file_id": f["file_id"]})
            if not back.get("ok") or back.get("sha256") != f["sha256"]:
                return _cut(home, key, f, CUT_SHORT)
            held[key] = {"folder_id": back.get("folder_id"), "file_id": f["file_id"], "name": back.get("name"),
                         "bytes": f["bytes"], "sha256": f["sha256"], "dry_file_id": f["dry_file_id"]}  # fmt: skip
            write_whole(path, json.dumps(held, indent=1))
            continue
        begun = home / BEGUN / f"{key}.json"
        if got and not begun.exists():
            return _cut(home, key, f, CUT_SHORT)  # a new file cut short: never searched for by name
        place = str(f.get("folder_name"))
        if f["kind"] != "version" and not folders.get(place, first_folder):  # the matter's own folder, by code
            folders[place] = matter_folders.target(seat, m["matter_id"], folder_name_of(f), home)
            if folders[place].startswith("file_") or folders[place] == matter_folders.WAIT:
                return folders.pop(place)  # nothing of this filing was sent: never filed by name
        held[key] = {"in_flight": True, "name": f["name"], "sha256": f["sha256"], "bytes": f["bytes"]}
        write_whole(path, json.dumps(held, indent=1))
        kept = str(out / "filed" / str(f["kept"]))
        if f["kind"] == "version":
            args = {"matter_id": m["matter_id"], "file_id": f["file_id"], "base_sha256": f["base_sha256"]}
            sent = seat("file_version", {**args, "path": kept})
        else:
            folder = folders.get(str(f.get("folder_name")), first_folder)
            args = {"matter_id": m["matter_id"], "folder_id": folder, "folder_name": folder_name_of(f)}
            sent = seat("file", {**args, "name": f["name"], "path": kept, "begun": str(begun)})
        if not sent.get("ok") and sent.get("error") in (*NOTHING_SENT, "delivered_file_changed"):
            # Nothing reached the matter (a firm's change since the dry run read the file stops it unsent).
            del held[key]
            write_whole(path, json.dumps(held, indent=1))
            return f"file_{sent.get('error')}"
        if sent.get("error") == UPLOAD_PENDING:
            # A PUT of ours may yet read back: this same filing next tick, resumed by id by code. Bounded by the seat
            # (seat_upload ``_complete``: ``SENDS`` sends, ``RESEND_AFTER_S`` apart, then ``upload_never_read``;
            # ``SENDS`` refusals, then ``upload_refused``; a begun file gone, one fresh begin, then ``begun_file_gone``).
            return UPLOAD_WAIT
        if not sent.get("ok") or sent.get("sha256") != f["sha256"]:
            return _cut(home, key, f, UNPROVEN)  # any other answer ends: what landed is carried, the row the lead's
        held[key] = {k: sent.get(k) for k in ("folder_id", "file_id", "name", "bytes", "sha256")}
        held[key]["dry_file_id"] = f["dry_file_id"]
        write_whole(path, json.dumps(held, indent=1))
        folders.setdefault(str(f.get("folder_name")), str(sent.get("folder_id") or ""))
    (home / CUT_MARK).unlink(missing_ok=True)  # every filing proven: nothing is left cut short
    return [held[str(n)] for n in range(len(m["filings"]))]


def _cut(home: Path, key: str, f: dict[str, Any], end: str) -> str:
    """``end``, with the filing it could not prove written down first (``CUT_MARK``)."""
    mark = {"key": key, "name": f["name"], "kind": f["kind"], "sha256": f["sha256"], "end": end}
    write_whole(home / CUT_MARK, json.dumps(mark, indent=1))
    return end


def cut_mark(home: Path) -> dict[str, Any] | None:
    """The filing a finish in ``home`` could not prove landed, or None."""
    try:
        got = json.loads((home / CUT_MARK).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def before_filing(seat: SeatCall, home: Path, m: dict[str, Any]) -> str | None:
    """What stops a finish before its first filing, read only: a sitting's own receipts, or a delivered file
    a version replaces changed since the dry run read it (``revised_changed``). None when nothing does."""
    if _filed_so_far(home):
        return None  # this finish already began: its own receipts say what is left
    if sitting_filed(home):
        return "finish_after_sitting_filed"  # a sitting filed some of this task: a person looks, nothing more filed
    return revised_changed(seat, m)


def _filed_so_far(home: Path) -> bool:
    path = home / FINISH_FILED
    return path.exists() and bool(json.loads(path.read_text() or "{}"))


def sitting_filed(home: Path) -> bool:
    """Whether a real sitting of this task filed (or began to file) anything: its own receipts."""
    path = home / FILED
    return path.exists() and bool(json.loads(path.read_text() or "{}"))


def revised_changed(seat: SeatCall, m: dict[str, Any]) -> str | None:
    """Before the first filing: every delivered file a filing replaces as a new version must still be the bytes
    the dry run read (its ``base_sha256``), or this filing's own bytes (a finish cut short after it landed).
    Otherwise ``revise_delivered_changed``, and nothing is filed: one document revised and its set-mate stale
    is never left on the matter."""
    for f in m["filings"]:
        if f["kind"] != "version":
            continue
        got = seat("read_sha", {"matter_id": m["matter_id"], "file_id": f["file_id"]})
        if not got.get("ok"):
            return f"read_sha_{got.get('error') or 'failed'}"
        if got.get("sha256") not in (f["base_sha256"], f["sha256"]):
            return "revise_delivered_changed"
    return None


def real_record(record: dict[str, Any], receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """The dry run's record with the real file ids, folder and exhibits; its cost, pages and counts as recorded."""
    ids = {r["dry_file_id"]: str(r["file_id"]) for r in receipts}
    out = {**record}
    out["files"] = [{k: r[k] for k in ("file_id", "name", "bytes", "sha256")} for r in receipts]
    out["folder_id"] = str(receipts[0]["folder_id"])
    if record.get("exhibits"):
        out["exhibits"] = [ids.get(x, x) for x in record["exhibits"]]
    return out


def record_delivery(seat: SeatCall, task_id: str, record: dict[str, Any], update: bool) -> str:
    ask = {"task": task_id, "record": record, "update": update}
    dry = seat("chron_deliver", {**ask, "confirm": None})
    if dry.get("error") == "already_delivered":
        return "delivered"
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    live = seat("chron_deliver", {**ask, "confirm": dry["digest"]})
    if not live.get("ok"):
        live = seat("chron_deliver", {**ask, "confirm": dry["digest"]})  # a lost answer: the same digest again
    return "delivered" if live.get("ok") else f"deliver_{live.get('error')}"


def finish(
    task_id: str, *, out: Path, home_root: Path, seat: SeatCall, claims: Path | None = None,
    held: Callable[[], bool] | None = None,
) -> str:  # fmt: skip
    """File a checked dry run of ``job_id`` for real; the ending code (the claim's, as a real sitting's). ``held``
    is a staged handed request's person-hold check (handover_finish ``finish_handover``)."""
    home = home_root / task_id
    if (home / "delivered.json").exists():
        return "already_delivered"
    work_kind = (
        known_fields(json.loads((out / FINISH).read_text())).get("work_kind") if (out / FINISH).is_file() else None
    )
    if work_kind == "drafting":
        return finish_document(task_id, out=out, home=home, seat=seat, claims=claims)
    if work_kind == "handover":  # a staged handed request (handed_finish.py): its row's delivery, not a task's
        from document_deliverables.support import handed_finish

        return handed_finish.finish_handed(task_id, out=out, home=home, seat=seat, claims=claims, held=held)
    filed = all_filed(task_id, home, out)
    if filed is not None:
        # Every filing already landed (a finish whose answer was lost after it): the matter has its documents
        # now, so its listing is no longer the dry run's, and the task may already be recorded delivered. Only
        # the recording is left, and the seat's own dry run of it says whether it is done.
        m, record = filed
        return _recorded(seat, task_id, home, out, record, m)
    checked = check_dry_run(seat, task_id, out)
    if isinstance(checked, str):
        return checked
    m, env = checked
    before = before_filing(seat, home, m)
    if before:
        return before  # read only: nothing taken, the task waits as it was
    taken = seat("chron_take", {"task": task_id})
    if not taken.get("ok"):
        return f"take_{taken.get('error')}"  # the seat's daemon holds it, or it ended: nothing filed
    if env.get("_kept") and not taken.get("already"):
        return _given_back(seat, task_id, taken, home, "finish_not_ours")  # read from its dir, not ours: never filed
    record = json.loads((out / "record.json").read_text(encoding="utf-8"))
    refused = limits_refusal(seat, task_id, env, record)
    if refused:
        # A wait on SMD (the allowance, a cost limit) keeps the take, as a sitting's does; a read that failed
        # gives back a take this finish made, so the task is never left running with nothing to finish it.
        return _given_back(seat, task_id, taken, home, refused)
    home.mkdir(parents=True, exist_ok=True)
    names = seat("chron_facts", {"task": task_id, "matter_id": m["matter_id"], "request_ref": m["request_ref"],
                                 "cap_usd": env.get("cap_usd")}).get("names") or {}  # fmt: skip
    receipts = file_all(seat, home, out, m, lambda f: folder_today(f, m["clients"], names))
    if isinstance(receipts, str):
        return _given_back(seat, task_id, taken, home, receipts)
    return _recorded(seat, task_id, home, out, record, m)


def all_filed(task_id: str, home: Path, out: Path) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(the manifest, the record) when this finish already filed every document; None otherwise."""
    m = check_outputs(task_id, out)
    path = home / FINISH_FILED
    if isinstance(m, str) or not path.exists():
        return None
    held = json.loads(path.read_text() or "{}")
    if not m["filings"] or any(not held.get(str(n)) or held[str(n)].get("in_flight") for n in range(len(m["filings"]))):
        return None
    return m, json.loads((out / "record.json").read_text(encoding="utf-8"))


def _recorded(seat: SeatCall, task_id: str, home: Path, out: Path, record: dict[str, Any], m: dict[str, Any]) -> str:
    """The filed documents recorded as the task's delivery, once, and the task marked delivered here."""
    held = json.loads((home / FINISH_FILED).read_text())
    receipts = [held[str(n)] for n in range(len(m["filings"]))]
    end = record_delivery(seat, task_id, real_record(record, receipts), bool(m["update"]))
    if end != "delivered":
        return end
    try:
        keep_as_delivered(home)
        write_whole(home / "delivered.json", json.dumps({"job": task_id, "at": time.time(), "from": str(out)}))
    except OSError:
        return "delivered:not_marked"
    return end


def _given_back(seat: SeatCall, task_id: str, taken: dict[str, Any], home: Path, end: str) -> str:
    """A finish's chronology ending before its delivery: the take it made given back when nothing was filed and
    the ending is no wait on SMD and no filing a person must look at."""
    keeps = end.startswith(("waiting_allowance:", "cost_limit:", "help_"))
    if not keeps and not taken.get("already") and not _filed_so_far(home):
        seat("chron_release", {"task": task_id})
    return end


def finish_document(task_id: str, *, out: Path, home: Path, seat: SeatCall, claims: Path | None = None) -> str:
    """A document task's dry run, from a folder that already exists (no new one can be made: the module's words),
    filed for real (a first draft, or a revision's new versions): the same checks
    of the dry run, its envelope read from the drafting queue (the same matter and request), each document
    filed once (a revision's as a new version of the delivered file, refused if the firm changed it since the
    dry run read it), and the delivery recorded by the drafting kind's own path (document_delivery.py: the
    queued task stopped, then the delivery record's dry run and confirm, which sends the one reply)."""
    from document_deliverables.support import document_delivery

    if claim_open(task_id, claims) is not None:
        # The workspace's own sitting may be on this task (review of #4446, 2026-12-08): two filers of one
        # first draft file it twice. End the claim first (bin/ops-coordinator-take), then finish.
        return "finish_claim_open"
    m = check_outputs(task_id, out)
    if isinstance(m, str):
        return m
    got = seat("envelope", {"task": task_id})
    if not got.get("ok"):
        return f"envelope_{got.get('error')}"
    env = got["task"]
    if str(env.get("matter_id")) != m["matter_id"] or str(env.get("message_ref") or "") != m["message_ref"]:
        return "finish_other_matter"
    home.mkdir(parents=True, exist_ok=True)
    folder = (
        document_delivery.folder_name(m["document_class"], task_id, time.localtime())
        if not m["revise_folder_id"]
        else ""
    )
    receipts = file_all(seat, home, out, m, lambda _f: folder, m["revise_folder_id"])
    if isinstance(receipts, str):
        return receipts
    record = json.loads((out / "record.json").read_text(encoding="utf-8"))
    roles = {str(f.get("file_id")): str(f.get("role") or "draft") for f in record.get("files") or []}
    named = {str(f.get("file_id")): f.get("revises") for f in record.get("files") or [] if f.get("revises")}
    held = {
        str(n): {**{k: r[k] for k in ("file_id", "name", "bytes", "sha256", "folder_id")},
                 "role": roles.get(str(r["dry_file_id"]), "draft"),
                 **({"revises": named[str(r["dry_file_id"])]} if str(r["dry_file_id"]) in named else {})}
        for n, r in enumerate(receipts)
    }  # fmt: skip
    end = document_delivery.deliver(seat, task_id, held, m["revise_folder_id"])
    if end != "delivered":
        return end
    try:
        keep_as_delivered(home)
        write_whole(home / "delivered.json", json.dumps({"job": task_id, "at": time.time(), "from": str(out)}))
    except OSError:
        return "delivered:not_marked"
    return end


def _hold(a: argparse.Namespace) -> Callable[[], bool] | None:
    """bin/ops-supervisor's finish (``--unless-held``) asks whether a person holds the row, a check that cannot run
    being a hold; a person's own finish, run from their task without the flag, is never stopped by their hold."""
    if not a.unless_held:
        return None
    from document_deliverables.support import still_ours

    def held() -> bool:
        try:
            return still_ours.held_by_person(still_ours.ops_home(Path(a.home) / a.task_id), a.task_id)
        except Exception:  # noqa: BLE001 - a hold that cannot be checked is a hold
            return True

    return held


def main(argv: list[str]) -> int:
    from document_deliverables.seat.calls.seat_calls import RealSeat
    from document_deliverables.support.tasks_python import refused_here

    ap = argparse.ArgumentParser(prog="python -m document_deliverables.coordinator.seat_task <task_id> --finish-from")
    ap.add_argument("task_id")
    ap.add_argument("--finish-from", required=True, help="the dry sitting's out folder")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True, help="this workspace's checkout")
    ap.add_argument("--home", default=str(Path.home() / "workrunner"), help="the workspace's task homes")
    ap.add_argument("--unless-held", action="store_true",
                    help="bin/ops-supervisor's finish: wait, filing and sending nothing, while a person holds the row")  # fmt: skip
    a = ap.parse_args(argv)
    manifest = Path(a.finish_from) / FINISH
    work_kind = known_fields(json.loads(manifest.read_text())).get("work_kind") if manifest.is_file() else None
    if refused_here(work_kind if work_kind in ("drafting", "handover") else "chron"):
        return 2  # never a run in a python the kind of work cannot load in
    scratch = Path(a.home) / a.task_id / "readback"
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=scratch)
    end = finish(a.task_id, out=Path(a.finish_from), home_root=Path(a.home), seat=seat, held=_hold(a))
    if end == "finish_claim_open":
        print(
            f"refused: the workspace's claim on {a.task_id} is {claim_open(a.task_id)}, so a sitting may be filing "
            "it or start to. Nothing was filed. End the claim first (bin/ops-coordinator-take end <task> <attempt> "
            "held <reason>), then finish.",
            file=sys.stderr,
        )
    print(f"WORKRUNNER_END {a.task_id} {end}")
    return 0 if end in ("delivered", "delivered:not_marked", "already_delivered") else 1
