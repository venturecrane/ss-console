"""A firm person's task request goes straight to the firm's workspace (the Captain, 2026-12-15).

When a firm email asks for a task (a draft, a demand, a chronology, papers from a file), the Operator does not start its
own task. The model turn picks the kind of work as it does today and calls that kind's submit, and the kind's handler
runs its SAFEGUARDS (the Named Administrator, the skill and class enabled, the allowance, the filing
target). Its routing checks (the duplicate, the task already underway, the revision routing, a revision that
filed part) do not run while handing (:func:`handing`): a request they refused reached no one (2026-12-15),
and the runner's agent judges what is new, a repeat, or already being done. Only where it would write its
task, its ledger calls :func:`at_create`, which stops the write (rolled back, no queue file) and the broker opens
the email's handed request row for the firm's workspace instead (kind :data:`handover.KIND_JOB_REQUEST`, reason
:data:`handover.REQUEST`). A safeguard's refusal is the kind's own answer, unchanged, and opens no row (bug
review of PR #4664, 2026-12-15: the row had opened before those checks). The workspace
takes the row from there: the workspace's Coordinator claims it and leaves one task for the workspace
(ops-machine/bin/ops-supervisor), which does the work by judgment. A second email asking for the same work (the
same kind of work, matter and class, in the same thread) while that row is open and not yet claimed is added to it
(:func:`attach`); otherwise it opens its own row, as every email does on a kind of work that answers the asker alone.
A litigation submit also leaves the envelope its checks accepted, on the row it opens, on the Operator's own matter.
AN EMAIL IS ONE REQUEST: with ``tasks`` in the seat's ``handed_options`` its row keeps every ask its checks accepted as
a task, whatever its kind or matter (:func:`_add_task`). Off, a row holds one kind of work (:func:`_join`).

ONE SWITCH, per seat: ``request`` in ``handed_reasons`` in the seat's root-owned kind-proofs.yaml
(:func:`handover.switched_on`, the switch every handed request reason has). Off, absent or unreadable: today's
path exactly.

Only a submit from the GATEWAY (the model turn of the email that asked) is passed on. Root's submits (SMD on
the seat, the firm's workspace) and scheduled submits (never the gateway's) are untouched, and so is a litigation
request that acts on the firm's records (``litigation_report.ACTS``), whose ledger never calls :func:`at_create`.
A plain question the Operator answers itself never calls a submit, so it never reaches here.

The answer the kind's tool reads: ``accepted`` false, ``code`` :data:`CODE`, ``handed_to_workspace`` true,
``smd_told`` false, and ``whole_email`` true where the seat's ``handed_options`` holds it
(:func:`handed_answer`). Each kind's tool says nothing to the firm about the request on that answer (``say:
"none"``): the first thing the firm receives is the result (silence reads as working). A request that can neither
open its email's row nor join it (:func:`_join`) is SMD's, once (:func:`_smds`), whatever it asks for. With the
switch off, the kind's own handler writes its task as before. Ids and codes only (Law 15).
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

from records_contract import both_names

from . import handed, handed_tasks, work_kinds, records_owed, smd_owed
from .broker_context import BrokerContext

logger = logging.getLogger(__name__)

#: The kinds of work whose submit a firm email makes, by their submit verb: each kind of work that writes a request card
#: (operator/contracts/work-kinds.yaml ``request_card``). A kind of work that also runs on a schedule is one of them:
#: its scheduled submit is never the gateway's.
WORK_KINDS: dict[str, str] = {f"{work_kind}_task_submit": work_kind for work_kind in work_kinds.REQUEST_CARD_KINDS}
CODE = "handed_to_workspace"

Handler = Callable[[BrokerContext, str, dict[str, Any], int, "int | None"], dict[str, Any]]

#: Set only while a gateway's task submit runs with ``request`` on (:func:`straight_to_workspace`).
_HANDING: contextvars.ContextVar[bool] = contextvars.ContextVar("task_intake_handing", default=False)


class Handed(Exception):
    """A kind's ledger reached its task's write with every check passed: the request goes to the workspace.
    ``found``: what the kind's own request parsing settled that the row keeps (a revision's ``revise_of``, the
    delivered task its routing found), ids only. ``submitted``: the whole envelope the kind's checks accepted, for a
    kind of work whose program the workspace runs from it."""

    def __init__(self, found: dict[str, str] | None = None, submitted: dict[str, Any] | None = None) -> None:
        super().__init__("handed")
        self.found = dict(found or {})
        self.submitted = submitted


#: Where a row's envelope keeps every ``Handed.submitted`` of its email, in the order accepted: ``{"id", "envelope"}``
#: each, the id its own row's in the kind's ledger, the envelope as the kind's check returned it.
SUBMITTED = "submitted"


#: What a kind of work may hand on with :class:`Handed`, each with the shape it must have: a revision's ``revise_of``
#: (a task id), and ``matter_id``, the matter id the kind's own envelope check accepted (the row keeps it as its
#: matter's id, so the workspace never reads a checked request as having no matter).
FOUND_KEYS = {
    "revise_of": re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$"),
    "matter_id": re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"),
}


def handing() -> bool:
    """Whether a gateway's task request is being passed to the workspace (:func:`straight_to_workspace`). While it
    is, a kind of work runs only its safeguards (who may ask, the kind of work and class switched on, the allowance, the
    filing target) and skips its routing checks: the duplicate, the task already underway, the revision routing, the
    revision that filed part. The runner's agent reads the thread and the matter and judges what is new, a
    repeat, or already being done (2026-12-15: a second memo on a matter with a memo open was refused underway
    and reached no one)."""
    return _HANDING.get()


def routing(answer: Any, refusal: type) -> Any:
    """A kind's routing answer (a revision's routing), except that a routing refusal of a request being passed to
    the firm's workspace (:func:`handing`) is no answer: routing is not a safeguard, and the workspace's agent
    reads the thread and what was filed."""
    return None if handing() and isinstance(answer, refusal) else answer


def at_create(
    conn: sqlite3.Connection | None = None,
    found: dict[str, Any] | None = None,
    submitted: dict[str, Any] | None = None,
) -> None:
    """Called by each request kind's ledger at the one point it writes its task. Under a gateway's submit with
    ``request`` on, the write is rolled back and :class:`Handed` raised, carrying ``found`` (a revision's
    ``revise_of``) and ``submitted``; anywhere else, nothing."""
    if not _HANDING.get():
        return
    if conn is not None:
        conn.rollback()
    kept = {k: str(v) for k, v in (found or {}).items() if k in FOUND_KEYS and FOUND_KEYS[k].match(str(v or ""))}
    raise Handed(kept, submitted)


#: Where each kind's tool writes the request email's RFC id, who asked, and the matter, in the order read. The
#: tools write the same facts under two spellings: the records tool (hermes-smd-tasks/records.py) as
#: ``internet_message_id``, ``requester`` and ``matter_id`` (a number as written, or an id), the litigation tool
#: as ``message_ref`` (read last: the records tool's own ``message_ref`` is the mailbox's id), every other kind's
#: as ``request_ref``, ``requested_by`` and ``matter`` ``{id, number}``. Read here, once, for every kind of work (the
#: 12-15 miss: a records request was read as having no email id, so it took the seat's own route).
REF_KEYS = ("request_ref", "internet_message_id", "message_ref")
SENDER_KEYS = ("requested_by", "requester")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


@dataclass(frozen=True)
class Asked:
    """A submit envelope's request, whatever kind of work wrote it: the email's RFC id, who asked, the request's own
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
    """The one reader of a kind's submit envelope (see :data:`REF_KEYS`)."""
    matter = envelope.get("matter")
    if isinstance(matter, dict):
        mid, number = str(matter.get("id") or "").strip(), " ".join(str(matter.get("number") or "").split())
    else:
        raw = " ".join(str(envelope.get("matter_id") or "").split())
        mid, number = (raw.lower(), "") if _UUID.match(raw) else ("", raw)
    return Asked(
        ref=smd_owed.email_ref(_first(envelope, REF_KEYS)),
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
    """Whether this submit is a gateway's task request that may be passed on (the switch on, a message id)."""
    envelope = request.get("envelope")
    if action not in WORK_KINDS or peer_pid != broker.gateway_pid or not isinstance(envelope, dict):
        return False
    return bool(smd_owed._MESSAGE_ID.match(asked(envelope).ref)) and handed.REQUEST in handed.switched_on()


def hand(
    broker: BrokerContext,
    action: str,
    request: dict[str, Any],
    found: dict[str, str] | None = None,
    submitted: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The answer to a submit :func:`_passes` let through, its kind of work having passed every check: on its email's
    handed request row, opened or joined, or SMD's. ``found``: what the kind's routing settled (``Handed.found``);
    ``submitted``: ``Handed.submitted``."""
    work_kind, got = WORK_KINDS[action], asked(request["envelope"])
    ref = got.ref
    # What the workspace reads back with the row (handover_return.row): the kind of work (its kind and cap there), the
    # matter the turn named (its id and number, or only its number, as the records tool gives it), and
    # the request's words should the mailbox not give them.
    found = dict(found or {})
    checked_id = found.pop("matter_id", "")
    kept: dict[str, Any] = {"work_kind": work_kind, **found}
    mid, number = got.matter_id or checked_id, got.matter_number
    if submitted is not None:  # a list spans the firm's matters: its row is on the one its checks file it to
        mid, number = submitted["file_to_matter_id"], submitted["file_to_matter_number"]
    if mid or number:
        kept["matter"] = {"id": mid, "number": number}
    if got.words.strip():
        kept["request_text"] = got.words
    if work_kind == "drafting" and not got.document_class and (off := _refused_classes(broker.audit_db_path, ref)):
        kept["not_switched_on"] = off  # this email's listed kinds refused as switched off: not for this row
    task = {**_block(submitted or {}), "work_kind": work_kind, "matter_id": mid or None}
    task.update({k: v for k, v in (("matter_number", number), ("document_class", got.document_class)) if v})
    if handed.tasks_on():
        kept[handed.TASKS] = [task]
    elif submitted is not None:
        kept[SUBMITTED] = [{k: task[k] for k in ("id", "envelope")}]
    on = _join(broker.audit_db_path, ref, submitted, task, kept)
    if on is None and submitted is None and attach(broker.audit_db_path, work_kind, got, kept, _threads(broker)):
        on = True

    # An owed item a refused earlier submit of this email recorded reads as "SMD has this email by hand". The
    # kind's own accept closes the items its task answers (smd_owed.close_for_task): the row closes the same ones,
    # in its own transaction, and only if it is written (``close_first``).
    envelope = request["envelope"]
    matter = envelope.get("matter") if isinstance(envelope.get("matter"), dict) else {}
    if on is None and smd_owed.record(
        broker.audit_db_path,
        None,
        handed.KIND_JOB_REQUEST,
        ref,
        f"a firm person's {work_kind} request, passed to the workspace at intake",
        page=False,
        close_first=(work_kind, got.document_class, str(matter.get("number") or "")),
        document_class=got.document_class,
        matter_number=number,
        envelope=kept,
    ):
        # Another call may have opened the email's row meanwhile.
        on = _join(broker.audit_db_path, ref, submitted, task, kept)
    if not on:
        return _smds(broker, work_kind, got)
    logger.info("task_intake: %s for %s handed to the workspace", work_kind, ref[-16:])
    return handed_answer()


def _smds(broker: BrokerContext, work_kind: str, got: Asked) -> dict[str, Any]:
    """The one answer to work its email's row does not hold: SMD's item, once (``records_owed.owe``), and silence."""
    append = broker.ledger.append if broker.ledger is not None else None
    told = records_owed.owe(broker.audit_db_path, append, got.ref, "", got.matter_number, beside=f"{work_kind} work")
    return {"ok": True, "accepted": False, "code": records_owed.WITH_SMD, "smd_told": told}


def _block(envelope: dict[str, Any]) -> dict[str, Any]:
    return {"id": smd_owed._ulid(), "envelope": envelope}


def _ask(envelope: dict[str, Any]) -> tuple[Any, ...]:
    """What tells one ask of an email from another: the report, its cases and its workbooks."""
    return envelope.get("report"), envelope.get("scope"), envelope.get("workbooks")


def blocks(envelope: dict[str, Any]) -> list[dict[str, Any]]:
    """The tasks of a row whose checks accepted a whole envelope, for a program the workspace runs from it."""
    return [t for t in handed.tasks_of(envelope) if t["envelope"]]


def _same(held: dict[str, Any], task: dict[str, Any]) -> bool:
    """Whether a task already held is this ask: its kind, its document class, the envelope accepted for it, and its
    matter, an id against an id or a number against a number. Any doubt is a new task."""
    one, other = ((t["matter_id"], t.get("matter_number")) for t in (held, task))
    on_it = one == other or any(a and a == b for a, b in zip(one, other, strict=True))
    ask, new = ((t["work_kind"], t.get("document_class"), _ask(t["envelope"])) for t in (held, task))
    return on_it and ask == new


def _add_task(conn: sqlite3.Connection, row: sqlite3.Row, ref: str, task: dict[str, Any], kept: dict[str, Any]) -> bool:
    """One more task on the row, unless it has it already; False when the row takes no more (its result is staged, it
    ended, or a person has it), or answers another email while this kind of work goes to its asker alone.

    One that is now the task the agents read (``handover_tasks.read``) goes ahead of the rest, and the row takes its kind
    and matter (``kept``, as its own row would hold)."""
    env = _json(row["envelope_json"])
    held = handed.tasks_of(env)
    if not task["matter_id"] and (number := task.get("matter_number")):  # a number another ask gave with its id
        task["matter_id"] = next(
            (t["matter_id"] for t in held if t["matter_id"] and t.get("matter_number") == number), None
        )
    if any(_same(t, task) for t in held):
        return True
    if row["taker"] != handed.TAKER_WORKSPACE or row["closed_at"] or row["staged_at"]:
        return False
    if row["request_ref"] != ref and task["work_kind"] in work_kinds.REPLY_TO_ASKER_ONLY_KINDS:
        return False
    tasks = [*held, task]
    if handed_tasks.read(tasks) is task:
        tasks, env = [task, *held], {**{k: v for k, v in env.items() if k != "matter"}, **kept}
        conn.execute(
            "UPDATE smd_owed SET matter_number = ?, document_class = ? WHERE id = ?",
            (task.get("matter_number", ""), task.get("document_class", ""), row["id"]),
        )
    _write(conn, row["id"], {**env, handed.TASKS: tasks})
    conn.commit()
    return True


def _join(
    db_path: str | None,
    ref: str,
    submitted: dict[str, Any] | None,
    task: dict[str, Any] | None = None,
    kept: dict[str, Any] | None = None,
) -> bool | None:
    """Whether the email's handed request row holds this submit; None when the email has no row. A row's agent reads its
    whole email, so other work is on it already (one email lives in exactly one row, 2026-12-15), except on a row of
    lists, which is on the Operator's own matter and made from its accepted envelopes alone. A list (``submitted``)
    is put on such a row while the workspace has yet to claim it; the same ask twice is there once.

    With the seat's ``tasks`` option on, none of that: ``task`` is one more on the row (:func:`_add_task`)."""
    if not db_path:
        return None
    try:
        conn = smd_owed._connect(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT * FROM smd_owed WHERE reason != '' AND (request_ref = ? OR (closed_at IS NULL AND taker = ?)) "
                "ORDER BY request_ref != ?",
                (ref, handed.TAKER_WORKSPACE, ref),
            )
            row = next((r for r in rows if _holds(r, ref)), None)
            if row is None:
                return None
            if task and handed.tasks_on():
                return _add_task(conn, row, ref, task, kept or {})
            env = _json(row["envelope_json"])
            lists = blocks(env)
            if submitted is None:
                return not lists
            if any(_ask(b["envelope"]) == _ask(submitted) for b in lists):
                return True
            if not lists or row["taker"] != handed.TAKER_WORKSPACE or row["closed_at"] or row["claimed_at"]:
                return False
            if handed.TASKS in env:
                return False  # written before the option went off
            env[SUBMITTED] = [*lists, _block(submitted)]
            _write(conn, row["id"], env)
            conn.commit()
            return True
        finally:
            conn.close()  # what was not committed is rolled back
    except sqlite3.Error:
        logger.exception("task_intake: the row of %s could not be read", ref[-16:])
        return None


def _write(conn: sqlite3.Connection, owed_id: str, env: dict[str, Any]) -> None:
    conn.execute(
        "UPDATE smd_owed SET envelope_json = ? WHERE id = ?",
        (json.dumps(both_names.stored(env), sort_keys=True), owed_id),
    )


def handed_answer() -> dict[str, Any]:
    """The answer a handed request's kind reads; with the seat's ``whole_email`` option on
    (:func:`handover.whole_email_on`) it says so, and the seat holds the whole email for the workspace. The row's
    seat-turn mark is the seat's to set, by its own call naming the email it holds (``seat_note.verb``): the
    kind's request is not always the turn's email, so the broker never marks it here."""
    whole = {"whole_email": True} if handed.whole_email_on() else {}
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


def attach(db_path: str | None, work_kind: str, got: Asked, kept: dict[str, Any], threads: Threads | None) -> bool:
    """A second email asking for the same work, added to the first's row (its envelope's :data:`ALSO`) so one task
    does the request and one reply answers it. Only while that row is open, the workspace's and NOT YET CLAIMED
    (a claimed row's work has begun from what it read, and an email added since would never be read), only for
    the same kind of work, matter and document class, and only in the same email thread (``threads``: the row's
    ``conversation_id``, else its email's, against this email's). True when added; False opens its own row as
    before (no such row, no thread to compare, or the mailbox could not say). A kind of work whose reply goes to the
    person who asked alone (``REPLY_TO_ASKER_ONLY_KINDS``) adds no other email: the papers one person asked for would go
    to another, and the one who asked would get nothing. An email already on a row never reaches here
    (:func:`_join`)."""
    matter = str((kept.get("matter") or {}).get("id") or "") or got.matter_number
    if not db_path:
        return False
    try:
        conn = smd_owed._connect(db_path)
        try:
            rows = conn.execute(
                "SELECT id, request_ref, envelope_json, conversation_id, claimed_at, kind, document_class"
                " FROM smd_owed WHERE reason = ? AND taker = ? AND closed_at IS NULL ORDER BY created_at",
                (handed.REQUEST, handed.TAKER_WORKSPACE),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    if work_kind in work_kinds.REPLY_TO_ASKER_ONLY_KINDS or not matter or threads is None:
        return False
    mine: frozenset[str] | None = None
    for r in rows:
        env = _json(r["envelope_json"])
        m = env.get("matter")
        if (
            r["claimed_at"] != ""
            or r["kind"] != handed.KIND_JOB_REQUEST
            or r["document_class"] != got.document_class
            or env.get("work_kind") != work_kind
            or any(t["work_kind"] in work_kinds.REPLY_TO_ASKER_ONLY_KINDS for t in handed.tasks_of(env))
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
    """Whether handed request ``row`` holds email ``ref``: as its request, or added to it (its envelope's
    :data:`ALSO`)."""
    if row["request_ref"] == ref:
        return True
    also = _json(row["envelope_json"]).get(ALSO)
    return isinstance(also, list) and any(isinstance(a, dict) and a.get("request_ref") == ref for a in also)


def _json(raw: Any) -> dict[str, Any]:
    return both_names.read_text(raw)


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
        _write(conn, owed_id, env)
        conn.commit()
        return True
    except sqlite3.Error:
        conn.rollback()
        return False
    finally:
        conn.close()


def straight_to_workspace(handler: Handler) -> Handler:
    """``handler`` with a gateway's task submit passed to the workspace at its task's write (see the module)."""

    @functools.wraps(handler)
    def wrapped(
        broker: BrokerContext, action: str, request: dict[str, Any], peer_pid: int, peer_uid: int | None
    ) -> dict[str, Any]:
        if not _passes(broker, action, request, peer_pid):
            return handler(broker, action, request, peer_pid, peer_uid)
        token = _HANDING.set(True)
        passed = None
        try:
            out = handler(broker, action, request, peer_pid, peer_uid)
        except Handed as reached:
            passed = reached
        finally:
            _HANDING.reset(token)
        if passed is not None:
            return hand(broker, action, request, passed.found, passed.submitted)
        got = asked(request["envelope"])
        # A safeguard's refusal is the kind's own answer. One that names another task is its ledger's: beside a
        # handed request row nobody would be told of it.
        if out.get("task_id") and not out["accepted"] and _join(broker.audit_db_path, got.ref, None) is not None:
            return _smds(broker, WORK_KINDS[action], got)
        return out

    return wrapped


__all__ = [
    "ALSO", "CODE", "WORK_KINDS", "Asked", "Handed", "asked", "at_create", "attach", "blocks", "hand", "handed_answer",
    "handing", "routing",
    "straight_to_workspace",
]  # fmt: skip
