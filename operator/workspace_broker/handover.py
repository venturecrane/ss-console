"""The hand-over row, the seat's half (docs/plans/job-runner/workspace-handoff.md, piece 1).

Where the seat would write "SMD owes this" for a stop on the allow-list below,
the broker marks that same ``smd_owed`` row as a HAND-OVER row: ``taker`` is
``workspace``, ``reason`` names why, and ``deadline_at`` is when the seat ends
it if nothing has delivered it. Nothing on the workspace takes a row yet, and
nothing here is said to the firm: the person hears what he hears today.

THE ALLOW-LIST (:data:`ADMITS`). ``(source, stop code) -> reason``, where the
source is the ``smd_owed`` kind the stop is recorded under and the code is its
refusal code (the kind itself when it carries none). A stop not listed takes
today's path exactly. A job's stop is never listed here: every job the Operator
does not finish goes to the workspace (:func:`hands_over`, below).

THE SWITCH (:func:`switched_on`). ``handover_reasons`` in the seat's
root-owned ``lane-proofs.yaml``, read beside ``lane_takers``. A reason not
listed there never opens a row. Absent or unreadable: off. A seat whose firm's
workspace runner is held (``workrunner.enabled_kinds`` empty in
``ops-machine/workspaces.json``) may list none:
``ops-machine/finisher/tests/test_workrunner_kinds_built.py`` refuses the merge.

ONE ROW PER EMAIL. A partial unique index on the request email over hand-over
rows. A second admitted stop for the same email opens nothing and answers that
SMD was told. An email SMD already owes by hand is not handed over. A row
ended could-not (:func:`end_could_not`) is final for that email: it goes back
to SMD (``taker`` ``smd``), stays open and listed, and pages at once.

THE SEAT'S CLOCK (:func:`sweep`). Each lane daemon's tick on the seat asks the
broker (verb ``handover_sweep``, root only) to end every open hand-over row
past ``deadline_at`` with ``could_not:deadline``, paged through today's page
(``proof:smd_owed``), whether or not the workspace or smd-ops is alive.

A REQUEST NOTHING ANSWERED (:data:`KIND_NO_REPLY`). The seat's request cards decide a request has no
reply and no job after 30 minutes (``shared/request_cards.py``). With ``no_reply`` on, the gateway's ticker
asks the broker (verb ``smd_owed_record``, kind ``request_no_reply``) to open a hand-over row for that
email instead of sending SMD the alarm; only a row opened (or already open) stops the alarm. Its opening
pages nobody; its could-not and its deadline page, as every row's do. Two answers are refused both ways:
any reply this mailbox sent in the thread since the request arrived refuses the workspace's at send
(``handover_return.HandoverLedger`` ``since_request``, through ``thread_answered``), and once the
workspace's bound reply is out, a late plain reply of the seat's to the same email is refused by the
broker (``transmit_verbs.msgraph`` ``reply_unless_bound``).

A JOB THAT ENDED HELD OR FAILED (:func:`on_job_ended`; the drafting, chronology
and demand lanes' record verbs, and the firm's workspace through
``handover_stop_open``). ONE RULE (:func:`hands_over`, the Captain 12-14: "If
the Operator doesn't know what to do, hand it to the workspace and let the
agents there do it"): with ``job_stopped`` on, every job the Operator did not
finish, whatever its code, opens a hand-over row of kind ``<lane>_job_stopped``
(``workspace_job_stopped`` from the workspace) naming the job. The agents there
decide: whether anything was already filed or sent, a question for the firm,
an escalation to SMD. Only :data:`NOT_HANDED_OVER` is not: someone told it to
stop, or the client declined the spend. Its opening
pages nobody (the ended job already reaches SMD through the triage, as
today); its could-not and its deadline page.

Ids and codes only (Law 15).
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping

from . import lane_takers
from .broker_context import BrokerContext

logger = logging.getLogger(__name__)

#: The reasons a row is handed over for (the design's section 1).
CHANGE_TO_FILED = "change_to_filed"
COULD_NOT_REPLY = "could_not_reply"
UNFAMILIAR_REQUEST = "unfamiliar_request"
JOB_STOPPED = "job_stopped"
NO_REPLY = "no_reply"
REASONS = frozenset({CHANGE_TO_FILED, COULD_NOT_REPLY, UNFAMILIAR_REQUEST, JOB_STOPPED, NO_REPLY})
#: The ``smd_owed`` kind a request nothing answered is handed over under (written only as a hand-over row).
KIND_NO_REPLY = "request_no_reply"
#: The ``smd_owed`` kind a job of each lane that ended held or failed is handed over under.
KIND_JOB_STOPPED = "drafting_job_stopped"
KIND_MEDCHRON_STOPPED = "medchron_job_stopped"
KIND_DEMAND_STOPPED = "demand_job_stopped"
#: Row g (the design's section 1): a job the firm's WORKSPACE ran that ended held on a stop :func:`hands_over`
#: admits (``workrunner_adapters/handover_stops.py``), opened by the workspace through ``handover_stop_open``
#: (``handover_return.py``). Never a job of the general kind itself (:data:`GENERAL_KIND`).
KIND_WORKSPACE_STOPPED = "workspace_job_stopped"
GENERAL_KIND = "as_asked"
JOB_KINDS: dict[str, str] = {
    "drafting": KIND_JOB_STOPPED,
    "medchron": KIND_MEDCHRON_STOPPED,
    "demand": KIND_DEMAND_STOPPED,
}
#: Each lane's delivered jobs, one literal statement per stopped kind (a delivered job answers its row).
DELIVERED_SQL: dict[str, str] = {
    KIND_JOB_STOPPED: "SELECT id FROM drafting_jobs WHERE state='delivered'",
    KIND_MEDCHRON_STOPPED: "SELECT id FROM medchron_jobs WHERE state='delivered'",
    KIND_DEMAND_STOPPED: "SELECT id FROM demand_jobs WHERE state='delivered'",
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
    # d: a question the help guide does not answer.
    ("help_question", "help_question"): (UNFAMILIAR_REQUEST, "a question the help guide does not answer"),
    # h: a request with no reply and no job at the no-reply alarm (shared/request_cards.py NO_REPLY_AFTER).
    (KIND_NO_REPLY, KIND_NO_REPLY): (NO_REPLY, "nothing answered the request and no job took it"),
    # f and g: a job of any lane that ended held or failed, on the seat or on the firm's workspace, is not
    # listed here: every such stop hands over by the one rule, :func:`hands_over` (12-14).
}

TAKER_WORKSPACE = "workspace"
TAKER_SMD = "smd"
#: Room for two of the workspace's walls (the design's section 5, proposed).
DEADLINE = timedelta(hours=3)
#: THE ONE HOME of the could-not codes (review of #4649: two copies drifted and CI broke). The general kind's
#: agent may end with :data:`AGENT_COULD_NOT` (``packs/general/handover/result.py`` imports it); code on the
#: workspace ends with :data:`CODE_COULD_NOT` (the same module, and ``workrunner_adapters/handover_job.py``
#: through :data:`WORKSPACE_COULD_NOT`); the seat's own deadline is ``deadline``. Each side imports these; none
#: restates them.
AGENT_COULD_NOT: tuple[str, ...] = (
    "not_clear_what_is_asked",
    "matter_not_settled",
    "needs_firm_input",
    "no_library_example",
    "outside_the_file",
    "legal_judgment_needed",
    "inputs_unreadable",
)
#: Code's own endings on the workspace: a change not proven, a check that still blocked after its one re-ask, an
#: answer whose quote was not found, the cost limit reached, the run itself failed (``work_not_finished``), and
#: the job it took over already filed and answered the request (``already_answered``: nothing to redo or send), and
#: a manifest that does not hold to the documents on the matter after its one re-ask (``manifest_refused``), and
#: work filed and recorded whose one reply did not go (``reply_not_sent``: refused, nothing sent) or may not have
#: (``reply_outcome_unknown``: a send that failed or timed out may yet have gone out).
CODE_COULD_NOT: tuple[str, ...] = (
    "change_not_proven",
    "manifest_refused",
    "reply_not_sent",
    "reply_outcome_unknown",
    "check_blocked",
    "answer_not_found",
    "cost_limit",
    "work_not_finished",
    "already_answered",
)
#: The codes a sitting on the workspace may end a row with (everything but the seat's own deadline).
WORKSPACE_COULD_NOT = frozenset({*AGENT_COULD_NOT, *CODE_COULD_NOT})
COULD_NOT = frozenset({*WORKSPACE_COULD_NOT, "deadline"})
#: The switch's key in the seat's lane-proofs.yaml.
SWITCH_KEY = "handover_reasons"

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
}
INDEX_SQL = "CREATE UNIQUE INDEX IF NOT EXISTS smd_owed_handover_email ON smd_owed (request_ref) WHERE reason != ''"
_STAMP = "%Y-%m-%dT%H:%M:%S."

VERBS: tuple[str, ...] = ("handover_sweep",)


def ensure(conn: sqlite3.Connection) -> None:
    """The three columns and the one-row-per-email index, on a table made before them."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(smd_owed)")}
    for name, statement in COLUMNS.items():
        if name not in have:
            conn.execute(statement)
    conn.execute(INDEX_SQL)


def switched_on() -> frozenset[str]:
    """The reasons this seat hands over; unknown names switch nothing on."""
    return frozenset(lane_takers.authored_list(SWITCH_KEY)) & REASONS


#: The only endings that are not "the Operator does not know what to do" (the Captain, 12-14), by code: a person's
#: explicit stop or discard, a review hold a person configured, and a client's declined spend. Every other
#: ending of any job hands over.
NOT_HANDED_OVER: dict[str, str] = {
    "stop_requested": "a person asked for the job to stop",
    "stopped_by_smd": "SMD stopped the job by hand",
    "held_for_smd_discarded": "SMD discarded the held draft",
    "cost_declined": "the client chose not to go over the limit",
    # The review-before-delivery hold: a safeguard a person configured (the firm's ``review_first``), the same
    # kind of decision as a stop, not the Operator not knowing what to do.
    "held_for_smd": "held for a person to read before delivery, as configured",
    "review_held": "held for a person to read before delivery, as configured",
}


#: The runner's job states (``workrunner/core/states.py`` ``STATES``), longest first so ``waiting_client_x`` is
#: never read as ``waiting``: the seat's broker ships without the runner, so they are written here once and held
#: to the runner's own by ``workrunner_adapters/tests/test_handover_stops.py``.
RUNNER_STATES: tuple[str, ...] = (
    "waiting_approval",
    "waiting_client",
    "waiting_help",
    "could_not",
    "finished",
    "running",
    "stopped",
    "queued",
)
#: The prefix a workspace claim's held reason carries (bin/ops-workrunner-run ``workrunner_<code>``).
RUN_PREFIX = "workrunner_"


def code_of(ending: str) -> str:
    """The code an ending or a job's reason names, in every form either side writes one: ``help_<stop>``,
    ``<state>_<reason>``, ``<prefix>:<code>`` (a seat reason's ``<code>: <words>`` too; a cap's
    ``cost_limit:<setting>`` names the setting), a bare code, each with or without the claim's ``workrunner_``
    prefix. The ONE parser the seat (:func:`on_job_ended`, ``handover_return.open_stop``) and the workspace
    (``workrunner_adapters/handover_stops.py``) both read an ending with."""
    text = str(ending or "").strip()
    while text.startswith(RUN_PREFIX):
        text = text[len(RUN_PREFIX) :]
    if text in NOT_HANDED_OVER:
        return text  # written whole (``stopped_by_smd``), never read as a state and a reason
    if ":" in text:
        prefix, rest = text.split(":", 1)
        return rest.strip() if prefix == "cost_limit" else prefix.strip()
    if text.startswith("help_"):
        return text.removeprefix("help_")
    for state in RUNNER_STATES:
        if text.startswith(f"{state}_"):
            return text[len(state) + 1 :]
    return text


def hands_over(code: str) -> bool:
    """THE ONE RULE for a job that ended held, stopped or failed, in any lane, on the seat or on the firm's
    workspace (12-14): it goes to the workspace unless someone told it to stop or the client declined the spend
    (:data:`NOT_HANDED_OVER`). Any other code, unknown or empty included, hands over; whether anything was already
    filed or sent, and whether to ask the firm or escalate to SMD, is the workspace agents' to decide."""
    return str(code or "").strip() not in NOT_HANDED_OVER


#: The ``smd_owed`` kinds a stopped job is recorded under: each takes :func:`hands_over`, not the allow-list.
STOPPED_KINDS = frozenset({*JOB_KINDS.values(), KIND_WORKSPACE_STOPPED})


def admitted(source: str, code: str) -> bool:
    """Whether ``(source, code)`` hands over by its kind, whatever the seat's switch says."""
    return hands_over(code) if source in STOPPED_KINDS else (source, code) in ADMITS


def reason_for(source: str, code: str) -> str:
    """The reason ``(source, code)`` is handed over for on this seat, or "" (today's path)."""
    if source in STOPPED_KINDS:
        reason = JOB_STOPPED if hands_over(code) else ""
    else:
        reason = ADMITS.get((source, code), ("", ""))[0]
    return reason if reason and reason in switched_on() else ""


def deadline_from(now: datetime | None = None) -> str:
    return _stamp((now or datetime.now(timezone.utc)) + DEADLINE)


def _stamp(dt: datetime) -> str:
    dt = dt.astimezone(timezone.utc)
    return dt.strftime(_STAMP) + f"{dt.microsecond // 1000:03d}Z"


def held_for(conn: sqlite3.Connection, request_ref: str, internal: frozenset[str]) -> str:
    """``handed`` when the email already has a hand-over row (any state), ``owed`` when SMD owes it
    by hand (an open row, SMD's own rule tasks aside), else ""."""
    if conn.execute("SELECT 1 FROM smd_owed WHERE request_ref=? AND reason != '' LIMIT 1", (request_ref,)).fetchone():
        return "handed"
    kinds = conn.execute("SELECT kind FROM smd_owed WHERE request_ref=? AND closed_at IS NULL", (request_ref,))
    return "owed" if any(r[0] not in internal for r in kinds) else ""


def on_job_ended(db_path: str | None, row: Mapping[str, Any], lane: str = "drafting") -> bool:
    """A job of ``lane`` (drafting, medchron, demand) ended held or failed: open its hand-over row
    when its stop is admitted and that reason is on. True only when a row was opened. Never raises."""
    from . import smd_owed  # imports this module: read at call time

    code = code_of(str(row.get("reason") or ""))
    ref = str(row.get("request_ref") or "")
    kind = JOB_KINDS.get(lane, "")
    if not db_path or not ref or not row.get("id") or not kind or not reason_for(kind, code):
        return False
    klass, number, job = (
        str(row.get("document_class") or ""),
        str(row.get("matter_number") or ""),
        str(row.get("id") or ""),
    )
    detail = f"{klass or lane} job {job} for matter {number or '(none named)'} stopped: {code}"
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
        envelope={"job_id": job},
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
            if code in REPLY_UNSENT:
                _reopen_unsent(conn, owed_id)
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
    finally:
        conn.close()
    if not moved:
        return False
    detail = f"handed to the firm's workspace and not finished: could_not:{code}; {found['detail']}"
    if code == REPLY_OUTCOME_UNKNOWN:
        # The send may have gone out after it was read as failed (a timeout): never a prompt to answer again.
        detail = f"check the mailbox first: the reply's outcome is unknown and it may already have gone; {detail}"
    try:
        landed = bool(append and append(smd_owed.alert_row(found["kind"], owed_id, found["request_ref"], detail)))
    except Exception:  # an unlanded page is retried, never lost
        logger.exception("handover: the could-not page for %s did not land", owed_id)
        landed = False
    if not landed:
        _put_back(db_path, owed_id)
    return landed


#: Work filed and recorded on the seat whose one reply did not go, or may not have: that one row (closed by its
#: delivery) is opened again, so the could-not pages and nothing reads as answered. No other row is touched.
REPLY_NOT_SENT, REPLY_OUTCOME_UNKNOWN = "reply_not_sent", "reply_outcome_unknown"
REPLY_UNSENT = (REPLY_NOT_SENT, REPLY_OUTCOME_UNKNOWN)


def _reopen_unsent(conn: sqlite3.Connection, owed_id: str) -> None:
    """Reopen the delivered row ``owed_id`` whose reply is not marked sent; nothing else."""
    try:
        unsent = conn.execute(
            "SELECT 1 FROM handover_deliveries WHERE owed_id = ? AND reply_sent_at IS NULL", (owed_id,)
        ).fetchone()
    except sqlite3.OperationalError:
        return  # no delivery was ever recorded on this seat
    if unsent is not None:
        conn.execute(
            "UPDATE smd_owed SET closed_at = NULL, closed_why = '' WHERE id = ? AND taker = ? AND closed_why = ?",
            (owed_id, TAKER_WORKSPACE, "handover_delivered"),
        )


def _put_back(db_path: str, owed_id: str) -> None:
    from . import smd_owed

    conn = smd_owed._connect(db_path)
    try:
        with conn:
            conn.execute("UPDATE smd_owed SET taker=? WHERE id=? AND taker=?", (TAKER_WORKSPACE, owed_id, TAKER_SMD))
    finally:
        conn.close()


def sweep(db_path: str, append: Callable[[dict[str, Any]], Any] | None, now: datetime | None = None) -> list[str]:
    """End every open hand-over row past its deadline (the open read's rows: one whose job was
    delivered meanwhile is not open), paged. Returns the ids ended."""
    from . import owed_owner, smd_owed

    try:
        # Nothing sits and nothing is dropped: a row answered since it opened is closed, and every row with no
        # owner past the unclaimed clock gets one (owed_owner.py). Never stops the clock.
        owed_owner.close_answered(db_path, now)
        owed_owner.adopt(db_path, append, now)
    except sqlite3.Error:
        logger.exception("handover: the owed rows' owners could not be settled")
    due = _stamp(now or datetime.now(timezone.utc))
    rows = smd_owed.open_items(db_path)["owed"]
    late = [
        str(r["id"])
        for r in rows
        if r.get("taker") == TAKER_WORKSPACE and r.get("deadline_at") and str(r["deadline_at"]) <= due
    ]
    return [owed_id for owed_id in late if end_could_not(db_path, append, owed_id, "deadline")]


def sweep_verb(
    broker: BrokerContext, _action: str, _request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``handover_sweep``: the seat's clock, asked by each lane daemon's tick (root only)."""
    if not broker.audit_db_path:
        raise ValueError("no audit database on this broker")
    ledger = broker.ledger
    if broker.msgraph is not None:
        from . import handover_mail

        try:
            handover_mail.fill(broker.audit_db_path, handover_mail.resolver(broker.msgraph))
        except Exception:  # never stops the clock: the ids are filled on a later sweep
            logger.exception("handover: the request ids could not be filled")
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
    ``opened`` is the row's own opening instant, so its deadline is exactly ``DEADLINE`` after it."""
    return (TAKER_WORKSPACE, reason, deadline_from(opened)) if reason else ("", "", "")


def stamp(dt: datetime) -> str:
    """A row timestamp in the ledger's form (milliseconds, Z)."""
    return _stamp(dt)


__all__ = [
    "ADMITS",
    "AGENT_COULD_NOT",
    "CODE_COULD_NOT",
    "COULD_NOT",
    "WORKSPACE_COULD_NOT",
    "DEADLINE",
    "GENERAL_KIND",
    "KIND_JOB_STOPPED",
    "KIND_NO_REPLY",
    "KIND_WORKSPACE_STOPPED",
    "NO_REPLY",
    "REASONS",
    "SWITCH_KEY",
    "end_could_not",
    "ensure",
    "held_for",
    "on_job_ended",
    "reason_for",
    "row_values",
    "switched_on",
    "sweep",
    "admitted",
    "hands_over",
    "code_of",
    "RUNNER_STATES",
    "NOT_HANDED_OVER",
    "STOPPED_KINDS",
    "sweep_verb",
]
