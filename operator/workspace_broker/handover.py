"""The hand-over row, the seat's half (docs/plans/document-deliverables/map.md).

Where the seat would write "SMD owes this" for a stop on the allow-list below,
the broker marks that same ``smd_owed`` row as a HAND-OVER row: ``taker`` is
``workspace``, ``reason`` names why, and ``deadline_at`` is when the seat ends
it if nothing has delivered it. Nothing on the workspace takes a row yet, and
nothing here is said to the firm: the person hears what he hears today.

THE ALLOW-LIST (:data:`ADMITS`). ``(source, stop code) -> reason``, where the
source is the ``smd_owed`` kind the stop is recorded under and the code is its
refusal code (the kind itself when it carries none). A stop not listed takes
today's path exactly. A job's stop is never listed here: who finishes it is
declared where the stop is defined (``stop_owners.py``, below).

THE SWITCH (:func:`switched_on`). ``handed_reasons`` in the seat's
root-owned ``kind-proofs.yaml``, read beside ``work_kind_takers``. A reason not
listed there never opens a row. Absent or unreadable: off. A seat whose firm's
workspace runner is held (``workrunner.enabled_kinds`` empty in
``ops-machine/workspaces.json``) may list none:
``ops-machine/tests/test_workrunner_kinds_built.py`` refuses the merge.

ONE ROW PER EMAIL. A partial unique index on the request email over hand-over
rows. A second admitted stop for the same email opens nothing and answers that
SMD was told. An open item SMD has for a part of the email does not keep it
from being handed over (2026-12-30): it says that SMD is on that part, never who
sends the email's reply, and the row's note names it (``email_handed.smds_parts``). A row
ended could-not (:func:`end_could_not`) is final for that email: it goes back
to SMD (``taker`` ``smd``), stays open and listed, and pages at once.

THE SEAT'S CLOCK (:func:`sweep`). Each lane daemon's tick on the seat asks the
broker (verb ``handed_sweep``, root only) to end every open hand-over row
past ``deadline_at`` with ``could_not:deadline``, paged through today's page
(``proof:smd_owed``), whether or not the workspace or smd-ops is alive.

A REQUEST NOTHING ANSWERED (:data:`KIND_NO_REPLY`). The seat's request cards decide a request has no
reply and no job after 30 minutes (``shared/request_cards.py``). With ``no_reply`` on, the gateway's ticker
asks the broker (verb ``smd_owed_record``, kind ``request_no_reply``) to open a hand-over row for that
email instead of sending SMD the alarm; only a row opened (or already open) stops the alarm. Its opening
pages nobody; its could-not and its deadline page, as every row's do. Two answers are refused both ways:
any reply to that email since it arrived, or one nobody can place, refuses the workspace's at send
(``handover_return.HandedLedger`` ``since_request``, through ``thread_answered``), and once the
workspace's bound reply is out, a late plain reply of the seat's to the same email is refused by the
broker (``transmit_verbs.msgraph`` ``reply_unless_bound``).

A JOB REQUEST AT INTAKE (:data:`KIND_JOB_REQUEST`, reason :data:`REQUEST`, 12-15). With ``request`` on, a
firm person's job request is passed to the workspace when the model turn submits it, before any lane job is
queued (``task_intake.py``): the email's hand-over row is opened instead, and no job runs on the seat. Its
opening pages nobody; its could-not and its deadline page, as every row's do.

A TURN THAT HANDS ITS EMAIL OVER (:data:`KIND_HANDED`, 2026-12-30). The Operator's turn calls one tool with a note
of what is left (``email_handed.hand_over_email``). The email's row is opened, or the note is added to the one it has; with
the reason off, or that row already ended, the email is SMD's own item with the note, and SMD is told once. While the
item is open the broker refuses a reply of the seat's to that email (:func:`handed`, ``transmit_verbs.msgraph``).

THE WHOLE EMAIL (:func:`whole_email_on`, 2026-12-22). ``whole_email`` in ``handed_options`` in the same
file: a handed job request's answer says so (``task_intake.hand``), and the seat then sends nothing of its own
on that email, keeping its closing text as a note on the row (``seat_note``, ``seat_note.py``) for the lead's
one reply; and a turn still reading the matter past the seat's bound (overlay ``shared/whole_email.py``) may
open the email's ``no_reply`` row before the turn ends. It needs ``request`` and ``no_reply`` on beside it
(:data:`WHOLE_EMAIL_NEEDS`). Off, absent, unreadable or without both: today's path exactly.

A JOB THAT ENDED HELD OR FAILED (:func:`on_job_ended`; the drafting, chronology
and demand lanes' record verbs, and the firm's workspace through
``handed_stop_open``). ONE RULE (:func:`hands_over`, 12-14, declared in
``stop_owners.py``): with ``job_stopped`` on, a stop a kind declares
``owner = "workspace"`` opens a hand-over row of kind ``<lane>_job_stopped``
(``workspace_job_stopped`` from the workspace) naming the job, unless the job
already filed something or the reason comes from a filing stage (a correction
is SMD's, never a fresh do). Everything else, a seat reason no kind declares
included, is SMD's. Its opening
pages nobody (the ended job already reaches SMD through the triage, as
today); its could-not and its deadline page.

Ids and codes only (Law 15).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping

from . import email_ref, work_kind_takers, litigation_handed, stop_owners
from .broker_context import BrokerContext

logger = logging.getLogger(__name__)

#: The reasons a row is handed over for (the design's section 1).
CHANGE_TO_FILED = "change_to_filed"
COULD_NOT_REPLY = "could_not_reply"
UNFAMILIAR_REQUEST = "unfamiliar_request"
TASK_STOPPED = "job_stopped"
NO_REPLY = "no_reply"
#: A firm person's job request, passed to the workspace at intake, before any lane job (task_intake.py).
REQUEST = "request"
REASONS = frozenset({CHANGE_TO_FILED, COULD_NOT_REPLY, UNFAMILIAR_REQUEST, TASK_STOPPED, NO_REPLY, REQUEST})
#: The ``smd_owed`` kind a request nothing answered is handed over under (written only as a hand-over row).
KIND_NO_REPLY = "request_no_reply"
#: The ``smd_owed`` kind an email the Operator's turn handed over is recorded under (``email_handed.hand_over_email``).
KIND_HANDED = "email_handed"
#: The ``smd_owed`` kind a job request passed on at intake is handed over under (written only as a hand-over row).
KIND_JOB_REQUEST = "job_request"
#: The ``smd_owed`` kind a job of each lane that ended held or failed is handed over under.
KIND_TASK_STOPPED = "drafting_job_stopped"
KIND_MEDCHRON_STOPPED = "medchron_job_stopped"
KIND_DEMAND_STOPPED = "demand_job_stopped"
#: Row g (the design's section 1): a job the firm's WORKSPACE ran that ended held on a stop :func:`hands_over`
#: admits (``document_deliverables/support/handover_stops.py``), opened by the workspace through ``handed_stop_open``
#: (``handover_return.py``). Never a job of the general kind itself (:data:`GENERAL_KIND`).
KIND_WORKSPACE_STOPPED = "workspace_job_stopped"
GENERAL_KIND = "as_asked"
TASK_KINDS: dict[str, str] = {
    "drafting": KIND_TASK_STOPPED,
    "medchron": KIND_MEDCHRON_STOPPED,
    "demand": KIND_DEMAND_STOPPED,
}
#: Each lane's delivered jobs, one literal statement per stopped kind (a delivered job answers its row).
DELIVERED_SQL: dict[str, str] = {
    KIND_TASK_STOPPED: "SELECT id FROM drafting_tasks WHERE state='delivered'",
    KIND_MEDCHRON_STOPPED: "SELECT id FROM medchron_tasks WHERE state='delivered'",
    KIND_DEMAND_STOPPED: "SELECT id FROM demand_tasks WHERE state='delivered'",
}

#: THE ALLOW-LIST: ``(source, stop code) -> (reason, why it is the workspace's to finish)``, for the stops
#: that are not a job's: the design's rows a, b, c, d and h, widened on the census of the client seat (186
#: endings since 11-06, read 12-09). Row e (a connector's format refusal) reaches no seat record today.
ADMITS: dict[tuple[str, str], tuple[str, str]] = {
    # a: a change to documents already filed, refused by the broker's routing (drafting_route.py).
    ("drafting_refused", "prior_filed_by_smd"): (CHANGE_TO_FILED, "a change to documents SMD filed by hand"),
    ("drafting_refused", "prior_several_drafts"): (CHANGE_TO_FILED, "a change naming one of several delivered drafts"),
    ("drafting_refused", "prior_exhibits_by_smd"): (CHANGE_TO_FILED, "a change to a delivery with filed exhibits"),
    ("drafting_refused", "revision_underway"): (CHANGE_TO_FILED, "a change behind a revision still running"),
    # b: an addition to a draft whose job had ended failed (smd_owed.owe_addition).
    ("drafting_addition", "drafting_addition"): (CHANGE_TO_FILED, "an addition to a draft whose job had stopped"),
    # c: a reply stamped could-not (shared/reply_could_not.py), recorded by the reply plugin.
    ("reply_not_fulfilled", "looking_into"): (COULD_NOT_REPLY, "the Operator said it would look into it"),
    ("reply_not_fulfilled", "product_limit"): (COULD_NOT_REPLY, "a limit of the Operator's own, not the firm's"),
    ("reply_not_fulfilled", "cannot_attach"): (COULD_NOT_REPLY, "it could not attach what was asked for"),
    ("reply_not_fulfilled", "cannot_access"): (COULD_NOT_REPLY, "it could not open what was asked for"),
    ("reply_not_fulfilled", "cannot_complete"): (COULD_NOT_REPLY, "it could not finish what was asked"),
    # The turn left the email, or a part of it, to someone else (overlay ``turn_over.hand_over``).
    (KIND_HANDED, KIND_HANDED): (COULD_NOT_REPLY, "the Operator's turn handed the email over"),
    # d: a question the help guide does not answer.
    ("help_question", "help_question"): (UNFAMILIAR_REQUEST, "a question the help guide does not answer"),
    # h: a request with no reply and no job at the no-reply alarm (shared/request_cards.py NO_REPLY_AFTER).
    (KIND_NO_REPLY, KIND_NO_REPLY): (NO_REPLY, "nothing answered the request and no job took it"),
    # i: a firm person's job request, passed to the workspace at intake (task_intake.py, 12-15).
    (KIND_JOB_REQUEST, KIND_JOB_REQUEST): (REQUEST, "a firm person's job request, passed on at intake"),
    # f and g: a job of any lane that ended held or failed, on the seat or on the firm's workspace, is not
    # listed here: every such stop hands over by the one rule, :func:`hands_over` (12-14).
}

TAKER_WORKSPACE = "workspace"
TAKER_SMD = "smd"
#: Room for two of the workspace's walls (the design's section 5, proposed); and how long after the workspace last
#: read a row it is still taken to be working on it (``handover_settle.claim``).
DEADLINE = timedelta(hours=3)
#: A JOB REQUEST's row (reason :data:`REQUEST`): the whole job is done on the workspace, so its row needs room
#: for the longest kind's own wall there (each kind's ``[limits] wall_s``, else the work runner's general wall,
#: ``document_deliverables/support/seat_job.py`` ``WALL_S``, 7 hours, which no kind overrides today), plus the claim and
#: the stage. The workspace stops its worker at the kind's wall or this deadline, whichever comes first
#: (``document_deliverables/support/handover_worker.py`` ``STOP_BY``, bin/ops-monitor). Bug review of PR #4664: with
#: :data:`DEADLINE` a chronology or demand was swept could-not mid-run and could never be filed.
REQUEST_DEADLINE = timedelta(hours=12)
#: A row the workspace finished and STAGED for SMD's check (document_deliverables/support/handover_staged.py): its deadline
#: moves to this long from the staging (``handover_settle.stage``), so the 3-hour clock never ends a result that
#: is only waiting on the check. The hourly triage pages while it waits past an hour (bin/lib/work_health_owed.py).
STAGED_DEADLINE = timedelta(hours=72)
#: The codes a hand-over ends could-not with: the workspace's closed list, and the seat's deadline.
COULD_NOT = frozenset(
    {
        "not_clear_what_is_asked",
        "matter_not_settled",
        "needs_firm_input",
        "no_library_example",
        "outside_the_file",
        "legal_judgment_needed",
        "inputs_unreadable",
        # Code's own endings on the workspace (the as_asked kind.toml's stops).
        "change_not_proven",
        "check_blocked",
        "answer_not_found",
        "cost_limit",
        "work_not_finished",
        "deadline",
    }
)
#: The switch's key in the seat's kind-proofs.yaml, by its known name (``both_names.SWITCHES``; the file says ``handed_reasons``).
SWITCH_KEY = "handover_reasons"
#: How a hand-over is made, beside the reasons (``tasks.work_kind_proof.HANDED_OPTIONS``, kept in step by a test).
OPTIONS_KEY = "handover_options"
WHOLE_EMAIL = "whole_email"
#: A request keeps every ask of its email as a task of its own (:func:`tasks_of`; ``task_intake.hand`` writes them).
TASKS = "tasks"
OPTIONS = frozenset({WHOLE_EMAIL, TASKS})
#: The one task of a row that holds none of its own, by the id the workspace gives it too.
FIRST_TASK = "first"
#: The reasons the whole email needs on beside it (``tasks.work_kind_proof.WHOLE_EMAIL_NEEDS``, which refuses a file
#: without them): a hand-edited file with either missing reads as the option off.
WHOLE_EMAIL_NEEDS = frozenset({REQUEST, NO_REPLY})

#: Each column and the one statement that adds it to a table made before it.
COLUMNS = {
    "taker": "ALTER TABLE smd_owed ADD COLUMN taker TEXT NOT NULL DEFAULT ''",
    "reason": "ALTER TABLE smd_owed ADD COLUMN reason TEXT NOT NULL DEFAULT ''",
    "deadline_at": "ALTER TABLE smd_owed ADD COLUMN deadline_at TEXT NOT NULL DEFAULT ''",
    # The request email by its Graph id and its thread, resolved by the broker (handover_mail.fill): ids only.
    "request_graph_id": "ALTER TABLE smd_owed ADD COLUMN request_graph_id TEXT NOT NULL DEFAULT ''",
    "conversation_id": "ALTER TABLE smd_owed ADD COLUMN conversation_id TEXT NOT NULL DEFAULT ''",
    # When the workspace first read the row (its claim): the thread it works from ends there.
    "claimed_at": "ALTER TABLE smd_owed ADD COLUMN claimed_at TEXT NOT NULL DEFAULT ''",
    # When the workspace staged its finished result for SMD's check (``handover_settle.stage``).
    "staged_at": "ALTER TABLE smd_owed ADD COLUMN staged_at TEXT NOT NULL DEFAULT ''",
    "hold_at": "ALTER TABLE smd_owed ADD COLUMN hold_at TEXT NOT NULL DEFAULT ''",
}
INDEX_SQL = "CREATE UNIQUE INDEX IF NOT EXISTS smd_owed_handover_email ON smd_owed (request_ref) WHERE reason != ''"
_STAMP = "%Y-%m-%dT%H:%M:%S."
_REASON_HEAD = re.compile(r"^[a-z0-9_.-]+")

VERBS: tuple[str, ...] = ("handed_sweep",)


def ensure(conn: sqlite3.Connection) -> None:
    """The three columns and the one-row-per-email index, on a table made before them."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(smd_owed)")}
    for name, statement in COLUMNS.items():
        if name not in have:
            conn.execute(statement)
    conn.execute(INDEX_SQL)


def switched_on() -> frozenset[str]:
    """The reasons this seat hands over; unknown names switch nothing on."""
    return frozenset(work_kind_takers.authored_list(SWITCH_KEY)) & REASONS


def whole_email_on() -> bool:
    """Whether this seat hands over the whole email (see the module); off when absent, unreadable, or without
    both reasons it needs (:data:`WHOLE_EMAIL_NEEDS`) switched on."""
    return WHOLE_EMAIL in work_kind_takers.authored_list(OPTIONS_KEY) and WHOLE_EMAIL_NEEDS <= switched_on()


def tasks_on() -> bool:
    """Whether this seat keeps every ask of an email on its row; off, it holds one kind of work, as before."""
    return TASKS in work_kind_takers.authored_list(OPTIONS_KEY)


def tasks_of(env: Mapping[str, Any]) -> list[dict[str, Any]]:
    """THE ONE READER of a row's tasks, each an ask the seat's own checks accepted: ``{"id", "lane", "matter_id",
    "envelope"}``, with ``matter_number`` where the ask gave one. A row written before tasks holds one for each
    envelope its checks accepted, or one for the whole row, on the row's matter (never the seat's guess at it)."""
    from . import smd_owed

    if TASKS in env:
        return list(env[TASKS])
    matter = env.get("matter") if env.get(smd_owed.SET_BY) != smd_owed.INFERRED else None
    matter = matter if isinstance(matter, dict) else {}
    on = {"lane": str(env.get("lane") or ""), "matter_id": str(matter.get("id") or "") or None}
    if matter.get("number"):
        on["matter_number"] = str(matter["number"])
    return [{**on, **block} for block in env.get("submitted") or [{"id": FIRST_TASK, "envelope": {}}]]


#: THE FILING FAMILY, one home for the seat and the workspace (``document_deliverables/support/handover_stops.py`` reads it):
#: an ending or reason of a filing, upload or delivery stage, or of a filing whose outcome is unknown. Whether
#: anything reached the matter is yes or cannot be told, so it fails closed: SMD's, for a correction or a read of
#: the matter, never a fresh do. Matched on the code's start (``upload: ...``, ``filing_send_unknown``,
#: ``deliver_<error>``, ``stop_<error>`` after a filing) and on a stage named anywhere in a reason
#: (``internal_mark_in_file: upload: ...``).
FILING_PREFIXES: tuple[str, ...] = (
    "filing_",
    "filed",
    "upload",
    "deliver_",
    "delivered",
    "already_delivered",
    "finish_in_progress",
    "finisher_",
    "readback",
    "effect_unknown",
    "revision_partly_filed",
    "sent_unanswered",
    "redo_refused",
    "stop_",
)
_STAGE_IN_REASON = re.compile(r"\b(upload|update_upload|deliver|filing):")


def filing_stage(text: str) -> bool:
    """Whether an ending or a seat reason comes from a filing, upload or delivery stage (see FILING_PREFIXES)."""
    text = str(text or "").strip().removeprefix("workrunner_")
    return text.startswith(FILING_PREFIXES) or bool(_STAGE_IN_REASON.search(text))


def hands_over(code: str) -> bool:
    """THE ONE RULE for a job that ended held or failed, in any lane, on the seat or on the firm's workspace
    (12-14): only a stop a kind declares ``owner = "workspace"`` goes to the workspace (``stop_owners.py``, the
    same function the workspace calls). A stop declared ``smd``, a code no kind declares (``held_for_smd``,
    ``held_for_smd_discarded``, a runner or machinery code), and any filing stage's code are SMD's. Whether the
    job already filed something is the caller's check (``on_job_ended``, ``handover_stops.route``)."""
    return stop_owners.hands_over(code) and not filing_stage(code)


#: The ``smd_owed`` kinds a stopped job is recorded under: each takes :func:`hands_over`, not the allow-list.
STOPPED_KINDS = frozenset({*TASK_KINDS.values(), KIND_WORKSPACE_STOPPED})


def admitted(source: str, code: str) -> bool:
    """Whether ``(source, code)`` hands over by its kind, whatever the seat's switch says."""
    return hands_over(code) if source in STOPPED_KINDS else (source, code) in ADMITS


def reason_for(source: str, code: str) -> str:
    """The reason ``(source, code)`` is handed over for on this seat, or "" (today's path)."""
    if source in STOPPED_KINDS:
        reason = TASK_STOPPED if hands_over(code) else ""
    else:
        reason = ADMITS.get((source, code), ("", ""))[0]
    return reason if reason and reason in switched_on() else ""


def deadline_from(now: datetime | None = None, reason: str = "") -> str:
    """A new hand-over row's deadline: :data:`REQUEST_DEADLINE` for a job request, else :data:`DEADLINE`."""
    return _stamp((now or datetime.now(timezone.utc)) + (REQUEST_DEADLINE if reason == REQUEST else DEADLINE))


def _stamp(dt: datetime) -> str:
    dt = dt.astimezone(timezone.utc)
    return dt.strftime(_STAMP) + f"{dt.microsecond // 1000:03d}Z"


def held_for(conn: sqlite3.Connection, request_ref: str, graph_id: str = "") -> bool:
    """Whether the email already has a hand-over row (any state). A row the seat answered itself holds nothing: its
    reason is emptied at its close (``seat_note.answered``), which also takes it out of :data:`INDEX_SQL`."""
    return any(r["reason"] for r in email_ref.of_email(conn, request_ref, graph_id))


def handed(db_path: str | None, transport_id: str) -> bool:
    """Whether the turn handed over the email the transport calls ``transport_id``, and that is still open. A store
    that cannot be read holds no reply back: the seat's own record of the hand-over still does."""
    from . import smd_owed

    if not (db_path and transport_id):
        return False
    try:
        conn = smd_owed._connect(db_path)
        try:
            rows = email_ref.of_email(conn, "", transport_id)
            return any(r["kind"] == KIND_HANDED and r["closed_at"] is None for r in rows)
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("handover: whether an email was handed over could not be read")
        return False


def filed(row: Mapping[str, Any]) -> bool:
    """Whether a job's row records a document already filed (its ``delivery_json`` names one): such a stop
    needs a correction, which is SMD's, never a fresh do by the workspace. Unreadable counts as filed."""
    raw = row.get("delivery_json")
    if not raw:
        return False
    try:
        found = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return True
    return not isinstance(found, dict) or bool(found.get("files"))


def on_task_ended(db_path: str | None, row: Mapping[str, Any], lane: str = "drafting") -> bool:
    """A job of ``lane`` (drafting, medchron, demand) ended held or failed: open its hand-over row
    when its stop is admitted and that reason is on. True only when a row was opened. Never raises."""
    from . import smd_owed  # imports this module: read at call time

    head = _REASON_HEAD.match(str(row.get("reason") or ""))
    code = head.group(0) if head else ""
    ref = str(row.get("request_ref") or "")
    kind = TASK_KINDS.get(lane, "")
    if not db_path or not ref or not row.get("id") or not kind or not reason_for(kind, code) or filed(row):
        return False
    if filing_stage(str(row.get("reason") or "")):
        return False  # a filing stage's ending: whether anything reached the matter is unknown, so SMD's
    klass, number, task = (
        str(row.get("document_class") or ""),
        str(row.get("matter_number") or ""),
        str(row.get("id") or ""),
    )
    detail = f"{klass or lane} job {task} for matter {number or '(none named)'} stopped: {code}"
    return smd_owed.record(
        db_path,
        None,
        kind,
        ref,
        detail,
        page=False,
        document_class=klass,
        matter_number=number,
        refusal_code=code,
        envelope={"job_id": task},
    )


def end_could_not(db_path: str, append: Callable[[dict[str, Any]], Any] | None, owed_id: str, code: str) -> bool:
    """End an open hand-over row could-not: it goes back to SMD, stays open and listed, and pages
    once. True only when this call ended it and its page landed; a page that did not land puts the
    row back, so the next sweep tries again."""
    from . import smd_owed

    if code not in COULD_NOT:
        raise ValueError(f"code must be one of {sorted(COULD_NOT)}")
    conn = smd_owed._connect(db_path)
    try:
        with conn:
            found = conn.execute(
                "SELECT kind, request_ref, detail FROM smd_owed WHERE id=? AND taker=? AND closed_at IS NULL",
                (owed_id, TAKER_WORKSPACE),
            ).fetchone()
            moved = (
                found is not None
                and conn.execute(
                    "UPDATE smd_owed SET taker=? WHERE id=? AND taker=?", (TAKER_SMD, owed_id, TAKER_WORKSPACE)
                ).rowcount
                == 1
            )
            if moved:
                litigation_handed.end(conn, owed_id, stamp(datetime.now(timezone.utc)), ())
    finally:
        conn.close()
    if not moved:
        return False
    detail = f"handed to the firm's workspace and not finished: could_not:{code}; {found['detail']}"
    try:
        landed = bool(append and append(smd_owed.alert_row(found["kind"], owed_id, found["request_ref"], detail)))
    except Exception:  # an unlanded page is retried, never lost
        logger.exception("handover: the could-not page for %s did not land", owed_id)
        landed = False
    if not landed:
        _put_back(db_path, owed_id)
    return landed


def _put_back(db_path: str, owed_id: str) -> None:
    from . import smd_owed

    conn = smd_owed._connect(db_path)
    try:
        with conn:
            conn.execute("UPDATE smd_owed SET taker=? WHERE id=? AND taker=?", (TAKER_WORKSPACE, owed_id, TAKER_SMD))
            litigation_handed.reopen(conn, owed_id)
    finally:
        conn.close()


def sweep(db_path: str, append: Callable[[dict[str, Any]], Any] | None, now: datetime | None = None) -> list[str]:
    """End every open hand-over row past its deadline (the open read's rows: one whose job was
    delivered meanwhile is not open), paged. Returns the ids ended."""
    from . import smd_owed

    due = _stamp(now or datetime.now(timezone.utc))
    rows = smd_owed.open_items(db_path)["owed"]
    late = [
        str(r["id"])
        for r in rows
        if r.get("taker") == TAKER_WORKSPACE
        and r.get("deadline_at")
        and str(r["deadline_at"]) <= due
        and not r.get("hold_at")  # it waits on the firm's yes, and its deadline starts when it is released
    ]
    return [owed_id for owed_id in late if end_could_not(db_path, append, owed_id, "deadline")]


def sweep_verb(
    broker: BrokerContext, _action: str, _request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``handed_sweep``: the seat's clock, asked by each lane daemon's tick (root only)."""
    if not broker.audit_db_path:
        raise ValueError("no audit database on this broker")
    ledger = broker.ledger
    if broker.msgraph is not None:
        from . import handover_mail

        try:
            handover_mail.fill(broker.audit_db_path, handover_mail.resolver(broker.msgraph))
        except Exception:  # never stops the clock: the ids are filled on a later sweep
            logger.exception("handover: the request ids could not be filled")
    from . import drafting_usage_mail

    drafting_usage_mail.tick(broker)
    _ops_reconcile(broker)
    return {"ok": True, "ended": sweep(broker.audit_db_path, ledger.append if ledger is not None else None)}


def _ops_reconcile(broker: BrokerContext) -> None:
    """The operations requests' pass with the mailbox in hand (``ops_owed.py``): an ask answered by SMD's note
    in its thread is closed. The lane tick is the broker's clock that holds the mailbox."""
    establishment = getattr(broker, "establishment", None)
    pending = getattr(establishment, "pending", None)
    if pending is None:
        return
    from . import msgraph_lookup, ops_owed

    ops = broker.msgraph
    threads = (lambda ref: msgraph_lookup.conversation_ids(ops, ref)) if ops is not None else None
    ledger = broker.ledger
    try:
        ops_owed.reconcile(
            pending._db_path, ledger.append if ledger is not None else None, pending.close_ops_by_smd, threads
        )
    except Exception:  # never stops the clock
        logger.exception("handover: the operations requests could not be reconciled")


def row_values(reason: str, opened: datetime | None = None) -> tuple[str, str, str]:
    """``(taker, reason, deadline_at)`` for a new row: a hand-over's, or today's empty three.
    ``opened`` is the row's own opening instant, so its deadline is exactly its reason's deadline after it."""
    return (TAKER_WORKSPACE, reason, deadline_from(opened, reason)) if reason else ("", "", "")


def stamp(dt: datetime) -> str:
    """A row timestamp in the ledger's form (milliseconds, Z)."""
    return _stamp(dt)


__all__ = [
    "ADMITS",
    "COULD_NOT",
    "DEADLINE",
    "GENERAL_KIND",
    "KIND_TASK_STOPPED",
    "KIND_JOB_REQUEST",
    "KIND_NO_REPLY",
    "KIND_WORKSPACE_STOPPED",
    "NO_REPLY",
    "OPTIONS",
    "OPTIONS_KEY",
    "REQUEST",
    "REQUEST_DEADLINE",
    "REASONS",
    "SWITCH_KEY",
    "end_could_not",
    "filed",
    "filing_stage",
    "FILING_PREFIXES",
    "ensure",
    "handed",
    "held_for",
    "on_task_ended",
    "reason_for",
    "row_values",
    "switched_on",
    "sweep",
    "TASKS",
    "WHOLE_EMAIL",
    "tasks_of",
    "tasks_on",
    "whole_email_on",
    "admitted",
    "hands_over",
    "STOPPED_KINDS",
    "sweep_verb",
]
