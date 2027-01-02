"""Record a chronology filed on the matter as the task's delivery; with --notify, wake DELIVER.

    python -m tasks.medchron.deliver_by_smd <task_id> <record.json> [--update] [--notify] --dry-run
    python -m tasks.medchron.deliver_by_smd <task_id> <record.json> [--update] [--notify] [--confirm <digest>]

    # files SMD filed by hand on a chronology already delivered (its missing exhibits):
    python -m tasks.medchron.deliver_by_smd <task_id> <addition.json> --addition --by <you> --dry-run
    python -m tasks.medchron.deliver_by_smd <task_id> <addition.json> --addition --by <you> --confirm <digest>

    # from the firm's workspace (document_deliverables/seat/calls/seat_calls.py):
    python -m tasks.medchron.deliver_by_smd <task_id> <record.json> --by workrunner --notify [--update] --dry-run
    python -m tasks.medchron.deliver_by_smd <task_id> <record.json> --by workrunner --notify [--update] --confirm <digest>

THE WORKSPACE'S DELIVERY (2026-12-07). The chronology moves onto the Document
Deliverables System in the firm's workspace; its delivery is recorded here, by the same
writes as SMD's hand delivery, with four differences, each a gate of the move:

* WHO: the run block is ``workrunner_delivery, by: code`` (``run_meta.py``), so
  the triage (``work_health_runs.py``) and the miss collector count it as the
  Operator's own; a hand delivery stays ``hand_delivery, by: smd``.
* ONCE: ``--confirm`` with the dry run's digest is required. The digest is of
  the record (task, folder, files with id/size/sha256, covered set, pages read
  per file, pages, cost), never the row's state, so a lost answer's repeat
  finishes a delivery cut short, or finds it already recorded (exit 0, nothing
  written, no second wake, no second reply).
* PAGES: ``read`` lists each covered file's pages; one with none is refused
  unless ``covered_unread`` names it (no page of it could be rendered). The
  row's ``pages`` is their total, and THAT debits the cycle allowance
  (``medchron_ledger._DEBITS_SQL``: a delivery recorded with ``pages_debit``, at any cents, in its
  task's cycle, once per piece of work). An update lists only what it read; a
  file an earlier delivery on the matter covers is refused (paid twice).
* COST: ``cents``, the run's own METERED cost, is SET on the row once and counts
  in the month budget; a task already carrying a cost is refused. ``metered`` says
  whether the agent ran on the firm's key (true, the default) or on SMD's Claude
  subscription (false), and is kept on the delivery. A metered record with pages
  read at 0 cents is refused (its cost went unreported); a run on the
  subscription costs the firm nothing metered: its ``cents`` is 0, and its pages
  debit all the same.
Detail: docs/runbooks/operator/medchron-deliver-by-smd.md.

RECORDING SENDS NO EMAIL (2026-11-24). By default this records the delivery
with NO wake, so the requester is not emailed. ``--notify`` arms the DELIVER
wake described below, and it is refused unless every file is on the matter in
Smokeball now and was filed today (or the record carries ``filed_at`` within
24 hours): ``tasks/hand_notify.py``. A drafting task told an attorney his
documents were filed more than two hours before they were, because its
delivery record armed the wake by default. ``--quiet`` is accepted and changes nothing.

Root only, on the seat, with the tasks venv's python: the same uid and
environment as the runner daemon (`SMD_WORKSPACE_BROKER_SOCKET`,
`CUSTOMER_SLUG`, `SMD_TASKS_RUN_DIR`); any the shell does not set is read from
the running daemon's own environment, by name only (`hand_delivery.daemon_env`).

WHY THIS EXISTS (2026-10-14). Two chronology updates on one seat were
built on SMD's side and filed into the matter by hand, while the seat's own
tasks for those requests had been stopped and recorded `failed`. The requester
is still owed the notice a seat delivery gives: from the Operator, in her own
request thread, copying the firm people on that request. Only a task's
completion wake may bind that reply (`reply_binding.py`, the overlay's
`turn_sources`), and only the runner daemon composes and dispatches one. The
ops-card answer is the wrong channel: a new thread, no CC, and SMD's template
voice. So this does exactly what the daemon's `_report` does after a delivered
verdict, with the delivery's facts supplied by the person who filed it:

  1. the ledger row moves `failed`/`held` -> `running` -> `delivered`, carrying
     the counts, the folder, the files and the covered set (the set the NEXT
     update reads its delta from, so it is required);
  2. one `DELIVERY_PROVEN` row records the files as read back from the matter;
  3. the task's daemon state goes terminal (`delivered`); with `--notify`, with a
     pending wake composed by the daemon's own `_compose_wake`. The daemon's own
     loop then dispatches it and arms the reply watch, which pages SMD if the
     reply never reaches Sent Items. Without it, the wake is written consumed.

What it refuses, each because the alternative is a second send or a paid run:
  * a row already `delivered` (one delivery per task; files added to it later
    are ``--addition``'s; a re-run of this is a no-op
    refusal, never a second wake; the workspace's re-run of the same digest
    is found already recorded and writes nothing);
  * a task dir that already carries a wake (a runner wake was sent or is
    pending), or no task dir / envelope at all (the requester and request email
    live there and nowhere else on the seat);
  * a queue file for the task (the daemon would claim and RUN it);
  * any bound reply already claimed for the task;
  * a record without a folder, files, or a covered set.

AN ADDITION TO A DELIVERED TASK (``--addition``, 2026-12-10). A chronology the
firm's workspace delivered reached the firm with no exhibits; SMD filed them by
hand, and this tool refused the task as already delivered, so the hand fix had no
delivery record. With ``--addition`` the record is ``{files, exhibits?,
folder_id?}`` (each file as read back: id, name, size, sha256; ``exhibits`` the
ids among them that are exhibits) and only a ``delivered`` task takes it. The
broker keeps the delivery's original record whole and adds the files under its
``additions`` (``workspace_broker/medchron_addition.py``), with a
``MEDCHRON_DELIVERY_ADDED`` audit row and a ``DELIVERY_PROVEN`` row for the files,
never a second delivered row. It moves nothing else: no state, pages, cost,
coverage or wake, and it sends no email. ``--confirm`` with the dry run's digest
is required; the same addition recorded again changes nothing.

The state written is terminal, so the daemon never runs the task: `_in_progress`
skips terminal states and `claim_next` reads only the queue.

`--update` adds the wake's update line (the request was an update INTO the
delivered chronology), which the daemon writes itself only when the envelope
carries an `update` block; these tasks were submitted before that block existed.
`--dry-run` prints the ledger records, the proof row, the state entry, the
wake and the digest, and writes nothing.

No dollar figure is written anywhere a person reads: `cents` is the ledger's
cost column (the console row), never text.

The kind-neutral half (the task checks, the proof row, the write order, the CLI
flow) is ``tasks/hand_delivery.py``, shared with the drafting kind's
``tasks/drafting/deliver_by_smd.py``; this file keeps the chronology's record.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from typing import Any

from .. import (
    daemon as daemon_mod,
    hand_delivery,
    hand_notify,
    run_record,
    seat_config,
    smd_stop,
    task_lock,
    workspace_take,
)
from document_deliverables.seat.wire.broker_client import BrokerError
from ..hand_delivery import Refused
from . import workspace_delivery

logger = logging.getLogger("tasks.daemon")

#: The kind's own wording (medchron/work_kind.py `_compose_wake`); the DELIVER skill reads
#: this line as "the reply says the chronology was updated".
UPDATE_LINE = "Request: update into the delivered chronology."
REPLY_KIND = "medchron_task"
RECORDABLE_FROM = frozenset({"failed", "held"})
#: ``--by`` for the workspace's own delivery (``document_deliverables/seat/calls/seat_calls.py`` ``BY``).
DOCUMENT_DELIVERABLES = "workrunner"
#: The run block of the workspace's delivery: the runner's own, nobody stepping in
#: (``workspace_broker/run_meta.py`` ``EVENTS``).
DOCUMENT_DELIVERABLES_EVENT = "workrunner_delivery"
#: The review notes' counts a workspace record may carry, each optional: rows marked
#: not confirmed against their cited page, rows read from a page image, and files on
#: the matter not read. The reply states each one present, pointing to the review notes.
NOTE_COUNTS = ("rows_unconfirmed", "rows_from_images", "files_not_read")
#: The same counts as a ``notes`` object (the record shape the adapters send).
NOTES_ALIAS = {"unconfirmed": "rows_unconfirmed", "from_image": "rows_from_images", "files_not_read": "files_not_read"}
#: What the tool needs from the daemon's environment (``daemon.build``).
ENV = (daemon_mod.SOCKET_ENV, seat_config.SLUG_VAR, daemon_mod.RUN_DIR_ENV)


def _int(rec: dict[str, Any], key: str) -> int:
    v = rec.get(key)
    if not isinstance(v, int) or isinstance(v, bool) or v < 0:
        raise Refused(f"record.{key} must be a non-negative integer")
    return v


def _page_list(pages: Any) -> bool:
    return (
        isinstance(pages, list)
        and bool(pages)
        and all(isinstance(n, int) and not isinstance(n, bool) and n >= 1 for n in pages)
        and len(set(pages)) == len(pages)
    )


def _covered_unread(rec: dict[str, Any]) -> set[str]:
    """``covered_unread``: the covered files none of whose pages could be read
    (the seat's renderer failed on every page; the review notes name each page
    to be read by hand). Optional; each a file id, once."""
    raw = rec.get("covered_unread", [])
    ids = [str(x).strip() for x in raw] if isinstance(raw, list) and all(isinstance(x, str) for x in raw) else None
    if ids is None or not all(ids) or len(set(ids)) != len(ids):
        raise Refused(
            "record.covered_unread must list file ids, each once: covered files none of whose pages could be read"
        )
    return set(ids)


def _read_pages(rec: dict[str, Any], covered: list[Any]) -> dict[str, int]:
    """``read``: the pages read of each covered file, as ``{file id: pages}``.

    Every covered file is read on at least one page or named in
    ``covered_unread``, and every file read is covered: a covered file with no
    pages and no such name would be skipped by the next update with none of it
    read, and pages read of a file the record does not cover would be paid for
    and read again. A file whose every page could not be read is named, so the
    next update does not read it again (third review, 2026-12-08)."""
    unread = _covered_unread(rec)
    raw = rec.get("read")
    if not isinstance(raw, list):
        raise Refused("record.read must list each covered file with the pages read: [{file_id, pages}]")
    out: dict[str, int] = {}
    for item in raw:
        fid = str(item.get("file_id") or "").strip() if isinstance(item, dict) else ""
        if not fid:
            raise Refused("every record.read entry needs the file_id it read")
        if fid in out:
            raise Refused(f"record.read names file {fid} twice")
        if not _page_list(item.get("pages")):
            raise Refused(f"record.read file {fid} must list the pages read: page numbers from 1, each once")
        out[fid] = len(item["pages"])
    if unread & set(out):
        raise Refused(f"record.covered_unread names file {sorted(unread & set(out))[0]}, which record.read lists read")
    want = {str(x).strip() for x in covered}
    if set(out) | unread != want:
        missing, extra = sorted(want - set(out) - unread), sorted((set(out) | unread) - want)
        raise Refused(
            "record.read and record.covered_unread must name the files record.covered.covered names"
            + (f"; covered with no pages read: {missing[0]}" if missing else "")
            + (f"; read but not covered: {extra[0]}" if extra else "")
        )
    return dict(sorted(out.items()))


#: Set on every delivery this records (2026-12-07): its pages debit the firm's cycle whatever its cents
#: (``medchron_ledger.PAGES_DEBIT``, the ledger's ``_DEBITS_SQL``). A row recorded before carries none.
PAGES_DEBIT = "pages_debit"


def parse_record(rec: Any, *, workrunner: bool = False) -> dict[str, Any]:
    """The delivery's facts, checked: what `_report` would have been handed.

    The workspace's record also lists the pages it read (``read``) and every
    file's sha256; its ``pages`` are their total (a ``pages`` it gives must
    agree), and its ``documents``, when absent, the number of files read."""
    if not isinstance(rec, dict):
        raise Refused("the record must be a JSON object")
    folder_id = str(rec.get("folder_id") or "").strip()
    if not folder_id:
        raise Refused("record.folder_id is required: the delivered folder")
    files = rec.get("files")
    if not isinstance(files, list) or not files:
        raise Refused("record.files must list the delivered files as read back from the matter")
    clean = [{**hand_delivery.checked_file(f, need_sha=workrunner), "confirmed": True} for f in files]
    covered = rec.get("covered")
    if not isinstance(covered, dict) or not isinstance(covered.get("covered"), list):
        raise Refused("record.covered is required ({covered, uncovered, pulled}): the next update reads it")
    # THIS delivery's sets only, never the matter's union: the ledger unions
    # every delivered row on the matter at read time (medchron_coverage
    # .union_coverage), and `uncovered` wins that union, so an earlier
    # delivery's documents listed here as uncovered would be read again.
    delivery: dict[str, Any] = {"files": clean}
    if isinstance(rec.get("replaced"), dict):
        delivery["replaced"] = dict(rec["replaced"])
    exhibits = rec.get("exhibits")
    if exhibits is not None:
        if not isinstance(exhibits, list) or not all(isinstance(x, str) and x.strip() for x in exhibits):
            raise Refused("record.exhibits must list the exhibit file ids filed beside the chronology")
        delivery["exhibits"] = [x.strip() for x in exhibits]
    out = {"folder_id": folder_id, "covered": covered, "delivery": delivery}
    if not workrunner:
        return {
            "documents": _int(rec, "documents"),
            "pages": _int(rec, "pages"),
            "cents": _int(rec, "cents"),
            PAGES_DEBIT: True,
            **out,
        }
    read = _read_pages(rec, covered["covered"])
    pages = sum(read.values())
    if "pages" in rec and _int(rec, "pages") != pages:
        raise Refused(f"record.pages is {rec['pages']} but record.read lists {pages} pages read")
    cents = _int(rec, "cents")
    delivery["metered"] = _metered(rec, pages, cents)
    delivery["pages_read"] = read
    unread = _covered_unread(rec)
    if unread:
        delivery["covered_unread"] = sorted(unread)
    counts = _note_counts(rec)
    if counts:
        delivery["counts"] = counts
    if "bar" in rec:
        delivery["bar"] = _bar(rec["bar"])
    documents = _int(rec, "documents") if "documents" in rec else len(read)
    return {"documents": documents, "pages": pages, "cents": cents, PAGES_DEBIT: True, **out}


def _metered(rec: dict[str, Any], pages: int, cents: int) -> bool:
    """Whether the task's agent ran metered (on the firm's key) or on SMD's subscription, as the workspace
    recorded it. A record that does not say is taken as metered. A metered run that read pages at no cost
    reported none: refused, as before 2026-12-07. A run on the subscription costs the firm nothing."""
    metered = rec.get("metered", True)
    if not isinstance(metered, bool):
        raise Refused("record.metered is true (the agent ran on the firm's key) or false (on SMD's subscription)")
    if pages and not cents and metered:
        raise Refused("record.cents is 0 with pages read on a metered run: the run's recorded cost is required")
    return metered


#: The integer counts of the bar a workspace chronology met before it was filed, one set per client's chronology.
BAR_COUNTS = ("visits", "pages", "rows", "missing", "sentences", "wrong", "readings")
BAR_BASES = ("rate", "whole", "void")


def _bar(bars: Any) -> list[dict[str, Any]]:
    """The bar each client's chronology met (packs/law_ca/chronology/measure.py): each set MET with its control
    caught, or checked by a person at SMD (a hold cleared); its counts whole numbers. A chronology filed without
    either is refused, never recorded."""
    if not isinstance(bars, list) or not bars:
        raise Refused("record.bar lists the bar each chronology met before it was filed")
    out = []
    for bar in bars:
        if not isinstance(bar, dict) or bar.get("basis") not in BAR_BASES:
            raise Refused("record.bar's every entry is the bar one chronology was judged on")
        met = bar.get("met") is True and bar.get("control") == "caught" and bar.get("basis") != "void"
        checked = bar.get("checked_by_smd") is True
        if not (met or checked):
            raise Refused("record.bar holds a chronology that did not meet the bar and no person at SMD checked")
        got = {k: bar.get(k) for k in BAR_COUNTS}
        if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in got.values()):
            raise Refused(f"record.bar's counts are whole numbers: {', '.join(BAR_COUNTS)}")
        out.append({**got, "met": met, "checked_by_smd": checked, "basis": bar["basis"],
                    "control": str(bar.get("control") or "none")})  # fmt: skip
    return out


def _note_counts(rec: dict[str, Any]) -> dict[str, int]:
    """The review notes' counts the reply states (``delivered_matter.medchron``), each optional: counts
    only, never a row or a file name."""
    counts = {k: _int(rec, k) for k in NOTE_COUNTS if k in rec}
    notes = rec.get("notes")  # the same counts as ``notes: {unconfirmed, from_image}``
    if notes is not None:
        if not isinstance(notes, dict) or set(notes) - set(NOTES_ALIAS):
            raise Refused(f"record.notes may carry only {sorted(NOTES_ALIAS)}, each a count")
        counts.update({NOTES_ALIAS[k]: _int(notes, k) for k in notes})
    return counts


def _page_numbers(rec: dict[str, Any]) -> dict[str, list[int]] | None:
    """The page numbers read per file, as the digest keeps them (``read``, already checked)."""
    raw = rec.get("read")
    if not isinstance(raw, list):
        return None
    return {str(i["file_id"]).strip(): sorted(i["pages"]) for i in sorted(raw, key=lambda i: str(i["file_id"]))}


def record_digest(
    task_id: str,
    fields: dict[str, Any],
    *,
    update: bool,
    notify: bool,
    by: str,
    read: dict[str, list[int]] | None = None,
) -> str:
    """What would be recorded, as one short digest: the task, the folder, each
    file's id, name, size and sha256, the exhibits, the covered set, the pages
    read per file (``read``: the page numbers), the pages, the documents and the
    cost. Never the row's state,
    so a confirm repeated after a lost answer carries the same digest."""
    cov, dlv = fields["covered"], fields["delivery"]
    what = {
        "job": task_id,
        "folder": fields["folder_id"],
        "files": [{k: f[k] for k in ("file_id", "name", "bytes", "sha256")} for f in dlv["files"]],
        "exhibits": dlv.get("exhibits"),
        "replaced": dlv.get("replaced"),
        "covered": sorted(str(x) for x in cov.get("covered") or []),
        "uncovered": sorted(str(x) for x in cov.get("uncovered") or []),
        "pulled": cov.get("pulled"),
        "counts": dlv.get("counts"),
        "metered": dlv.get("metered"),
        "read": read if read is not None else dlv.get("pages_read"),
        "pages": fields["pages"],
        "documents": fields["documents"],
        "cents": fields["cents"],
        "update": update,
        "notify": notify,
        "by": by,
    }
    if dlv.get("bar"):
        what["bar"] = dlv["bar"]  # only when carried: a record from before the bar keeps its digest
    return hand_delivery.digest(what)


def _same_record(row: dict[str, Any], fields: dict[str, Any]) -> bool:
    """A ``delivered`` row carrying exactly this record: this tool's own write,
    cut short before the proof or the daemon state landed."""
    try:
        stored = json.loads(row.get("covered_json") or "{}")
    except ValueError:
        return False
    cov = fields["covered"]
    return (
        row.get("folder_id") == fields["folder_id"]
        and row.get("pages") == fields["pages"]
        and row.get("cents") == fields["cents"]
        and sorted(stored.get("covered") or []) == sorted(str(x) for x in cov.get("covered") or [])
        and sorted(stored.get("uncovered") or []) == sorted(str(x) for x in cov.get("uncovered") or [])
    )


def plan(
    d: Any,
    task_id: str,
    rec: dict[str, Any],
    *,
    update: bool,
    notify: bool = False,
    seat_factory: Any = None,
    now: Any = None,
    by: str = "",
) -> dict[str, Any]:
    """Every check, and what would be written. Raises Refused. No wake unless
    ``notify``. ``by``: ``workrunner`` for the workspace's own delivery; any
    other value (or none) is SMD's hand delivery. ``digest`` is what a live run
    confirms; ``already_recorded`` means the workspace's delivery of this very
    record fully landed, and nothing is written."""
    who = by.strip()
    wr = who == DOCUMENT_DELIVERABLES
    fields = parse_record(rec, workrunner=wr)
    dig = record_digest(task_id, fields, update=update, notify=notify, by=who, read=_page_numbers(rec) if wr else None)
    st = d._daemon_state(task_id)
    if wr and st.get("state") == "delivered" and st.get("recorded_digest") == dig:
        return {"task_id": task_id, "digest": dig, "already_recorded": True}
    if wr:
        row = workspace_delivery.row(d, task_id, fields, update=update, same=lambda r: _same_record(r, fields))
    else:
        row, _st, _env = hand_delivery.check_task(
            d,
            task_id,
            noun="chronology",
            recordable=RECORDABLE_FROM,
            resumable_daemon=RECORDABLE_FROM,
            refused_why="only a failed or held task is recorded as delivered by SMD",
            requester_keys=("requested_by", "request_ref"),
            reply_kind=REPLY_KIND,
        )
    if wr:  # read back by id, size and sha256, whenever it was filed (workspace_delivery.gate)
        email = workspace_delivery.gate(
            d, task_id, fields["delivery"]["files"], notify=notify, seat_factory=seat_factory
        )
    else:
        email = hand_notify.gate(
            d.task_dir(task_id),
            rec,
            fields["delivery"]["files"],
            notify=notify,
            ref_key="request_ref",
            now=now,
            **({"seat_factory": seat_factory} if seat_factory else {}),
        )
    task = d._compose_wake(task_id, "delivered", fields)
    if update and UPDATE_LINE not in task:
        lines = task.split("\n")
        # After the counts, where the daemon puts it for an update envelope.
        lines.insert(3, UPDATE_LINE)
        task = "\n".join(lines)
    if wr:
        # The Operator's own delivery: the runner's block, nobody stepping in.
        run_block = run_record.block(DOCUMENT_DELIVERABLES_EVENT, by="code", with_release=True)
        fields = {**fields, "delivery": {**fields["delivery"], "by": DOCUMENT_DELIVERABLES}}
    else:
        # The delivered record says SMD delivered it (run_record.py): a run
        # SMD finished by hand is never counted as one that needed nobody.
        run_block = run_record.block("hand_delivery", by="smd", with_release=True)
    records: list[tuple[str, dict[str, Any]]] = []
    if not wr or row.get("state") not in ("running", "delivered"):
        records.append(("running", {}))
    if not wr or row.get("state") != "delivered":
        # The workspace's delivery is dated for its debit (``medchron_take.DEBIT_NOW``):
        # its pages and final cost land in the cycle it is delivered in.
        records.append(("delivered", {**fields, "run": run_block, **({"debit_now": True} if wr else {})}))
    return {
        "task_id": task_id,
        "from_state": row.get("state"),
        "digest": dig,
        **email,
        "records": records,
        "proof": hand_delivery.proof_request(d, task_id, fields["delivery"]["files"], review="passed", attempt=1),
        "state": {
            "state": "delivered",
            "delivered_by": DOCUMENT_DELIVERABLES if wr else "smd",
            "reason": None,
            "wake": hand_notify.wake(task, notify),
            **({"recorded_digest": dig} if wr else {}),
        },
    }


#: What a workspace delivery has left to write once its row is delivered, on the task's state until it is written.
TO_FINISH = "delivery_to_finish"
#: The record field of an addition (``workspace_broker/medchron_addition.py`` ``FIELD``).
ADDITION_FIELD = "delivery_addition"


def plan_addition(d: Any, task_id: str, rec: Any, *, by: str) -> dict[str, Any]:
    """Files SMD filed by hand on a chronology already delivered, as an addition to that delivery. Raises
    Refused. Writes nothing here; ``apply`` writes the record and the proof, and nothing else."""
    who = by.strip()
    if not who or who == DOCUMENT_DELIVERABLES:
        raise Refused(
            "--by names who at SMD filed the files; an addition is SMD's, never the Document Deliverables System's"
        )
    if not isinstance(rec, dict):
        raise Refused("the addition must be a JSON object: {files, exhibits, folder_id}")
    row = d.broker.status(task_id)
    if row is None:
        raise Refused(f"there is no chronology task {task_id}")
    if row.get("state") != "delivered":
        raise Refused(
            f"task {task_id} is {row.get('state')}; an addition is recorded only to a delivered task "
            "(record the delivery itself without --addition). Nothing was written"
        )
    raw = rec.get("files")
    if not isinstance(raw, list) or not raw:
        raise Refused("record.files must list the files added, as read back from the matter")
    files = [hand_delivery.checked_file(f, need_sha=True, need_name=True) for f in raw]
    ids = [f["file_id"] for f in files]
    if len(set(ids)) != len(ids):
        raise Refused("record.files names one file twice")
    folder = str(rec.get("folder_id") or "").strip()
    if folder and row.get("folder_id") and folder != row["folder_id"]:
        raise Refused(f"the files are in folder {folder}, not the delivery's {row['folder_id']}; nothing was written")
    exhibits = rec.get("exhibits") or []
    if not isinstance(exhibits, list) or not all(isinstance(x, str) and x in ids for x in exhibits):
        raise Refused("record.exhibits must name added files by their file ids")
    addition = {"files": files, "exhibits": list(exhibits), "by": f"smd:{who[:120]}"}
    # SMD stepped in: the run block says so, as a hand delivery's does (run_record.py).
    run_block = run_record.block("hand_delivery", by="smd", with_release=True)
    return {
        "task_id": task_id,
        "addition": True,
        "digest": hand_delivery.digest({"job": task_id, "addition": addition}),
        "email": hand_notify.NO_EMAIL,
        "records": [("delivered", {ADDITION_FIELD: addition, "run": run_block})],
        "proof": hand_delivery.proof_request(d, task_id, files, review="passed", attempt=1),
    }


def apply(d: Any, p: dict[str, Any]) -> None:
    """The plan's writes (``hand_delivery.apply``); none for a delivery already recorded. An addition writes
    its record and its proof only. The workspace's delivery then sets the take's queued envelope aside:
    the task has ended."""
    if p.get("addition"):
        for state, fields in p["records"]:
            d.broker.record(p["task_id"], state, fields)
        hand_delivery.client(d)._request(p["proof"])
        return
    if p.get("already_recorded"):
        return
    if p["state"]["delivered_by"] != DOCUMENT_DELIVERABLES:
        hand_delivery.apply(d, p)
        return
    task_id = p["task_id"]
    with task_lock.held(d.task_dir(task_id)):
        now = d._daemon_state(task_id).get("state")
        if now == "delivered":
            return  # the seat's own look finished it since this was planned
        if now != workspace_take.STATE:
            raise BrokerError(f"job {task_id} is {now} since this was planned; nothing was written")
        # First, what is left to do once the row is delivered: cut short there, the seat finishes from it.
        d._write_state(task_id, **{TO_FINISH: {"proof": p["proof"], "state": p["state"]}})
        hand_delivery.apply(d, {**p, "state": {**p["state"], TO_FINISH: None}})
        smd_stop.set_aside_queue_copy(d, task_id, "delivered by the firm's workspace")


def finish(d: Any, task_id: str, row: dict[str, Any]) -> None:
    """The workspace's delivery, cut short after its row was delivered: its proof, its state and its wake, as its
    own confirm would have written them (``workspace_take.finish_ended``, which holds the task's lock)."""
    if row.get("state") == "delivered":
        saved = d._daemon_state(task_id).get(TO_FINISH)
        if not saved:
            raise ValueError("delivered, and what was left to write is not on file")
        hand_delivery.apply(
            d, {"task_id": task_id, "records": [], **saved, "state": {**saved["state"], TO_FINISH: None}}
        )
    elif row.get("state") in smd_stop.LEDGER_ENDED:  # SMD declined the pages past the allowance: its own act
        d._write_state(task_id, state=row["state"], reason=row.get("reason"), finished_at=d.clock())
    else:
        return
    smd_stop.set_aside_queue_copy(d, task_id, f"ended {row['state']} in the firm's workspace")
    logger.warning("chronology task %s: its ending (%s) was cut short, and is finished here", task_id, row["state"])


def run(d: Any, make_plan: Any, *, dry_run: bool, confirm: str | None, need_confirm: bool, done: str) -> int:
    """Plan, print, and (not a dry run) apply. Exit 0 done, dry run or already
    recorded; 2 refused (nothing written); 3 a write failed partway (the same
    confirm, run again, finishes it). A live run given ``confirm`` (required
    when ``need_confirm``) must carry the digest the dry run printed."""
    try:
        if d is None:
            raise Refused("this seat has no such kind of work running; nothing was written")
        p = make_plan(d)
    except (Refused, OSError, ValueError, BrokerError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"dry_run": dry_run, **p}, indent=1, default=str))
    if p.get("already_recorded"):
        print(f"Nothing was written: job {p['task_id']} is already recorded delivered with this record.")
        return 0
    if p.get("email"):
        print(f"EMAIL: {p['email']}")
    if dry_run:
        print(f"Nothing was written. To record it, rerun without --dry-run and with --confirm {p['digest']}.")
        return 0
    if (need_confirm or confirm is not None) and confirm != p["digest"]:
        print(
            "REFUSED: a live run needs --confirm <digest> from a dry run of the same record; nothing was written",
            file=sys.stderr,
        )
        return 2
    try:
        apply(d, p)
    except BrokerError as exc:
        print(f"FAILED PARTWAY: {exc}. Some writes may have landed; run the same confirm again.", file=sys.stderr)
        return 3
    print(done)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tasks.medchron.deliver_by_smd", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("task_id")
    ap.add_argument(
        "record", help="JSON: documents, pages, cents, folder_id, files, covered[, replaced, exhibits, read]"
    )
    ap.add_argument("--update", action="store_true", help="the delivery is an update into the delivered chronology")
    ap.add_argument(
        "--notify",
        action="store_true",
        help="arm the DELIVER wake so the Operator emails the requester (refused unless every file is on the "
        "matter and filed today)",
    )
    ap.add_argument("--quiet", action="store_true", help="accepted for older commands; recording sends no email anyway")
    ap.add_argument("--dry-run", action="store_true", help="print what would be written and its digest; write nothing")
    ap.add_argument("--confirm", default=None, help="the digest the dry run printed (required with --by workrunner)")
    ap.add_argument(
        "--by",
        default="",
        help=f"'{DOCUMENT_DELIVERABLES}' for the Document Deliverables System's own delivery; else SMD by hand",
    )
    ap.add_argument(
        "--addition",
        action="store_true",
        help="record files SMD filed by hand on a task already delivered, as an addition to its delivery",
    )
    a = ap.parse_args(argv)
    if a.addition and (a.notify or a.update):
        ap.error("--addition records files only: no --notify, no --update")
    if a.notify and a.quiet:
        ap.error("--notify and --quiet contradict each other")
    names = (*ENV, *hand_notify.ENV_NAMES) if a.notify else ENV
    for k, v in hand_delivery.daemon_env([n for n in names if not os.environ.get(n)]).items():
        os.environ[k] = v
    from . import work_kind as kind_mod

    d = kind_mod.build()
    after = (
        "the daemon dispatches its DELIVER wake on its next tick and the Operator emails the requester"
        if a.notify
        else "no wake and no email (tell the requester by hand, or record with --notify)"
    )
    if a.addition:
        return run(
            d,
            lambda work_kind: plan_addition(work_kind, a.task_id, hand_delivery.read_record(a.record), by=a.by),
            dry_run=a.dry_run,
            confirm=a.confirm,
            need_confirm=True,
            done=f"recorded the files added to {a.task_id}'s delivery; no wake and no email",
        )
    return run(
        d,
        lambda work_kind: plan(
            work_kind, a.task_id, hand_delivery.read_record(a.record), update=a.update, notify=a.notify, by=a.by
        ),
        dry_run=a.dry_run,
        confirm=a.confirm,
        need_confirm=a.by.strip() == DOCUMENT_DELIVERABLES,
        done=f"recorded {a.task_id} delivered; {after}",
    )


__all__ = [
    "ENV",
    "REPLY_KIND",
    "UPDATE_LINE",
    "DOCUMENT_DELIVERABLES",
    "DOCUMENT_DELIVERABLES_EVENT",
    "Refused",
    "apply",
    "main",
    "parse_record",
    "plan",
    "plan_addition",
    "record_digest",
    "run",
]


if __name__ == "__main__":
    sys.exit(main())
