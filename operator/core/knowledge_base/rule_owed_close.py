"""A recorded rule observed installed closes what SMD owed for it (2026-12-02).

WHY. On a client seat on 2026-12-01, 14 of 18 open ``rule_stated`` items were
for rules already in the store, and rows said ``rule_install_failed`` for rules
the store carried: SMD's list of what it owes the firm was wrong.

WHICH ROW A RULE CLOSES. A ``rule_stated`` item is keyed on the email that
stated the rule (``shared/rules_by_hand.py`` records one per call, with no rule
text, so one email stating three rules leaves three identical items). A
proposal's evidence is the email its ``RULE_PROPOSED`` audit row names as
``source_ref`` (the ``pending_rules`` table keeps no source). An installed
proposal closes exactly ONE open item of that email, the oldest, and marks it
``closed_why = "rule <id> installed"``, so seeing the same install twice closes
nothing more. A proposal that failed closes nothing: its item stays open.

THE TASK OF A RULE LEFT WAITING (``waiting_rules``) names its rule in its
envelope, so it never takes part in that count. It closes for the rule it names
and no other, whoever recorded it and from whichever email: the same person,
subject and words (:func:`_waited_as`). Recorded in other words, it stays open
for SMD to close in work-health-closed.yaml.

Items it never closes: "reply about a rule" items (``rules_by_hand.reply_note``),
keyed on a reply that may restate, confirm or merely mention a rule. Nothing in
code says which rule a reply is about, so they stay for SMD to close in
work-health-closed.yaml.

A ``rule_install_failed`` item names its proposal in its detail
(:func:`install_failed_detail`); an install observed later closes it.

INSTALLED BY THE STORE (B). Before an install is owed as failed, the store is
read (``rule_store_read``): the rule present under a vouching manifest is
installed (``installed_at`` is stamped from its committed run, the same
conditional write ``EstablishmentStore.status`` makes), a store that cannot be
trusted is read again on the next check, and only a rule absent from a usable
store is a failure.

Every close is recorded on the item itself (``closed_at``, ``closed_why`` naming
the proposal), the way ``smd_owed.close_for_task`` records its close.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Iterable
from typing import Any

from core.knowledge_base import rule_record_replace, rule_store_read
from workspace_broker import email_ref, smd_owed
from core.recorder.ids import iso_utc as _iso_utc
from workspace_broker.broker_context import BrokerContext
from core.knowledge_base.preference_marker import mark_of, result_row
from core.knowledge_base.rule_reach import canon_subject

logger = logging.getLogger(__name__)

INSTALLED = "installed"
RETRY = "retry"
FAILED = "failed"
#: RETRY past :data:`RETRY_GIVE_UP_S`: owed as a failure naming the store.
UNREADABLE = "unreadable"
#: Twice ``own_rule_verbs.INSTALL_GIVE_UP_S`` (a test pins it): how long a
#: store that cannot vouch for a rule is read again before that is owed.
RETRY_GIVE_UP_S = 50 * 60

#: The detail ``rules_by_hand.record`` writes for a stated rule (the overlay's
#: ``propose_answer``), as opposed to "reply about a rule".
STATED_PREFIX = "rule stated;"
#: One the seat tried to record itself and could not (the overlay's ``stated_rules``).
FAILED_PREFIX = f"{STATED_PREFIX} not recorded as stated:"
#: How an item names the rule that was sent back.
_KEY = re.compile(r"[0-9a-f]{8}")
_RULE_SCOPES = ("firm_adjust", "person")


def install_failed_detail(proposal_id: str, why: str) -> str:
    """The detail of a ``rule_install_failed`` item: names the proposal first."""
    return f"rule {proposal_id} was confirmed and recorded, but {why}"


def closed_why(proposal_id: str) -> str:
    return f"rule {proposal_id} installed"


def restated_why(proposal_id: str) -> str:
    return f"rule {proposal_id} installed; stated again in a later email"


def unreadable_why(age: float) -> str:
    """The failure owed when the store could not vouch for a rule past the deadline."""
    return f"the spec store could not be read to confirm it for {int(age // 60)} minutes"


def norm_ref(ref: Any) -> str:
    """An email id as two are compared: no angle brackets, no case."""
    return str(ref or "").strip().strip("<>").strip().casefold()


def _proposed(conn: sqlite3.Connection, proposal_id: str) -> Iterable[dict[str, Any]]:
    """One proposal's ``RULE_PROPOSED`` metadata, of rule scopes."""
    like = f'%"proposal_id":"{proposal_id}"%'
    try:
        rows = conn.execute(
            "SELECT metadata FROM audit_log WHERE action_type='RULE_PROPOSED' AND metadata LIKE ? ORDER BY ts",
            (like,),
        ).fetchall()
    except sqlite3.Error:
        return []
    out = []
    for (raw,) in rows:
        try:
            meta = json.loads(raw or "{}")
        except ValueError:
            continue
        if isinstance(meta, dict) and meta.get("scope") in _RULE_SCOPES and meta.get("proposal_id") == proposal_id:
            out.append(meta)
    return out


def _recorded(conn: sqlite3.Connection) -> dict[str, str]:
    """Proposal id to the email SMD recorded it from (``RULE_RECORDED_BY_SMD``),
    newest last. An open twin committed by a later email keeps its older
    ``RULE_PROPOSED`` row, so this row names the email the commit answered."""
    from core.knowledge_base.rule_record_verbs import (
        RULE_RECORDED_BY_SMD_ACTION_TYPE,
    )  # here: rule_record_verbs imports this module

    try:
        rows = conn.execute(
            "SELECT metadata FROM audit_log WHERE action_type=? ORDER BY ts", (RULE_RECORDED_BY_SMD_ACTION_TYPE,)
        ).fetchall()
    except sqlite3.Error:
        return {}
    out: dict[str, str] = {}
    for (raw,) in rows:
        try:
            meta = json.loads(raw or "{}")
        except ValueError:
            continue
        if isinstance(meta, dict) and meta.get("proposal_id") and meta.get("source_internet_message_id"):
            out[str(meta["proposal_id"])] = str(meta["source_internet_message_id"])
    return out


def proposal_ref(db_path: str, proposal_id: str) -> str:
    """The email a proposal's evidence came from, or ``""``: the email SMD
    recorded it from when there is one, else its ``RULE_PROPOSED`` row's."""
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
    except sqlite3.Error:
        return ""
    try:
        recorded = _recorded(conn).get(proposal_id)
        found = [] if recorded else list(_proposed(conn, proposal_id))
    finally:
        conn.close()
    if recorded:
        return recorded
    return str(found[0].get("source_ref") or "") if found else ""


def _names_of(conn: sqlite3.Connection, ref: str) -> set[str]:
    """``ref``'s email by each id an item may be keyed on: ``ref`` itself, and the mailbox's own id for it where a
    recorded rule names both (a rule that waited for an administrator is keyed on that one, ``waiting_rules``)."""
    names = {norm_ref(ref)}
    try:
        rows = conn.execute(
            "SELECT json_extract(metadata,'$.source_internet_message_id'), json_extract(metadata,'$.source_message_id') "
            "FROM audit_log WHERE action_type='RULE_RECORDED_BY_SMD'"
        ).fetchall()
    except sqlite3.Error:
        return names
    return names | {norm_ref(own) for imid, own in rows if own and norm_ref(imid) in names}


def _waited_as(conn: sqlite3.Connection, proposal_id: str) -> list[sqlite3.Row]:
    """The open tasks of waiting rules that ARE rule ``proposal_id``, by the store's own sameness
    (``PendingRuleStore.find_committed_duplicate``): person, scope, text digest and reach."""
    try:
        rows = conn.execute(
            "SELECT o.id, o.request_ref, left_open.subject_json AS was, rule.subject_json AS now FROM smd_owed o "
            "JOIN pending_rules left_open ON left_open.proposal_id = json_extract(o.envelope_json, '$.proposal_id') "
            "JOIN pending_rules rule ON rule.proposal_id = ? AND rule.instructed_by = left_open.instructed_by "
            "AND rule.scope = left_open.scope AND rule.text_sha256 = left_open.text_sha256 "
            "WHERE o.kind = ? AND o.closed_at IS NULL ORDER BY o.created_at, o.id",
            (proposal_id, smd_owed.KIND_RULE),
        ).fetchall()
    except sqlite3.OperationalError:  # no rule store in this database: no rule ever waited in it
        return []
    return [r for r in rows if canon_subject(json.loads(r["was"])) == canon_subject(json.loads(r["now"]))]


def _answered(conn: sqlite3.Connection, proposal_id: str, ref: str, seats_own: bool, counted: bool) -> list[str]:
    """The open stated items this rule answers: every task of the rule itself left waiting, and, unless ``ref``'s
    email is already ``counted``, the oldest item of that email that names no rule.

    That one must be the seat's own failed try, never another rule that waits on SMD, when the seat recorded the
    rule itself (``seats_own``) or the task closing is of this same email: it already stands for the statement, and
    only a try that failed is owed beside it."""
    waited = _waited_as(conn, proposal_id)
    ids = [str(r["id"]) for r in waited]
    if counted or not ref:
        return ids
    names = _names_of(conn, ref)
    failed_only = seats_own or any(norm_ref(r["request_ref"]) in names for r in waited)
    rows = conn.execute(
        "SELECT id, request_ref, detail FROM smd_owed WHERE kind IN (?, ?) AND closed_at IS NULL "
        "AND envelope_json IS NULL ORDER BY created_at, id",
        smd_owed.STATED_KINDS,
    ).fetchall()
    lead = FAILED_PREFIX if failed_only else STATED_PREFIX
    of_email = (str(r["id"]) for r in rows if norm_ref(r["request_ref"]) in names and r["detail"].startswith(lead))
    return ids + list(of_email)[:1]


def close_for_installed(db_path: str | None, proposal_id: str, ref: str) -> list[str]:
    """Close the stated items the rule answers (:func:`_answered`) and every open install
    failure naming ``proposal_id``. Idempotent. Returns the ids closed; never raises."""
    if not db_path:
        return []
    why, own = closed_why(proposal_id), mark_of(db_path, proposal_id=proposal_id) is True
    try:
        conn = smd_owed._connect(db_path)
        try:
            with conn:
                closed = [
                    str(r[0])
                    for r in conn.execute(
                        "SELECT id FROM smd_owed WHERE kind=? AND closed_at IS NULL AND detail LIKE ?",
                        (smd_owed.KIND_INSTALL, f"rule {proposal_id} %"),
                    ).fetchall()
                ]
                done = conn.execute(
                    "SELECT 1 FROM smd_owed WHERE kind IN (?, ?) AND closed_why=?", (*smd_owed.STATED_KINDS, why)
                ).fetchone()
                closed += _answered(conn, proposal_id, ref, own, done is not None)
                now = _iso_utc()
                conn.executemany(
                    "UPDATE smd_owed SET closed_at=?, closed_why=? WHERE id=? AND closed_at IS NULL",
                    [(now, why, owed_id) for owed_id in closed],
                )
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("rule_owed_close: the items owed for rule %s could not be closed", proposal_id)
        return []
    if closed:
        logger.info("rule %s installed: closed owed items %s", proposal_id, ",".join(closed))
    return closed


def close_restated(db_path: str | None, proposal_id: str, ref: str) -> list[str]:
    """A later email stated an installed rule again: close what it answers
    (:func:`_answered`), one item of THAT email, once (review 2026-12-02). Returns the ids closed."""
    if not db_path or not ref:
        return []
    why, own = restated_why(proposal_id), mark_of(db_path, proposal_id=proposal_id) is True
    want = norm_ref(ref)
    try:
        conn = smd_owed._connect(db_path)
        try:
            with conn:
                done = conn.execute(
                    "SELECT request_ref FROM smd_owed WHERE kind IN (?, ?) AND closed_why IN (?, ?)",
                    (*smd_owed.STATED_KINDS, why, closed_why(proposal_id)),
                ).fetchall()
                closed = _answered(conn, proposal_id, ref, own, any(norm_ref(r[0]) == want for r in done))
                conn.executemany(
                    "UPDATE smd_owed SET closed_at=?, closed_why=? WHERE id=? AND closed_at IS NULL",
                    [(_iso_utc(), why, owed_id) for owed_id in closed],
                )
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("rule_owed_close: the item of a restated rule %s could not be closed", proposal_id)
        return []
    if closed:
        logger.info("rule %s stated again and already installed: closed owed items %s", proposal_id, ",".join(closed))
    return closed


def sent_back(db_path: str | None, ref: str, key: Any, proposal_id: str, installed: bool) -> None:
    """The item opened when this rule was sent back for its missing words (``key``, the overlay's ``stated_rules``) is
    this rule's from now on, and closes when it installs (:func:`_waited_as`); now, when it already is. Never raises."""
    if not db_path or not _KEY.fullmatch(str(key or "")):
        return
    ends = (_iso_utc(), closed_why(proposal_id)) if installed else (None, None)
    try:
        conn = smd_owed._connect(db_path)
        try:
            with conn:
                conn.execute(
                    "UPDATE smd_owed SET envelope_json=?, closed_at=?, closed_why=? WHERE kind=? AND closed_at IS NULL "
                    "AND envelope_json IS NULL AND lower(trim(request_ref, '<> ')) = ? AND detail LIKE ?",
                    (json.dumps({"proposal_id": proposal_id}), *ends, smd_owed.KIND_RULE, norm_ref(ref), f"%({key})%"),
                )
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("rule_owed_close: the item of rule %s, sent back once, was not tied to it", proposal_id)


def closed_for(db_path: str | None, proposal_id: str) -> list[str]:
    """Every owed item closed for this rule's install, whenever it was."""
    if not db_path:
        return []
    try:
        conn = smd_owed._connect(db_path)
        try:
            rows = conn.execute(
                "SELECT id FROM smd_owed WHERE closed_why IN (?, ?) ORDER BY id",
                (closed_why(proposal_id), restated_why(proposal_id)),
            )
            return [str(r[0]) for r in rows.fetchall()]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def on_installed(broker: BrokerContext, proposal_id: str) -> list[str]:
    """An install was observed: close what was owed for it, and stamp the
    rules it replaces (``rule_record_replace``; never before it installs)."""
    pending = getattr(broker.establishment, "pending", None)
    if pending is not None:
        try:
            rule_record_replace.on_installed(pending, proposal_id)
        except (sqlite3.Error, ValueError):  # unreadable or malformed: the owed rows still close
            logger.exception("rule %s installed but the rules it replaces could not be stamped", proposal_id)
    db = broker.audit_db_path
    return close_for_installed(db, proposal_id, proposal_ref(db, proposal_id) if db else "")


def _key(row: dict[str, Any]) -> str:
    subject = row.get("subject") or {}
    cls, prop = subject.get("output_class"), subject.get("property")
    return f"{cls}.{prop}" if cls and prop else ""


def _stamp(broker: BrokerContext, pending: Any, row: dict[str, Any]) -> None:
    """Stamp the rule installed on the store's word, and leave the evidence in
    the ledger the way ``EstablishmentStore.status`` does for a run's result:
    one ``ESTABLISHMENT_RESULT`` row whose phase names the store read."""
    run_id = str(row.get("consumed_run_id") or "")
    if not run_id or not pending.mark_installed(run_id):
        return
    if broker.ledger is None:
        return
    result = {"status": INSTALLED, "phase": "observed_in_spec_store", "scope": row.get("scope")}
    result.update({k: (row.get("subject") or {}).get(k) for k in ("output_class", "property")})
    try:
        broker.ledger.append(result_row(broker.audit_db_path, run_id, result))
    except Exception:  # the stamp stands; a lost evidence row is logged, never raised
        logger.exception("rule %s stamped installed but its evidence row could not be written", row.get("proposal_id"))


def judge(
    broker: BrokerContext, pending: Any, proposal_id: str, *, write: bool = True, age: float | None = None
) -> str:
    """Whether a rule whose run did not say installed is installed after all:
    INSTALLED (stamped, its evidence row written and what was owed closed,
    when ``write``), RETRY, FAILED, or UNREADABLE (RETRY at ``age`` past
    :data:`RETRY_GIVE_UP_S`). Presence is judged on the rule's own property."""
    row = pending.get(proposal_id) or {}
    store = rule_store_read.read_store()
    state = store.presence(proposal_id, _key(row))
    if state == rule_store_read.UNUSABLE:
        if age is not None and age >= RETRY_GIVE_UP_S:
            logger.error("rule %s: the spec store could not vouch for it in %ds (%s)", proposal_id, age, store.why)
            return UNREADABLE
        logger.warning(
            "rule %s: the spec store cannot vouch for %s now (%s); read again",
            proposal_id,
            _key(row) or "it",
            store.why,
        )
        return RETRY
    if state == rule_store_read.ABSENT:
        return FAILED
    if write:
        _stamp(broker, pending, {"proposal_id": proposal_id, **row})
        on_installed(broker, proposal_id)
    return INSTALLED


def owed_why(verdict: str, why: str, age: float) -> str:
    """What a FAILED or UNREADABLE verdict is owed as."""
    return unreadable_why(age) if verdict == UNREADABLE else why


def owe_failed(broker: BrokerContext, proposal_id: str, why: str) -> bool:
    """Record an install failure as owed, keyed on the proposal's email."""
    db = broker.audit_db_path
    append = broker.ledger.append if broker.ledger is not None else None
    ref = proposal_ref(db, proposal_id) if db else ""
    return smd_owed.record(db, append, smd_owed.KIND_INSTALL, ref, install_failed_detail(proposal_id, why))


__all__ = [
    "FAILED",
    "INSTALLED",
    "RETRY",
    "RETRY_GIVE_UP_S",
    "UNREADABLE",
    "close_for_installed",
    "close_restated",
    "closed_for",
    "closed_why",
    "install_failed_detail",
    "judge",
    "norm_ref",
    "record_verb",
    "on_installed",
    "owe_failed",
    "owed_why",
    "proposal_ref",
    "restated_why",
    "sent_back",
    "unreadable_why",
]


def record_verb(
    broker: BrokerContext, action: str, request: dict[str, Any], pid: int, uid: int | None
) -> dict[str, Any]:
    """``smd_owed_record``. SMD is told the same thing about a stated rule in the same email once."""
    if request.get("kind") in smd_owed.STATED_KINDS and _open_same(broker.audit_db_path, request):
        return {"ok": True, "smd_told": True}
    return smd_owed.record_verb(broker, action, request, pid, uid)


def _open_same(db_path: str | None, request: dict[str, Any]) -> bool:
    """Whether SMD is already told exactly this about the email. Unread is False: told again rather than lost."""
    if not db_path:
        return False
    ref, graph_id = str(request.get("request_ref") or ""), str(request.get("request_graph_id") or "")
    same = (request.get("kind"), _detail(request), None)
    try:
        conn = smd_owed._connect(db_path)
        try:
            rows = email_ref.of_email(conn, ref, graph_id)
            return any((r["kind"], r["detail"], r["closed_at"]) == same for r in rows)
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def _detail(request: dict[str, Any]) -> str:
    """The detail as ``smd_owed.record`` stores it."""
    return str(request.get("detail") or "")[: smd_owed.DETAIL_MAX]
