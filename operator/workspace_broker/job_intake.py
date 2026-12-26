"""A firm person's job request goes straight to the firm's workspace (the Captain, 2026-12-15).

When a firm email asks for a job (a draft, a demand, a chronology, papers from a file), the Operator does not start its
own job. The model turn picks the lane as it does today and calls that lane's submit, and the lane's handler
runs its SAFEGUARDS (the Named Administrator, the skill and class enabled, the allowance, the filing
target). Its routing checks (the duplicate, the job already underway, the revision routing, a revision that
filed part) do not run while handing (:func:`handing`): a request they refused reached no one (2026-12-15),
and the job runner's agent judges what is new, a repeat, or already being done. Only where it would write its
job, its ledger calls :func:`at_create`, which stops the write (rolled back, no queue file) and the broker opens
the email's hand-over row for the firm's workspace instead (kind :data:`handover.KIND_JOB_REQUEST`, reason
:data:`handover.REQUEST`). A safeguard's refusal is the lane's own answer, unchanged, and opens no row (bug
review of PR #4664, 2026-12-15: the row had opened before those checks). The workspace
takes the row from there: the work runner claims it and leaves one task for the workspace's monitor agent
(ops-machine/bin/ops-monitor), which does the work by judgment. A second email asking for the same work (the
same lane, matter and class, in the same thread) while that row is open and not yet claimed is added to it
(:func:`attach`); otherwise it opens its own row, as every email does on a lane that answers the asker alone.
A litigation submit also leaves the envelope its checks accepted, on the row it opens, on the Operator's own matter. A
row holds one kind of work: a list asked for in an email that has another kind's row, or whose lists are begun, is not
passed on (:func:`_keep_block`), and other work asked for beside a list is :func:`_beside_lists`.

ONE SWITCH, per seat: ``request`` in ``handover_reasons`` in the seat's root-owned lane-proofs.yaml
(:func:`handover.switched_on`, the switch every hand-over reason has). Off, absent or unreadable: today's
path exactly.

Only a submit from the GATEWAY (the model turn of the email that asked) is passed on. Root's submits (SMD on
the seat, the firm's workspace) and scheduled submits (never the gateway's) are untouched, and so is a litigation
request that acts on the firm's records (``litigation_report.ACTS``), whose ledger never calls :func:`at_create`.
A plain question the Operator answers itself never calls a submit, so it never reaches here.

The answer the lane's tool reads: ``accepted`` false, ``code`` :data:`CODE`, ``handed_to_workspace`` true,
``smd_told`` false, and ``whole_email`` true where the seat's ``handover_options`` holds it
(:func:`handed_answer`). Each lane's tool says nothing to the firm about the request on that answer (``say:
"none"``): the first thing the firm receives is the result (silence reads as working). When the row cannot be
opened (the switch off, SMD already owes the email by hand, the write failed), the lane's own handler runs
again as today and writes its job, so a request is never dropped. Ids and codes only (Law 15).
"""

from __future__ import annotations

import contextvars
import functools
import json
import logging
import re
import sqlite3
from dataclasses import dataclass
from typing import Any, Callable

from . import handover, job_lanes, litigation_handed, records_owed, smd_owed
from .broker_context import BrokerContext

logger = logging.getLogger(__name__)

#: The lanes whose submit a firm email makes, by their submit verb: each lane that writes a request card
#: (operator/contracts/job-lanes.yaml ``request_card``). A lane that also runs on a schedule is one of them: its
#: scheduled submit is never the gateway's.
LANES: dict[str, str] = {f"{lane}_job_submit": lane for lane in job_lanes.REQUEST_CARD_LANES}
CODE = "handed_to_workspace"

Handler = Callable[[BrokerContext, str, dict[str, Any], int, "int | None"], dict[str, Any]]

#: Set only while a gateway's job submit runs with ``request`` on (:func:`straight_to_workspace`).
_HANDING: contextvars.ContextVar[bool] = contextvars.ContextVar("job_intake_handing", default=False)


class Handed(Exception):
    """A lane's ledger reached its job's write with every check passed: the request goes to the workspace.
    ``found``: what the lane's own request parsing settled that the row keeps (a revision's ``revise_of``, the
    delivered job its routing found), ids only. ``submitted``: the whole envelope the lane's checks accepted, for a
    lane whose program the workspace runs from it."""

    def __init__(self, found: dict[str, str] | None = None, submitted: dict[str, Any] | None = None) -> None:
        super().__init__("handed")
        self.found = dict(found or {})
        self.submitted = submitted


#: Where a row's envelope keeps every ``Handed.submitted`` of its email, in the order accepted: ``{"id", "envelope"}``
#: each, the id its own row's in the lane's ledger, the envelope as the lane's check returned it.
SUBMITTED = "submitted"


#: What a lane may hand on with :class:`Handed`, each with the shape it must have: a revision's ``revise_of``
#: (a job id), and ``matter_id``, the matter id the lane's own envelope check accepted (the row keeps it as its
#: matter's id, so the workspace never reads a checked request as having no matter).
FOUND_KEYS = {
    "revise_of": re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$"),
    "matter_id": re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"),
}


def handing() -> bool:
    """Whether a gateway's job request is being passed to the workspace (:func:`straight_to_workspace`). While it
    is, a lane runs only its safeguards (who may ask, the lane and class switched on, the allowance, the filing
    target) and skips its routing checks: the duplicate, the job already underway, the revision routing, the
    revision that filed part. The job runner's agent reads the thread and the matter and judges what is new, a
    repeat, or already being done (2026-12-15: a second memo on a matter with a memo open was refused underway
    and reached no one)."""
    return _HANDING.get()


def routing(answer: Any, refusal: type) -> Any:
    """A lane's routing answer (a revision's routing), except that a routing refusal of a request being passed to
    the firm's workspace (:func:`handing`) is no answer: routing is not a safeguard, and the workspace's agent
    reads the thread and what was filed."""
    return None if handing() and isinstance(answer, refusal) else answer


def at_create(
    conn: sqlite3.Connection | None = None,
    found: dict[str, Any] | None = None,
    submitted: dict[str, Any] | None = None,
) -> None:
    """Called by each request lane's ledger at the one point it writes its job. Under a gateway's submit with
    ``request`` on, the write is rolled back and :class:`Handed` raised, carrying ``found`` (a revision's
    ``revise_of``) and ``submitted``; anywhere else, nothing."""
    if not _HANDING.get():
        return
    if conn is not None:
        conn.rollback()
    kept = {k: str(v) for k, v in (found or {}).items() if k in FOUND_KEYS and FOUND_KEYS[k].match(str(v or ""))}
    raise Handed(kept, submitted)


#: Where each lane's tool writes the request email's RFC id, who asked, and the matter, in the order read. The
#: tools write the same facts under two spellings: the records tool (hermes-smd-lanes/records.py) as
#: ``internet_message_id``, ``requester`` and ``matter_id`` (a number as written, or an id), the litigation tool
#: as ``message_ref`` (read last: the records tool's own ``message_ref`` is the mailbox's id), every other lane's
#: as ``request_ref``, ``requested_by`` and ``matter`` ``{id, number}``. Read here, once, for every lane (the
#: 12-15 miss: a records request was read as having no email id, so it took the seat's own route).
REF_KEYS = ("request_ref", "internet_message_id", "message_ref")
SENDER_KEYS = ("requested_by", "requester")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


@dataclass(frozen=True)
class Asked:
    """A lane envelope's request, whatever lane wrote it: the email's RFC id, who asked, the request's own
    words, the matter (its id and number, each "" when the envelope does not say) and the document class."""

    ref: str
    sender: str
    words: str
    matter_id: str
    matter_number: str
    document_class: str


def _first(envelope: dict[str, Any], keys: tuple[str, ...]) -> str:
    return next((str(envelope[k]).strip() for k in keys if str(envelope.get(k) or "").strip()), "")


def asked(envelope: dict[str, Any]) -> Asked:
    """The one reader of a lane's submit envelope (see :data:`REF_KEYS`)."""
    matter = envelope.get("matter")
    if isinstance(matter, dict):
        mid, number = str(matter.get("id") or "").strip(), " ".join(str(matter.get("number") or "").split())
    else:
        raw = " ".join(str(envelope.get("matter_id") or "").split())
        mid, number = (raw.lower(), "") if _UUID.match(raw) else ("", raw)
    return Asked(
        ref=_first(envelope, REF_KEYS),
        sender=_first(envelope, SENDER_KEYS),
        words=str(envelope.get("request_text") or ""),
        matter_id=mid,
        matter_number=number[:64],
        document_class=_listed(envelope.get("document_class")),
    )


def _refused_classes(db_path: str | None, ref: str) -> list[str]:
    from .drafting_unlisted import refused_classes  # the drafting ledger imports this module

    return refused_classes(db_path, ref)


def _listed(value: Any) -> str:
    """A drafting envelope's class when it is one of the listed documents, else "": a row never carries a stand-in
    (an "other" would be read as a library kind by the workspace, ``paper_slot.own``)."""
    from .drafting_unlisted import listed_class  # the drafting ledger imports this module

    return listed_class(value)


def _passes(broker: BrokerContext, action: str, request: dict[str, Any], peer_pid: int) -> bool:
    """Whether this submit is a gateway's job request that may be passed on (the switch on, a message id)."""
    envelope = request.get("envelope")
    if action not in LANES or peer_pid != broker.gateway_pid or not isinstance(envelope, dict):
        return False
    return bool(smd_owed._MESSAGE_ID.match(asked(envelope).ref)) and handover.REQUEST in handover.switched_on()


def hand(
    broker: BrokerContext,
    action: str,
    request: dict[str, Any],
    found: dict[str, str] | None = None,
    submitted: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The hand-over row opened for a submit :func:`_passes` let through, its lane having passed every check:
    the answer, or None (not opened). ``found``: what the lane's routing settled (``Handed.found``);
    ``submitted``: ``Handed.submitted``."""
    lane, got = LANES[action], asked(request["envelope"])
    ref = got.ref
    detail = f"a firm person's {lane} request, passed to the workspace at intake"
    # What the workspace reads back with the row (handover_return.row): the lane (its kind and cap there), the
    # matter the turn named (its id and number, or only its number, as the records tool gives it), and
    # the request's words should the mailbox not give them.
    found = dict(found or {})
    checked_id = found.pop("matter_id", "")
    kept: dict[str, Any] = {"lane": lane, **found}
    mid, number = got.matter_id or checked_id, got.matter_number
    if submitted is not None:  # a list spans the firm's matters: its row is on the one its checks file it to
        mid, number = submitted["file_to_matter_id"], submitted["file_to_matter_number"]
    if mid or number:
        kept["matter"] = {"id": mid, "number": number}
    if got.words.strip():
        kept["request_text"] = got.words
    if lane == "drafting" and not got.document_class and (off := _refused_classes(broker.audit_db_path, ref)):
        kept["not_switched_on"] = off  # this email's listed kinds refused as switched off: not for this row
    if submitted is not None:
        on = _keep_block(broker.audit_db_path, ref, submitted)
        if on is not None:
            return handed_answer() if on else None
        kept[SUBMITTED] = [_block(submitted)]
    elif (answer := _beside_lists(broker, lane, got, kept, detail)) is not None:
        return answer
    elif attach(broker.audit_db_path, lane, got, kept, _threads(broker)):
        logger.info("job_intake: %s for %s added to the open row on its matter", lane, ref[-16:])
        return handed_answer()

    # An owed item a refused earlier submit of this email recorded reads as "SMD has this email by hand". The
    # lane's own accept closes the items its job answers (smd_owed.close_for_job): the row closes the same ones,
    # in its own transaction, and only if it is written (``close_first``).
    envelope = request["envelope"]
    matter = envelope.get("matter") if isinstance(envelope.get("matter"), dict) else {}
    opened = smd_owed.record(
        broker.audit_db_path,
        None,
        handover.KIND_JOB_REQUEST,
        ref,
        detail,
        page=False,
        close_first=(lane, got.document_class, str(matter.get("number") or "")),
        document_class=got.document_class,
        matter_number=number,
        envelope=kept,
    )
    # An email whose row another call opened meanwhile answers ``opened`` with nothing of ours written.
    if not opened or (submitted is not None and not _keep_block(broker.audit_db_path, ref, submitted)):
        logger.info("job_intake: %s for %s not handed over; the lane takes it", lane, ref[-16:])
        return None
    logger.info("job_intake: %s for %s handed to the workspace", lane, ref[-16:])
    return handed_answer()


def _block(envelope: dict[str, Any]) -> dict[str, Any]:
    return {"id": smd_owed._ulid(), "envelope": envelope}


def _ask(envelope: dict[str, Any]) -> tuple[Any, ...]:
    """What tells one ask of an email from another: the report, its cases and its workbooks."""
    return envelope.get("report"), envelope.get("scope"), envelope.get("workbooks")


def blocks(envelope: dict[str, Any]) -> list[dict[str, Any]]:
    """A row's accepted envelopes (:data:`SUBMITTED`)."""
    return list(envelope.get(SUBMITTED) or [])


def _unclaimed(row: sqlite3.Row) -> bool:
    """Whether the workspace has yet to begin: past its claim, nothing added to the row would be made."""
    return row["taker"] == handover.TAKER_WORKSPACE and row["closed_at"] is None and not row["claimed_at"]


def _own_row(conn: sqlite3.Connection, ref: str) -> sqlite3.Row | None:
    """The hand-over row the email opened, in any state: one at most (the one-row-per-email index)."""
    found: sqlite3.Row | None = conn.execute(
        "SELECT * FROM smd_owed WHERE request_ref = ? AND reason != ''", (ref,)
    ).fetchone()
    return found


def _keep_block(db_path: str | None, ref: str, submitted: dict[str, Any]) -> bool | None:
    """The accepted envelope put on the row an earlier litigation submit of the email opened: True once it is there
    (the same ask twice is there once). None: the email has no row. False: it cannot go there, since the workspace has
    begun, or the email's row is another kind's, or the email was only added to another person's row."""
    if not db_path:
        return False
    try:
        conn = smd_owed._connect(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = _own_row(conn, ref)
            if row is None:
                held = conn.execute(
                    "SELECT * FROM smd_owed WHERE reason != '' AND closed_at IS NULL AND taker = ?",
                    (handover.TAKER_WORKSPACE,),
                )
                return False if any(_holds(r, ref) for r in held) else None
            env = _json(row["envelope_json"])
            if any(_ask(b["envelope"]) == _ask(submitted) for b in blocks(env)):
                return True
            if not (blocks(env) and _unclaimed(row)):
                return False
            env[SUBMITTED] = [*blocks(env), _block(submitted)]
            _write(conn, row["id"], env)
            conn.commit()
            return True
        finally:
            conn.close()  # what was not committed is rolled back
    except sqlite3.Error:
        return False


def _beside_lists(
    broker: BrokerContext, lane: str, got: Asked, kept: dict[str, Any], detail: str
) -> dict[str, Any] | None:
    """The answer to another kind's submit of an email whose row holds lists; None when it has no such row. A row is
    on one matter and the lists' is the Operator's own, so the two are never made from one row. Not begun and holding
    one list: the row becomes this submit's, and the list is queued as a seat job. Begun, or holding more lists than
    the seat queues for one email (one, the ledger's own rule): the lists stay, and this ask is SMD's, once."""
    db = broker.audit_db_path
    if not db:
        return None
    try:
        conn = smd_owed._connect(db)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = _own_row(conn, got.ref)
            if row is None or not (lists := blocks(_json(row["envelope_json"]))):
                return None
            given = _unclaimed(row) and len(lists) == 1
            if given:
                _become(conn, row, lane, got, kept, detail)
                conn.commit()
        finally:
            conn.close()
    except sqlite3.Error:
        given = False  # never answered "handed" on a row that could not be read
    append = broker.ledger.append if broker.ledger is not None else None
    if given:
        if not litigation_handed.queue(broker, lists[0]["envelope"]):
            records_owed.owe(db, append, got.ref, "", "", beside="a litigation list")
        return handed_answer()
    told = records_owed.owe(db, append, got.ref, "", got.matter_number, beside=f"{lane} work")
    return {"ok": True, "accepted": False, "code": records_owed.WITH_SMD, "smd_told": told}


def _become(
    conn: sqlite3.Connection, row: sqlite3.Row, lane: str, got: Asked, kept: dict[str, Any], detail: str
) -> None:
    """The row as this submit would have opened it, with what the seat's turn has marked on it since."""
    env = {k: v for k, v in _json(row["envelope_json"]).items() if k not in (SUBMITTED, "matter", "request_text")}
    number = str((kept.get("matter") or {}).get("number") or "")
    _write(conn, row["id"], {**env, **kept})
    conn.execute(
        "UPDATE smd_owed SET document_class = ?, matter_number = ?, detail = ? WHERE id = ?",
        (got.document_class, number, detail, row["id"]),
    )
    smd_owed._close_answered(conn, lane, got.ref, got.document_class, number, "handed to the workspace")


def _write(conn: sqlite3.Connection, owed_id: str, env: dict[str, Any]) -> None:
    conn.execute("UPDATE smd_owed SET envelope_json = ? WHERE id = ?", (json.dumps(env, sort_keys=True), owed_id))


def handed_answer() -> dict[str, Any]:
    """The answer a handed request's lane reads; with the seat's ``whole_email`` option on
    (:func:`handover.whole_email_on`) it says so, and the seat holds the whole email for the workspace. The row's
    seat-turn mark is the seat's to set, by its own call naming the email it holds (``seat_note.verb``): the
    lane's request is not always the turn's email, so the broker never marks it here."""
    whole = {"whole_email": True} if handover.whole_email_on() else {}
    return {"ok": True, "accepted": False, "code": CODE, "handed_to_workspace": True, "smd_told": False, **whole}


#: Where a second email on an open request is kept on that row's envelope: its RFC id and words, in order.
ALSO = "also"


Threads = Callable[[str], "frozenset[str]"]


def _threads(broker: BrokerContext) -> Threads | None:
    """The mailbox's "which thread is this email in" (msgraph_lookup ``conversation_ids``), or None without one."""
    ops = getattr(broker, "msgraph", None)
    if ops is None:
        return None
    from . import msgraph_lookup

    return lambda ref: msgraph_lookup.conversation_ids(ops, ref)


def attach(db_path: str | None, lane: str, got: Asked, kept: dict[str, Any], threads: Threads | None) -> bool:
    """A second email asking for the same work, added to the first's row (its envelope's :data:`ALSO`) so one job
    does the request and one reply answers it. Only while that row is open, the workspace's and NOT YET CLAIMED
    (a claimed row's work has begun from what it read, and an email added since would never be read), only for
    the same lane, matter and document class, and only in the same email thread (``threads``: the row's
    ``conversation_id``, else its email's, against this email's). True when added; False opens its own row as
    before (no such row, no thread to compare, or the mailbox could not say). A lane whose reply goes to the person
    who asked alone (``REPLY_TO_ASKER_ONLY_LANES``) adds no other email: the papers one person asked for would go to
    another, and the one who asked would get nothing.

    One email lives in exactly one row (2026-12-15): an email already on ANY open request row, of any lane or
    class, claimed or not, is already handed, so its second submit (a letter beside its memo) opens no second row
    whose agent would read the same email and do its work twice. That row's agent reads the whole email."""
    matter = str((kept.get("matter") or {}).get("id") or "") or got.matter_number
    if not db_path:
        return False
    try:
        conn = smd_owed._connect(db_path)
        try:
            rows = conn.execute(
                "SELECT id, request_ref, envelope_json, conversation_id, claimed_at, kind, document_class"
                " FROM smd_owed WHERE reason = ? AND taker = ? AND closed_at IS NULL ORDER BY created_at",
                (handover.REQUEST, handover.TAKER_WORKSPACE),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    if any(_holds(r, got.ref) for r in rows):  # this email is on a row already: that row's agent reads all of it
        return True
    if lane in job_lanes.REPLY_TO_ASKER_ONLY_LANES or not matter or threads is None:
        return False
    mine: frozenset[str] | None = None
    for r in rows:
        env = _json(r["envelope_json"])
        m = env.get("matter")
        if (
            r["claimed_at"] != ""
            or r["kind"] != handover.KIND_JOB_REQUEST
            or r["document_class"] != got.document_class
            or env.get("lane") != lane
            or not (isinstance(m, dict) and matter in (str(m.get("id") or ""), str(m.get("number") or "")))
        ):
            continue
        try:
            mine = threads(got.ref) if mine is None else mine
            theirs = frozenset({r["conversation_id"]}) if r["conversation_id"] else threads(r["request_ref"])
        except Exception:  # noqa: BLE001 - the mailbox could not say (any error): its own row, as before
            return False
        if mine and mine & theirs and _add(db_path, r["id"], got, kept):
            return True
    return False


def _holds(row: sqlite3.Row, ref: str) -> bool:
    """Whether hand-over ``row`` holds email ``ref``: as its request, or added to it (its envelope's :data:`ALSO`)."""
    if row["request_ref"] == ref:
        return True
    also = _json(row["envelope_json"]).get(ALSO)
    return isinstance(also, list) and any(isinstance(a, dict) and a.get("request_ref") == ref for a in also)


def _json(raw: Any) -> dict[str, Any]:
    try:
        found = json.loads(raw or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _add(db_path: str, owed_id: str, got: Asked, kept: dict[str, Any]) -> bool:
    """The email added to the row's envelope, only if the row is still open and unclaimed when written."""
    conn = smd_owed._connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT envelope_json FROM smd_owed WHERE id = ? AND closed_at IS NULL AND claimed_at = ''", (owed_id,)
        ).fetchone()
        if row is None:
            conn.rollback()
            return False
        env = _json(row["envelope_json"])
        env[ALSO] = [*(env.get(ALSO) or []), {"request_ref": got.ref, "request_text": kept.get("request_text", "")}]
        conn.execute("UPDATE smd_owed SET envelope_json = ? WHERE id = ?", (json.dumps(env, sort_keys=True), owed_id))
        conn.commit()
        return True
    except sqlite3.Error:
        conn.rollback()
        return False
    finally:
        conn.close()


def straight_to_workspace(handler: Handler) -> Handler:
    """``handler`` with a gateway's job submit passed to the workspace at its job's write (see the module)."""

    @functools.wraps(handler)
    def wrapped(
        broker: BrokerContext, action: str, request: dict[str, Any], peer_pid: int, peer_uid: int | None
    ) -> dict[str, Any]:
        if _passes(broker, action, request, peer_pid):
            token = _HANDING.set(True)
            try:
                return handler(broker, action, request, peer_pid, peer_uid)  # a refusal or underway: the lane's
            except Handed as reached:
                passed = reached
            finally:
                _HANDING.reset(token)
            out = hand(broker, action, request, passed.found, passed.submitted)
            if out is not None:
                return out
        # Not passed on, or the row could not be opened: today's path, so a request is never dropped.
        return handler(broker, action, request, peer_pid, peer_uid)

    return wrapped


__all__ = [
    "ALSO", "CODE", "LANES", "Asked", "Handed", "asked", "at_create", "attach", "blocks", "hand", "handed_answer",
    "handing", "routing",
    "straight_to_workspace",
]  # fmt: skip
