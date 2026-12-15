"""The hand-over's return, seat side (docs/plans/job-runner/workspace-handoff.md, sections 4 and 5).

The firm's workspace takes an open hand-over row (``handover.py``), does the work, and reports back here
through four root-only verbs, each run by root's ``jobs.handover_seat`` command, which the workspace
driver calls over the seat's own ssh (``workrunner_adapters/seat_calls.py``):

* ``handover_row``: one open hand-over row with what the workspace lays out as inputs: the request
  email's id, the matter, the stop, the deadline, the envelope the seat recorded (the request's own
  words, as the refused job's envelope holds them) and the documents the thread's jobs delivered
  (``DraftingLedger.proven_files``), and the request's Graph id and thread (``handover_mail``). The first
  read is the workspace's claim (``claimed_at``). A row not open, or not the workspace's, is refused.
* ``handover_mail``: the request email and its thread, read by id from the Operator's mailbox up to the
  claim (``handover_mail.py``), for the workspace only;
* ``handover_deliver``: the row delivered (recorded in ``handover_deliveries``, no audit row of its own:
  the reply's ``REPLY_BINDING`` rows and the closed owed row are the record). The filed documents (each read back by id on the matter,
  with its sha256) or an answer's checked sentences, put in code's fixed words
  (``handover_reply.compose``), are recorded in ``handover_deliveries`` and the row is closed. The
  reply then goes out once, in code, through the broker's own ``job_note_send`` (no model, no gateway
  turn) under the bound-reply claim as kind ``handover_job`` (``reply_binding.py``; this module's
  :class:`HandoverLedger` marks it). A row another route
  delivered meanwhile (closed) answers ``already_delivered``; nothing is recorded twice.
* ``handover_end``: the workspace could not: the row ends could-not with one code of the closed list
  (``handover.COULD_NOT``), goes back to SMD and pages (``handover.end_could_not``). What the agent saw
  never reaches the seat: only the code.
* ``handover_stage``: the workspace finished the row and STAGED it for SMD's check
  (workrunner_adapters/handover_staged.py): nothing filed, nothing sent. The row stays open and the
  workspace's; ``staged_at`` is set once and its deadline moves to ``handover.STAGED_DEADLINE`` from then, so
  the seat's 3-hour clock never ends a result that only waits on the check. A row not open, or not the
  workspace's, is refused.
* ``handover_stop_open``: row g. A job the workspace ran that ended held opens a hand-over row naming
  the job, by the one rule (``handover.hands_over``), when the seat has ``job_stopped`` on and the job
  filed nothing. A job of the general kind (``as_asked``) never opens one, so a hand-over can never hand
  over again.

Ids and codes only in every audit row (Law 15).
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable

from . import handover, handover_reply
from .audit_ledger import _iso_utc
from .broker_context import BrokerContext

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS handover_deliveries ("
    "owed_id TEXT PRIMARY KEY, delivered_at TEXT NOT NULL, form TEXT NOT NULL, files_json TEXT NOT NULL, "
    "text TEXT NOT NULL, reply_sent_at TEXT, reply_key TEXT)"
)
_ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_KIND = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
VERBS: tuple[str, ...] = (
    "handover_row",
    "handover_mail",
    "handover_deliver",
    "handover_end",
    "handover_stage",
    "handover_stop_open",
)


class Refused(ValueError):
    """The call cannot be done; ``code`` says why, and nothing was written."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code = code


def _connect(db_path: str) -> sqlite3.Connection:
    from . import smd_owed

    conn = smd_owed._connect(db_path)
    conn.execute(CREATE_SQL)
    return conn


def _owed_id(value: Any) -> str:
    text = str(value or "")
    if not _ULID.match(text):
        raise Refused("bad_id", "the row is named by its id")
    return text


def _envelope(raw: Any) -> dict[str, Any]:
    try:
        found = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _delivered_files(db_path: str, env: dict[str, Any], klass: str = "", owed_id: str = "") -> list[dict[str, Any]]:
    """The documents SMD delivered that the row's work may revise, each as it was proven on the matter; [] when
    none or unread. A stopped job's row: that job's files. A firm job request (its envelope names its lane,
    job_intake): every document delivered on its matter, of its class when it names one, whichever route filed
    it: a seat job (``drafting_jobs``, by its read-back), or an earlier hand-over (``handover_deliveries``,
    newest first). One file id once: a hand-over's newest version of a file stands for it (a revision files a
    new version under the same id)."""
    job = str(env.get("revise_of") or env.get("job_id") or "")
    from .drafting_ledger import DraftingLedger

    out: dict[str, dict[str, Any]] = {}
    try:
        if not env.get("lane"):
            return (DraftingLedger(db_path, "").proven_files(job) or []) if _ULID.match(job) else []
        matter = _matter_id(db_path, env)
        if not matter:
            return []
        for f in _handed_on_matter(db_path, matter, str(env.get("lane") or ""), klass, owed_id):
            out.setdefault(f["file_id"], f)
        ledger = DraftingLedger(db_path, "")
        jobs = [job] if _ULID.match(job) else []
        if klass:
            jobs += [str(r["id"]) for r in ledger.delivered_on_matter(matter, klass) if str(r["id"]) != job]
        for j in jobs:
            for f in ledger.proven_files(j) or []:
                if f.get("file_id"):
                    out.setdefault(str(f["file_id"]), {**f, "prior_job_id": j})
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return list(out.values())
    return list(out.values())


def _handed_on_matter(db_path: str, matter: str, lane: str, klass: str, owed_id: str) -> list[dict[str, Any]]:
    """Every document an earlier hand-over of the same lane and document class delivered on ``matter``, newest
    first, each ``{role, file_id, name, size, sha256}`` as its delivery read it back; [] when none or unread."""
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT o.envelope_json, o.document_class, d.files_json FROM handover_deliveries d "
            "JOIN smd_owed o ON o.id = d.owed_id WHERE d.owed_id != ? AND o.document_class = ? "
            "ORDER BY d.delivered_at DESC",
            (owed_id, klass),
        ).fetchall()
    except sqlite3.Error:
        return []  # no hand-over delivered yet on this seat: its table is not there
    finally:
        conn.close()
    out = []
    for r in rows:
        env = _envelope(r["envelope_json"])
        if str(env.get("lane") or "") != lane or _matter_id(db_path, env) != matter:
            continue
        for f in json.loads(r["files_json"] or "[]"):
            if isinstance(f, dict) and f.get("file_id") and f.get("name"):
                out.append({"role": "draft", "file_id": str(f["file_id"]), "name": str(f["name"]),
                            "size": f.get("bytes"), "sha256": f.get("sha256")})  # fmt: skip
    return out


def _matter_id(db_path: str, env: dict[str, Any]) -> str:
    """The matter the row was handed over on: the envelope's, else the stopped job's own; "" when none."""
    found = env.get("matter")
    if isinstance(found, dict) and str(found.get("id") or "").strip():
        return str(found["id"])
    job = str(env.get("revise_of") or env.get("job_id") or "")
    if not _ULID.match(job):
        return ""
    try:
        return str((_lane_row(db_path, job, MATTER_LOOKUP) or ("",))[0] or "")
    except sqlite3.Error:
        return ""  # unread: the row is answered, never filed to (the design's section 2)


#: The stopped job's matter, per lane ledger as its CREATE_SQL names the columns (records keys its jobs on
#: ``job_id``; a litigation list, a negotiation watch and a note name no matter).
MATTER_LOOKUP: dict[str, str] = {
    "drafting_jobs": "SELECT matter_id FROM drafting_jobs WHERE id = ?",
    "medchron_jobs": "SELECT matter_id FROM medchron_jobs WHERE id = ?",
    "demand_jobs": "SELECT matter_id FROM demand_jobs WHERE id = ?",
    "records_jobs": "SELECT matter_id FROM records_jobs WHERE job_id = ?",
}


def _lane_row(db_path: str, job_id: str, lookup: dict[str, str]) -> tuple[Any, ...]:
    """The first lane ledger's row for ``job_id`` (each statement run only where its table exists, so a wrong
    column is an error, never read as "no such job"); () when no ledger holds it."""
    conn = sqlite3.connect(db_path, timeout=5.0)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, statement in lookup.items():
            if table in tables:
                row = conn.execute(statement, (job_id,)).fetchone()
                if row is not None:
                    return tuple(row)
    finally:
        conn.close()
    return ()


def read_open(db_path: str, owed_id: str) -> sqlite3.Row:
    """The open hand-over row the workspace's; Refused otherwise."""
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM smd_owed WHERE id = ?", (_owed_id(owed_id),)).fetchone()
    finally:
        conn.close()
    if row is None or not row["reason"]:
        raise Refused("no_such_row", "there is no hand-over row with that id")
    if row["closed_at"] is not None:
        raise Refused("already_delivered", "the row is closed")
    if row["taker"] != handover.TAKER_WORKSPACE:
        raise Refused("not_the_workspaces", "the row went back to SMD")
    return row


def _claim(db_path: str, owed_id: str) -> None:
    """The workspace's first read is its claim: the thread it works from ends at this moment."""
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute("UPDATE smd_owed SET claimed_at = ? WHERE id = ? AND claimed_at = ''", (_iso_utc(), owed_id))
    finally:
        conn.close()


def read_row(db_path: str, owed_id: str) -> dict[str, Any]:
    """The open hand-over row the workspace works from, claimed. Refused unless open and the workspace's."""
    read_open(db_path, owed_id)
    _claim(db_path, owed_id)
    row = read_open(db_path, owed_id)
    env = _envelope(row["envelope_json"])
    return {
        "id": row["id"],
        "kind": row["kind"],
        "reason": row["reason"],
        "refusal_code": row["refusal_code"],
        "request_ref": row["request_ref"],
        "document_class": row["document_class"],
        "matter_number": row["matter_number"],
        "deadline_at": row["deadline_at"],
        "request_graph_id": row["request_graph_id"],
        "conversation_id": row["conversation_id"],
        "claimed_at": row["claimed_at"],
        "envelope": env,
        # A row with no settled matter may be answered, never filed to (the design's section 2).
        "matter_id": _matter_id(db_path, env),
        "delivered": _delivered_files(db_path, env, str(row["document_class"] or ""), str(row["id"])),
    }


def stage(db_path: str, owed_id: str) -> dict[str, Any]:
    """The open row marked staged for SMD's check, once, its deadline moved to the staged one. Raises Refused."""
    row = read_open(db_path, owed_id)
    if row["staged_at"]:
        return {"ok": True, "staged": False, "staged_at": row["staged_at"], "deadline_at": row["deadline_at"]}
    now = handover.stamp(datetime.now(timezone.utc))
    due = handover.stamp(datetime.now(timezone.utc) + handover.STAGED_DEADLINE)
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE smd_owed SET staged_at = ?, deadline_at = ? WHERE id = ? AND staged_at = '' "
                "AND closed_at IS NULL AND taker = ?",
                (now, due, row["id"], handover.TAKER_WORKSPACE),
            )
    finally:
        conn.close()
    return {"ok": True, "staged": True, "staged_at": now, "deadline_at": due}


def _files(raw: Any) -> list[dict[str, Any]]:
    out = []
    for f in raw if isinstance(raw, list) else []:
        if not isinstance(f, dict) or not str(f.get("file_id") or "").strip():
            raise Refused("unproven_filing", "every filed document carries the file id it was read back under")
        size = f.get("bytes")
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0 or not _SHA.match(str(f.get("sha256"))):
            raise Refused("unproven_filing", "every filed document carries its read-back size and sha256")
        out.append(
            {
                "file_id": str(f["file_id"]),
                "name": str(f.get("name") or ""),
                "bytes": size,
                "sha256": str(f["sha256"]),
                **({"revises": str(f["revises"])} if f.get("revises") else {}),
            }
        )
    return out


#: The lane of a firm job request whose delivery debits the chronology page allowance (job_intake ``LANES``).
CHRONOLOGY_LANE = "medchron"
#: Who wrote the debit row in ``medchron_jobs``: a chronology delivered through a hand-over.
HANDOVER_REQUESTER = "workspace-handover"


def _chron_pages(chron: Any) -> tuple[dict[str, Any], dict[str, list[int]], list[str]]:
    """(covered sets, pages read per covered file, covered files none of whose pages was read) of a hand-over's
    chronology record, checked as the recipe's delivery checks them (jobs/medchron/deliver_by_smd.py
    ``_read_pages``): every covered file read on a page or named unread, every file read covered."""
    if not isinstance(chron, dict) or not isinstance(chron.get("covered"), dict):
        raise Refused("chronology_not_recorded", "a chronology's delivery carries its covered set and pages read")
    covered = chron["covered"]
    read: dict[str, list[int]] = {}
    for item in chron.get("read") or []:
        fid = str((item or {}).get("file_id") or "") if isinstance(item, dict) else ""
        pages = item.get("pages") if isinstance(item, dict) else None
        ok = (
            isinstance(pages, list)
            and pages
            and all(isinstance(p, int) and not isinstance(p, bool) and p > 0 for p in pages)
        )
        if not fid or not ok or fid in read:
            raise Refused("chronology_bad_record", "each read file is named once with its pages")
        read[fid] = sorted(set(pages))
    unread = [str(x) for x in chron.get("covered_unread") or []]
    want = {str(x) for x in covered.get("covered") or []}
    if set(read) - want or want - set(read) - set(unread) or set(unread) & set(read):
        raise Refused("chronology_bad_record", "the pages read and the covered set name different files")
    return covered, read, unread


def _chron_debit(conn: sqlite3.Connection, db_path: str, row: sqlite3.Row, owed_id: str, now: str, chron: Any) -> None:
    """The chronology's page debit and covered set, as the recipe's delivery records them: one ``delivered`` row
    in ``medchron_jobs`` with ``pages_debit`` (``medchron_debits._DEBITS_SQL``: its pages use the cycle it is
    delivered in) and this delivery's covered set (``covered_json``, which the next update reads its delta
    from). What an earlier delivery on the matter already covered is dropped, so it is never paid twice. Once
    per hand-over row: its digest names the row."""
    from .medchron_coverage import validate_covered
    from .medchron_ledger import MedchronLedger, digest

    covered, read, unread = _chron_pages(chron)
    env = _envelope(row["envelope_json"])
    matter = _matter_id(db_path, env)
    if not matter:
        raise Refused("chronology_no_matter", "a chronology is debited on its matter")
    ledger = MedchronLedger(db_path)
    before = set((ledger.delivered_coverage(matter) or {}).get("covered_document_ids") or [])
    sets = {k: sorted(str(x) for x in covered.get(k) or [] if str(x) not in before) for k in ("covered", "uncovered")}
    read = {k: v for k, v in read.items() if k not in before}
    unread = [x for x in unread if x not in before]
    try:
        payload = validate_covered({**sets, "pulled": len(sets["covered"]) + len(sets["uncovered"])})
    except ValueError as exc:
        raise Refused("chronology_bad_record", str(exc)) from exc
    descriptor = digest({"handover": owed_id})
    delivery = {"by": "workrunner", "handover": owed_id, "pages_read": {k: len(v) for k, v in read.items()}}
    if unread:
        delivery["covered_unread"] = sorted(unread)
    conn.execute(
        "INSERT INTO medchron_jobs (id, created_at, updated_at, state, matter_id, matter_number, requester, "
        "request_ref, envelope_digest, work_digest, documents, pages, cents, reason, delivery_json, covered_json, "
        "pages_debit) SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1 "
        "WHERE NOT EXISTS (SELECT 1 FROM medchron_jobs WHERE envelope_digest = ?)",
        (
            _ulid_new(),
            now,
            now,
            "delivered",
            matter,
            str(row["matter_number"] or ""),
            HANDOVER_REQUESTER,
            str(row["request_ref"] or ""),
            descriptor,
            descriptor,
            len(read),
            sum(len(v) for v in read.values()),
            0,
            f"handover_delivered:{owed_id}",
            json.dumps(delivery, sort_keys=True),
            payload,
            descriptor,
        ),
    )


def _ulid_new() -> str:
    from .audit_ledger import _ulid

    return _ulid()


def deliver(
    db_path: str,
    append: Callable[[dict[str, Any]], Any] | None,
    owed_id: str,
    form: str,
    files: Any,
    answer: Any,
    chronology: Any = None,
) -> dict[str, Any]:
    """Record the row delivered and close it, once. Raises Refused; ``already_delivered`` is an answer.

    A chronology request's document delivery (the row's lane ``medchron``) also records the chronology's page
    debit and covered set (:func:`_chron_debit`) in the same transaction; one without them is refused before
    anything is written, so no chronology reaches the firm off the page allowance."""
    owed_id = _owed_id(owed_id)
    proven = _files(files)
    if form != "answer" and not proven:
        raise Refused("nothing_filed", "a document delivery files at least one document")
    try:
        text = handover_reply.compose(form, proven, answer if isinstance(answer, list) else [])
    except handover_reply.Unworded as exc:
        raise Refused("unworded", str(exc)) from exc
    debits = False
    conn = _connect(db_path)
    try:
        lane = conn.execute("SELECT envelope_json FROM smd_owed WHERE id = ?", (owed_id,)).fetchone()
    finally:
        conn.close()
    if lane is not None and form != "answer" and _envelope(lane["envelope_json"]).get("lane") == CHRONOLOGY_LANE:
        _chron_pages(chronology)  # refused here, before any write, when the record is missing or malformed
        from .medchron_ledger import MedchronLedger

        MedchronLedger(db_path)  # its table and columns, before the transaction that writes the debit
        debits = True
    conn = _connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT closed_at, taker, reason, envelope_json, matter_number, request_ref FROM smd_owed WHERE id = ?",
            (owed_id,),
        ).fetchone()
        if row is None or not row["reason"]:
            conn.rollback()
            raise Refused("no_such_row", "there is no hand-over row with that id")
        if row["closed_at"] is not None:
            conn.rollback()
            return {"ok": True, "delivered": False, "code": "already_delivered"}
        if row["taker"] != handover.TAKER_WORKSPACE:
            conn.rollback()
            raise Refused("not_the_workspaces", "the row went back to SMD")
        now = _iso_utc()
        conn.execute(
            "INSERT INTO handover_deliveries (owed_id, delivered_at, form, files_json, text) VALUES (?,?,?,?,?)",
            (owed_id, now, form, json.dumps(proven, sort_keys=True), text),
        )
        conn.execute(
            "UPDATE smd_owed SET closed_at = ?, closed_why = ? WHERE id = ?", (now, "handover_delivered", owed_id)
        )
        if debits:
            _chron_debit(conn, db_path, row, owed_id, now, chronology)
        _cover(conn, owed_id, now)
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "delivered": True}


def _cover(conn: sqlite3.Connection, owed_id: str, now: str) -> None:
    """A later email in the same thread that arrived before the claim was read with the thread and answered by
    this delivery: its own row, still waiting, is closed as covered (the design's section 2). One that opened
    after the claim stays: it waits its turn (the tick offers it once this row has ended)."""
    row = conn.execute("SELECT conversation_id, claimed_at FROM smd_owed WHERE id = ?", (owed_id,)).fetchone()
    if row is None or not row["conversation_id"] or not row["claimed_at"]:
        return
    conn.execute(
        "UPDATE smd_owed SET closed_at = ?, closed_why = ? WHERE conversation_id = ? AND id != ? AND reason != '' "
        "AND taker = ? AND closed_at IS NULL AND claimed_at = '' AND created_at <= ?",
        (
            now,
            f"handover_covered:{owed_id}",
            row["conversation_id"],
            owed_id,
            handover.TAKER_WORKSPACE,
            row["claimed_at"],
        ),
    )


#: The lane ledgers a workspace job's request is found in by the job's id, each one literal statement: the
#: request email, the matter's number ("" where the lane keeps none) and its delivery record (NULL where none).
JOB_LOOKUP: dict[str, str] = {
    "drafting_jobs": "SELECT request_ref, matter_number, delivery_json, 0 FROM drafting_jobs WHERE id = ?",
    "medchron_jobs": "SELECT request_ref, matter_number, delivery_json, 0 FROM medchron_jobs WHERE id = ?",
    "demand_jobs": "SELECT request_ref, matter_number, delivery_json, 0 FROM demand_jobs WHERE id = ?",
    "records_jobs": "SELECT request_ref, '', delivery_json, 0 FROM records_jobs WHERE job_id = ?",
    "litigation_jobs": "SELECT request_ref, '', delivery_json, 0 FROM litigation_jobs WHERE id = ?",
    # SMD's always: a negotiation watch enters offers and emails the firm per offer, and a note sends SMD's own
    # words; neither keeps a record that tells nothing was sent, so neither is ever handed over (fails closed).
    "negotiation_jobs": "SELECT request_ref, '', NULL, 1 FROM negotiation_jobs WHERE id = ?",
    "note_jobs": "SELECT request_ref, '', NULL, 1 FROM note_jobs WHERE id = ?",
}


def _job_request(db_path: str, job_id: str) -> tuple[str, str, bool]:
    """(request email, matter number, filed or SMD's alone) of a seat job by its id, from whichever lane ledger
    has it; ("", "", False) when none does."""
    row = _lane_row(db_path, job_id, JOB_LOOKUP)
    if not row:
        return "", "", False
    return str(row[0] or ""), str(row[1] or ""), bool(row[3]) or handover.filed({"delivery_json": row[2]})


def _handed(db_path: str, request_ref: str) -> str:
    """``open`` when the email's hand-over row is open with the workspace, ``ended`` when it has one in any
    other state (delivered, or back with SMD and paged), else ""."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT taker, closed_at FROM smd_owed WHERE request_ref = ? AND reason != '' LIMIT 1", (request_ref,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return ""
    return "open" if row["taker"] == handover.TAKER_WORKSPACE and row["closed_at"] is None else "ended"


def open_stop(
    db_path: str,
    append: Callable[[dict[str, Any]], Any] | None,
    *,
    job_id: str,
    kind: str,
    stop_code: str,
    request_ref: str = "",
    matter_number: str = "",
) -> bool:
    """Row g: a job the workspace ran that ended held opens a hand-over row by the one rule
    (``handover.hands_over``, its reason ``job_stopped`` on). The request and the matter are the job's own,
    read from its lane's ledger when the workspace does not name them. False, so SMD is told as before, when
    the stop is SMD's alone, the job filed something, the email's hand-over already ended (one per email: a
    could-not is final), or the row could not be written. True when the email's row is open with the
    workspace, new or already (no second hand-over for one request)."""
    from . import smd_owed

    if kind == handover.GENERAL_KIND or not _KIND.match(kind) or not _ULID.match(job_id):
        return False
    try:
        found_ref, found_number, filed = _job_request(db_path, job_id)
    except sqlite3.Error:
        return False  # the job's ledger could not be read: SMD is mailed, never a hand-over on a guess
    request_ref, matter_number = request_ref or found_ref, matter_number or found_number
    if not request_ref or filed or not handover.reason_for(handover.KIND_WORKSPACE_STOPPED, stop_code):
        return False
    state = _handed(db_path, request_ref)
    if state:
        return state == "open"
    detail = f"{kind} job {job_id} for matter {matter_number or '(none named)'} stopped on the workspace: {stop_code}"
    if not smd_owed.record(
        db_path,
        append,
        handover.KIND_WORKSPACE_STOPPED,
        request_ref,
        detail,
        page=False,
        document_class=kind,
        matter_number=matter_number,
        refusal_code=stop_code,
        envelope={"job_id": job_id, "kind": kind},
    ):
        return False
    return _handed(db_path, request_ref) == "open"


class HandoverLedger:
    """The bound reply's view of a hand-over (``reply_binding`` kind ``handover_job``): one row per
    delivered hand-over, its reply marked once."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def read(self, owed_id: str) -> dict[str, Any] | None:
        conn = _connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT o.id, o.request_ref, o.matter_number, o.taker, o.closed_at, o.reason, o.created_at, "
                "d.form, d.text, d.files_json, "
                "d.delivered_at, d.reply_sent_at, d.reply_key FROM smd_owed o LEFT JOIN handover_deliveries d ON d.owed_id = o.id "
                "WHERE o.id = ? AND o.reason != ''",
                (owed_id,),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        delivered = row["text"] is not None
        return {
            "id": row["id"],
            # Never "held": a held row is replyable on other lanes; a hand-over back with SMD has no reply.
            "state": "delivered" if delivered else ("could_not" if row["taker"] == handover.TAKER_SMD else "running"),
            "attempt": 1,
            "request_ref": row["request_ref"],
            # No requester column: the reply goes to the sender of the email the seat recorded
            # (reply_binding reads it from the mailbox and still holds it to inbound_allow_from).
            "requester": "",
            "matter_number": row["matter_number"],
            "form": row["form"],
            "text": row["text"] or "",
            "reply_sent_at": row["reply_sent_at"],
            # A reply this mailbox sent in the thread after the delivery refuses the bound one
            # (thread_answered.after_finish): a person already answered. A request handed over because
            # nothing answered it counts from the request's own arrival (``since_request``: the binding
            # puts the email's received time here), so any reply to it, the seat's late one or a hand reply,
            # refuses the workspace's; the row's opening stands in when that time cannot be read.
            "updated_at": (row["created_at"] if row["reason"] == handover.NO_REPLY else row["delivered_at"]) or "",
            "since_request": row["reason"] == handover.NO_REPLY,
        }

    def mark_replied(self, owed_id: str, key: str = "reply") -> bool:
        conn = _connect(self.db_path)
        try:
            cur = conn.execute(
                "UPDATE handover_deliveries SET reply_sent_at = ?, reply_key = ? WHERE owed_id = ? AND "
                "(reply_key IS NULL OR reply_key != ?)",
                (_iso_utc(), key, owed_id, key),
            )
            conn.commit()
            return cur.rowcount == 1
        finally:
            conn.close()

    def unmark_replied(self, owed_id: str, key: str) -> None:
        conn = _connect(self.db_path)
        try:
            conn.execute(
                "UPDATE handover_deliveries SET reply_sent_at = NULL, reply_key = NULL WHERE owed_id = ? AND reply_key = ?",
                (owed_id, key),
            )
            conn.commit()
        finally:
            conn.close()


# -- the verbs (root only) ---------------------------------------------------------------------------


def _db(broker: BrokerContext) -> str:
    if not broker.audit_db_path:
        raise ValueError("no audit database on this broker")
    return str(broker.audit_db_path)


def _append(broker: BrokerContext) -> Callable[[dict[str, Any]], Any] | None:
    return broker.ledger.append if broker.ledger is not None else None


def _answer(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return fn()
    except Refused as exc:
        return {"ok": False, "error": exc.code}


def verb(broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    db = _db(broker)
    if action == "handover_row":
        owed = str(request.get("owed_id") or "")
        if broker.msgraph is not None:
            from . import handover_mail

            try:
                handover_mail.fill(db, handover_mail.resolver(broker.msgraph))
            except Exception:  # noqa: BLE001 - the row is answered all the same; its ids are filled later
                pass
        return _answer(lambda: {"ok": True, "row": read_row(db, owed)})
    if action == "handover_mail":
        if broker.msgraph is None:
            return {"ok": False, "error": "no_mailbox"}
        from . import handover_mail

        ops = broker.msgraph
        return _answer(lambda: handover_mail.mail(db, ops, str(request.get("owed_id") or "")))
    if action == "handover_deliver":
        return _answer(
            lambda: deliver(
                db,
                _append(broker),
                str(request.get("owed_id") or ""),
                str(request.get("form") or ""),
                request.get("files"),
                request.get("answer"),
                request.get("chronology"),
            )
        )
    if action == "handover_end":
        code = str(request.get("code") or "")
        if code not in handover.COULD_NOT or code == "deadline":
            return {"ok": False, "error": "not_a_could_not_code"}
        return _answer(
            lambda: {
                "ok": True,
                "ended": handover.end_could_not(db, _append(broker), _owed_id(request.get("owed_id")), code),
            }
        )
    if action == "handover_stage":
        return _answer(lambda: stage(db, str(request.get("owed_id") or "")))
    if action == "handover_stop_open":
        opened = open_stop(
            db,
            _append(broker),
            job_id=str(request.get("job_id") or ""),
            kind=str(request.get("kind") or ""),
            stop_code=str(request.get("stop_code") or ""),
            request_ref=str(request.get("request_ref") or ""),
            matter_number=str(request.get("matter_number") or ""),
        )
        return {"ok": True, "opened": opened}
    raise ValueError(f"unknown hand-over verb {action}")


__all__ = [
    "VERBS",
    "HandoverLedger",
    "Refused",
    "deliver",
    "open_stop",
    "read_open",
    "read_row",
    "stage",
    "verb",
]
