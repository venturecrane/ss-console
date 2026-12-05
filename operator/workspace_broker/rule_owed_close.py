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

A RULE NO CODE APPLIES (2026-12-03). The seat's intake sorts each new rule
into its kind (overlay ``shared/wording_rules.py`` ``kind_checked``) and stores
it in ``wording.json``. When an install is observed, a rule stored as
:data:`UNCODED_KINDS` is owed to SMD as ``rule_uncoded`` (:func:`owe_uncoded`),
once per rule, its line saying where a job stops for it (:func:`uncoded_detail`),
so the list of rules waiting on code is the seat's own and nobody keeps it by
hand.

Every close is recorded on the item itself (``closed_at``, ``closed_why`` naming
the proposal), the way ``smd_owed.close_for_job`` records its close.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterable
from typing import Any

from . import rule_record_replace, rule_store_read, smd_owed
from .rule_record_kind import STOPPING_KIND
from .audit_ledger import _iso_utc
from .broker_context import BrokerContext
from .establishment_validation import build_result_row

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


def _proposed(conn: sqlite3.Connection, proposal_id: str | None = None) -> Iterable[dict[str, Any]]:
    """``RULE_PROPOSED`` metadata of rule scopes (one proposal, or all)."""
    like = f'%"proposal_id":"{proposal_id}"%' if proposal_id else "%"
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
        if isinstance(meta, dict) and meta.get("scope") in _RULE_SCOPES and meta.get("proposal_id"):
            if proposal_id is None or meta["proposal_id"] == proposal_id:
                out.append(meta)
    return out


def _recorded(conn: sqlite3.Connection) -> dict[str, str]:
    """Proposal id to the email SMD recorded it from (``RULE_RECORDED_BY_SMD``),
    newest last. An open twin committed by a later email keeps its older
    ``RULE_PROPOSED`` row, so this row names the email the commit answered."""
    from .rule_record_verbs import RULE_RECORDED_BY_SMD_ACTION_TYPE  # here: rule_record_verbs imports this module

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


def refs_by_proposal(conn: sqlite3.Connection) -> dict[str, str]:
    """Every rule proposal's email (the replay's read), as ``proposal_ref`` picks it."""
    refs = {str(m["proposal_id"]): str(m.get("source_ref") or "") for m in _proposed(conn)}
    return {**refs, **_recorded(conn)}


def _open_stated(conn: sqlite3.Connection, ref: str) -> list[sqlite3.Row]:
    want = norm_ref(ref)
    rows = conn.execute(
        "SELECT id, request_ref, detail FROM smd_owed WHERE kind=? AND closed_at IS NULL ORDER BY created_at, id",
        (smd_owed.KIND_RULE,),
    ).fetchall()
    return [r for r in rows if norm_ref(r["request_ref"]) == want and str(r["detail"]).startswith(STATED_PREFIX)]


def close_for_installed(db_path: str | None, proposal_id: str, ref: str) -> list[str]:
    """Close one open stated item of ``ref``'s email and every open install
    failure naming ``proposal_id``. Idempotent. Returns the ids closed; never raises."""
    if not db_path:
        return []
    why = closed_why(proposal_id)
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
                    "SELECT 1 FROM smd_owed WHERE kind=? AND closed_why=?", (smd_owed.KIND_RULE, why)
                ).fetchone()
                stated = _open_stated(conn, ref) if ref and done is None else []
                if stated:
                    closed.append(str(stated[0]["id"]))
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
    """A later email stated an installed rule again: close one open stated
    item of THAT email, once (review 2026-12-02). Returns the ids closed."""
    if not db_path or not ref:
        return []
    why = restated_why(proposal_id)
    want = norm_ref(ref)
    try:
        conn = smd_owed._connect(db_path)
        try:
            with conn:
                done = conn.execute(
                    "SELECT request_ref FROM smd_owed WHERE kind=? AND closed_why IN (?, ?)",
                    (smd_owed.KIND_RULE, why, closed_why(proposal_id)),
                ).fetchall()
                stated = [] if any(norm_ref(r[0]) == want for r in done) else _open_stated(conn, ref)
                closed = [str(stated[0]["id"])] if stated else []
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
        logger.info("rule %s stated again and already installed: closed owed item %s", proposal_id, closed[0])
    return closed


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


#: The stored kind of rule no code applies anywhere (a discovery-response job it
#: covers stops before spend: the drafting lane's ``drafting/rules_uncoded.py``).
#: An ``exhibits`` rule is not listed: the exhibit build applies it.
#: ``exhibits`` too: only the exhibit build applies it, on requests for
#: production, and while that build is off the job stops (the drafting lane's
#: ``rules_uncoded._stops``). Whether it is on is the seat's lane proof, which
#: the broker does not read, so the line says both (review 2026-12-04).
UNCODED_KINDS = ("none", "exhibits")


def uncoded_detail(proposal_id: str, kind: str, doc_kinds: Any) -> str:
    """The detail of a ``rule_uncoded`` item: names the rule first, never its
    words, and says where a job stops for it and where none does."""
    kinds = [str(k) for k in doc_kinds or ()]
    applies = "only the exhibit build applies it" if kind == "exhibits" else "no code applies it yet"
    if STOPPING_KIND not in kinds:
        stops = "no job stops for it"
    elif kind == "exhibits":
        stops = (
            "a discovery response job it covers stops before any spend, except requests for "
            "production while the exhibit build is on"
        )
    else:
        stops = "a discovery response job it covers stops before any spend"
    others = [k for k in kinds if k != STOPPING_KIND]
    if others and STOPPING_KIND in kinds:
        stops += f"; a job on {', '.join(others)} does not stop"
    where = ", ".join(kinds) or "its documents"
    return f"rule {proposal_id} installed as kind {kind} on {where}: {applies}; {stops}"


def owe_uncoded(broker: BrokerContext, proposal_id: str, root: Any = None) -> bool:
    """List an installed rule the seat sorted as one no code applies, once.
    True when an item was written; never raises."""
    db = broker.audit_db_path
    rules, why = rule_store_read.wording_rules(root if root is not None else rule_store_read.spec_dir())
    if rules is None:
        logger.warning("rule %s installed; its kind could not be read (%s)", proposal_id, why)
        return False
    rule = next((r for r in rules if isinstance(r, dict) and r.get("rule_id") == proposal_id), {})
    kind = rule.get("kind")
    if not db or kind not in UNCODED_KINDS:
        return False
    try:
        conn = smd_owed._connect(db)
        try:
            seen = conn.execute(
                "SELECT 1 FROM smd_owed WHERE kind=? AND detail LIKE ?",
                (smd_owed.KIND_UNCODED, f"rule {proposal_id} %"),
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("rule %s: whether it is already listed as uncoded could not be read", proposal_id)
        return False
    if seen is not None:
        return False
    append = broker.ledger.append if broker.ledger is not None else None
    detail = uncoded_detail(proposal_id, str(kind), rule.get("doc_kinds"))
    return smd_owed.record(db, append, smd_owed.KIND_UNCODED, proposal_ref(db, proposal_id), detail)


def on_installed(broker: BrokerContext, proposal_id: str) -> list[str]:
    """An install was observed: close what was owed for it, stamp the rules it
    replaces (``rule_record_replace``; never before it installs), and list it
    for SMD when no code applies it (:func:`owe_uncoded`)."""
    pending = getattr(broker.establishment, "pending", None)
    if pending is not None:
        try:
            rule_record_replace.on_installed(pending, proposal_id)
        except (sqlite3.Error, ValueError):  # unreadable or malformed: the owed rows still close
            logger.exception("rule %s installed but the rules it replaces could not be stamped", proposal_id)
    db = broker.audit_db_path
    closed = close_for_installed(db, proposal_id, proposal_ref(db, proposal_id) if db else "")
    owe_uncoded(broker, proposal_id)
    return closed


def _key(row: dict[str, Any]) -> str:
    subject = row.get("subject") or {}
    cls, prop = subject.get("output_class"), subject.get("property")
    return f"{cls}.{prop}" if cls and prop else ""


def _stamp(broker: BrokerContext, pending: Any, row: dict[str, Any]) -> None:
    """Stamp the rule installed on the store's word, and leave the evidence in
    the ledger the way ``EstablishmentStore.status`` does for a run's result:
    one ``ESTABLISHMENT_RESULT`` row whose phase names the store read."""
    run_id = str(row.get("consumed_run_id") or "")
    if not run_id or row.get("for_admin") or not pending.mark_installed(run_id):
        return
    if broker.ledger is None:
        return
    result = {"status": INSTALLED, "phase": "observed_in_spec_store", "scope": row.get("scope")}
    result.update({k: (row.get("subject") or {}).get(k) for k in ("output_class", "property")})
    try:
        broker.ledger.append(build_result_row(run_id, result))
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
    "UNCODED_KINDS",
    "UNREADABLE",
    "close_for_installed",
    "close_restated",
    "closed_for",
    "closed_why",
    "install_failed_detail",
    "judge",
    "norm_ref",
    "on_installed",
    "owe_failed",
    "owe_uncoded",
    "owed_why",
    "proposal_ref",
    "refs_by_proposal",
    "restated_why",
    "uncoded_detail",
    "unreadable_why",
]
