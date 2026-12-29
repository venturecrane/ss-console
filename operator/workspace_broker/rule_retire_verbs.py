"""SMD retires an installed firm rule as a duplicate of another (2026-12-02).

    rule_retire_by_smd   root only. A dry run unless ``confirm`` is true: checks
                         the two rules in the seat's installed store, then spools
                         a ``firm_retire`` run for the root intake (the audit
                         row is the read-back's).
    rule_retire_probe    root only. Whether the store no longer carries the
                         retired rule and still carries the one it duplicated;
                         when so, the retired rule's row is stamped
                         ``replaced_by`` the survivor so no duplicate check
                         finds it again.

WHY. The firm's stored rules must be exactly what the firm stated. A rule stored
twice (the same words saved again) could not be
taken out: a record's ``replaces``
drops only the same person's same words. Every job then read both.

THE CHECKS, against the installed store (``rule_store_read``), never the caller:
the two ids differ; the retired rule is installed; the surviving rule is
installed under the same property; both are in ``wording.json`` (the reach the
lanes read); and the survivor reaches every document the retired rule does
(``doc_kinds`` a superset, ``set_types`` none or a superset, ``attorney`` and
``reader`` none or the same). Any miss refuses and nothing is written. The root
intake re-checks all of it on the vault's own copy before it writes
(``establish_intake/retire.py``), so the broker's word alone deletes nothing.

ONE INSTALL PATH. The run goes through the spool and the intake's
``_put_and_converge``, the path a recorded rule installs by: the prior spec is
kept, the new one read back, the applier converges, and the seat's property body
and ``wording.json`` both lose the rule. A rule that names no code
(``rules_without_code`` in the firm's drafting file) is matched by id against
the rules a job froze; a retired id answers to no rule, so an entry naming it
stops nothing from then on.

A RUNNING JOB IS NEVER CHANGED. Each job freezes its rules into its own data
when it starts (``firm_wording.freeze`` in the jobs bundle) and reads only that
copy after, resumed or not. A retire therefore reaches the next job and no
running one, so it is not refused while jobs run.

WHAT PROVES A DUPLICATE (review r28): reach is not enough. The two rules'
words must be the same once spacing and case are folded (``rule_retire_match``);
a rule that only seems to point back at another is for the firm to state
again, never retired here. The dry run prints the retired rule's
fingerprint and a live retire must name it (``expect``). A stop a job makes for
the retired rule (``rules_without_code``, sent by the root command) must stay
with the survivor.

READ-BACK, ONCE. The spool writes a watch row and nothing else. The read-back
(``read_back``: the sweeper's ``establish_install_check`` pass, and the probe)
is the step that sees the store no longer carry the retired rule and still
carry the survivor; only then is the ``RULE_RETIRED_BY_SMD`` row written and
the retired rule's own row stamped ``replaced_by``, once, so no duplicate check
counts it. A retire the intake rejected is settled with no row. Any other
answer (pending, an error, none yet) keeps the watch open until the store shows
the retire, or until the watch is ``WATCH_MAX_AGE_S`` old: then it is settled
with no row and logged at ERROR, so the hourly triage sees it and the rules it
names are free to retire again.

THE AUDIT ROW, ``RULE_RETIRED_BY_SMD``: the retired id, the survivor's id, the
match, the property, the run, who retired it and SMD's own reason. Never a
rule's words.
"""

from __future__ import annotations

import json
import logging
import secrets
import time
from typing import Any

from . import rule_retire_match, rule_store_read
from .broker_context import BrokerContext
from .establishment_validation import (
    EstablishmentValidationError,
    _require_proposal_id,
    normalize_outcome_reason,
    require_address,
)
from .rule_record_words import RecordRefused

VERB_RETIRE = "rule_retire_by_smd"
VERB_PROBE = "rule_retire_probe"
VERBS: tuple[str, ...] = (VERB_RETIRE, VERB_PROBE)
#: The spool scope the root intake installs (``establish_intake/retire.py`` SCOPE).
SCOPE = "firm_retire"
RULE_RETIRED_BY_SMD_ACTION_TYPE = "RULE_RETIRED_BY_SMD"
#: A watch older than this is settled with no row and logged at ERROR.
WATCH_MAX_AGE_S = 2 * 60 * 60

logger = logging.getLogger(__name__)


def _key(store: rule_store_read.Store, rule_id: str) -> str | None:
    """The ``<class>.<property>`` whose installed body carries ``rule_id``."""
    return next((k for k, ids in sorted(store.props.items()) if ids is not None and rule_id in ids), None)


_REACH = ("doc_kinds", "set_types", "attorney", "reader")
_WATCH = """CREATE TABLE IF NOT EXISTS rule_retire_watch (
  run_id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL, duplicate_of TEXT NOT NULL, row TEXT NOT NULL,
  spooled_at REAL NOT NULL, done_at REAL)"""


def _rule(rules: list[dict[str, Any]], rule_id: str) -> dict[str, Any] | None:
    """The rule as ``wording.json`` carries it, or None."""
    return next((r for r in rules if isinstance(r, dict) and r.get("rule_id") == rule_id), None)


def _connect(pending: Any) -> Any:
    conn = pending._connect()
    conn.execute(_WATCH)
    return conn


def _open_ids(pending: Any) -> set[str]:
    """Every id an unsettled retire names, either side."""
    if pending is None:
        return set()
    conn = _connect(pending)
    try:
        rows = conn.execute("SELECT proposal_id, duplicate_of FROM rule_retire_watch WHERE done_at IS NULL").fetchall()
    finally:
        conn.close()
    return {str(i) for row in rows for i in row}


def narrower(survivor: dict[str, Any], retired: dict[str, Any]) -> list[str]:
    """Each way the survivor reaches fewer documents than the retired rule."""
    out: list[str] = []
    if not survivor.get("doc_kinds") or not retired.get("doc_kinds"):
        out.append("document kinds (both rules must name them)")
    missing = set(retired.get("doc_kinds") or ()) - set(survivor.get("doc_kinds") or ())
    if missing:
        out.append(f"document kinds {sorted(missing)}")
    sets, theirs = survivor.get("set_types"), retired.get("set_types")
    # No set types reach every set; a survivor naming some must name all the retired rule's.
    if sets and (not theirs or not set(theirs) <= set(sets)):
        out.append("kinds of set")
    if survivor.get("scope") != retired.get("scope"):
        out.append("the documents it was said for")
    out += [f"its {k}" for k in ("attorney", "reader") if survivor.get(k) and survivor.get(k) != retired.get(k)]
    return out


def check(request: dict[str, Any], pending: Any = None) -> dict[str, Any]:
    """Every check, read fresh from the installed store. Raises ``RecordRefused``
    or ``EstablishmentValidationError``; writes nothing."""
    rule_id = _require_proposal_id(request.get("proposal_id"))
    survivor = _require_proposal_id(request.get("duplicate_of"), "duplicate_of")
    retired_by = require_address(request.get("retired_by"), "retired_by")
    reason = normalize_outcome_reason(request.get("reason"))
    if reason is None:
        raise RecordRefused("reason is required: say why this rule is a duplicate of the other")
    if rule_id == survivor:
        raise RecordRefused("a rule cannot be retired as a duplicate of itself; nothing was retired")
    listed = request.get("uncoded")
    if listed is not None and not isinstance(listed, list):
        raise RecordRefused("uncoded must be the firm file's rules_without_code list, or null when it has none")
    if {rule_id, survivor} & _open_ids(pending):
        raise RecordRefused("a retire naming one of these rules is still waiting; probe it first")
    store = rule_store_read.read_store()
    if not store.usable:
        raise RecordRefused(f"the installed rules cannot be read now ({store.why}); nothing was retired")
    key = _key(store, rule_id)
    if key is None:
        raise RecordRefused(f"rule {rule_id} is not an installed rule on this seat; nothing was retired")
    if survivor not in (store.props.get(key) or frozenset()):
        raise RecordRefused(f"rule {survivor} is not an installed rule of {key}; nothing was retired")
    rules, why = rule_store_read.wording_rules(rule_store_read.spec_dir())
    if rules is None:
        raise RecordRefused(f"the wording store cannot be trusted now ({why}); nothing was retired")
    theirs, ours = _rule(rules, rule_id), _rule(rules, survivor)
    if theirs is None or ours is None:
        raise RecordRefused("both rules must be in the wording store, so their reach can be compared")
    short = narrower(ours, theirs)
    if short:
        raise RecordRefused(
            f"rule {survivor} reaches fewer documents than rule {rule_id} ({', '.join(short)}); nothing was retired"
        )
    how = rule_retire_match.match(theirs, ours)
    if how is None:
        raise RecordRefused(f"rule {rule_id} does not say what rule {survivor} says; nothing was retired")
    newer = rule_retire_match.later(theirs, ours)
    if newer is None:
        raise RecordRefused(f"when rule {rule_id} or rule {survivor} was stated cannot be read; nothing was retired")
    lost = rule_retire_match.lost_stops(listed, theirs, ours)
    if lost:
        raise RecordRefused(
            f"the firm file stops jobs for rule {rule_id} on {lost} and not for rule {survivor}; "
            "list the survivor there first; nothing was retired"
        )
    output_class, _, prop = key.partition(".")
    return {
        "proposal_id": rule_id,
        "duplicate_of": survivor,
        "match": how,
        "fingerprint": rule_retire_match.fingerprint(theirs.get("text")),
        # The retired copy is the firm's latest word: the survivor takes its date.
        "survivor_takes_date": newer,
        "output_class": output_class,
        "property": prop,
        "retired": {k: theirs.get(k) for k in _REACH},
        "survivor": {k: ours.get(k) for k in _REACH},
        "retired_by": retired_by,
        "reason": reason,
    }


def _spool(store: Any, p: dict[str, Any]) -> str:
    """The run the root intake installs, and its watch. No audit row: that is
    the read-back's, once the store shows the retire. Under the lock."""
    run_id = secrets.token_hex(16)
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    submission = {
        "phase": "install",
        "scope": SCOPE,
        "run_id": run_id,
        "output_class": p["output_class"],
        "property": p["property"],
        "retire": {"id": p["proposal_id"], "duplicate_of": p["duplicate_of"], "retired_by": p["retired_by"], "at": at},
        "created_at": time.time(),
    }
    row = {k: p[k] for k in ("proposal_id", "duplicate_of", "match", "output_class", "property", "retired_by")}
    # SMD's own sentence, never the firm's: why it is a duplicate.
    row |= {"run_id": run_id, "reason": p["reason"]}
    conn = _connect(store.pending)
    try:
        with conn:
            conn.execute(
                "INSERT INTO rule_retire_watch (run_id, proposal_id, duplicate_of, row, spooled_at) VALUES (?,?,?,?,?)",
                (run_id, p["proposal_id"], p["duplicate_of"], json.dumps(row, sort_keys=True), time.time()),
            )
    finally:
        conn.close()
    store._materialize_run(run_id, submission, [], move=False)
    return run_id


def retire_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """A dry run unless ``confirm`` is true; the live run checks again under the lock."""
    store, ledger = broker.establishment, broker.ledger
    if ledger is None or store is None:
        raise ValueError("rule_retire_by_smd needs the audit ledger and the establishment spool")
    confirm = request.get("confirm", False)
    if not isinstance(confirm, bool):
        return {"ok": True, "accepted": False, "reason": "confirm must be a boolean"}
    try:
        p = check(request, store.pending)
        if not confirm:
            return {"ok": True, "accepted": True, "dry_run": True, **p}
        with broker._establish_lock:
            p = check(request, store.pending)
            if request.get("expect") != p["fingerprint"]:
                raise RecordRefused(
                    f"expect must be the fingerprint the dry run printed for rule {p['proposal_id']}; nothing was retired"
                )
            run_id = _spool(store, p)
    except (RecordRefused, EstablishmentValidationError) as exc:
        return {"ok": True, "accepted": False, "reason": str(exc)}
    return {"ok": True, "accepted": True, "dry_run": False, "run_id": run_id, **p}


def _stamp(pending: Any, rule_id: str, survivor: str) -> bool:
    """The retired rule's row, when the broker keeps one, never found again."""
    if pending is None or pending.get(rule_id) is None:
        return False
    conn = pending._connect()
    try:
        with conn:
            cursor = conn.execute(
                "UPDATE pending_rules SET replaced_by=?, replaced_at=? WHERE proposal_id=? AND replaced_by IS NULL",
                (survivor, time.time(), rule_id),
            )
        return bool(cursor.rowcount)
    finally:
        conn.close()


def _intake_said(store: Any, run_id: str) -> str:
    """The intake's status for the run, read without consuming it; ``""`` if none yet."""
    try:
        result = json.loads((store.results_dir / f"{run_id}.json").read_text("utf-8"))
    except (OSError, ValueError):
        return ""
    return str(result.get("status") or "") if isinstance(result, dict) else ""


def _settle(pending: Any, run_id: str) -> bool:
    """Mark one watch done; False when another reader already had."""
    conn = _connect(pending)
    try:
        with conn:
            done = conn.execute(
                "UPDATE rule_retire_watch SET done_at=? WHERE run_id=? AND done_at IS NULL", (time.time(), run_id)
            )
        return bool(done.rowcount)
    finally:
        conn.close()


def read_back(broker: BrokerContext) -> list[str]:
    """Settle every waiting retire the store now shows, under the caller's lock:
    gone and kept writes the audit row and stamps the row, once; an intake that
    rejected the run, or a watch past ``WATCH_MAX_AGE_S``, settles it with
    neither. Returns the run ids that retired."""
    store, ledger = broker.establishment, broker.ledger
    if store is None or store.pending is None or ledger is None:
        return []
    conn = _connect(store.pending)
    try:
        waiting = conn.execute(
            "SELECT run_id, proposal_id, duplicate_of, row, spooled_at FROM rule_retire_watch WHERE done_at IS NULL"
        ).fetchall()
    finally:
        conn.close()
    if not waiting:
        return []
    installed = rule_store_read.read_store()
    retired: list[str] = []
    for run_id, rule_id, survivor, row, spooled_at in waiting:
        gone = installed.presence(rule_id) == rule_store_read.ABSENT
        if not (gone and installed.presence(survivor) == rule_store_read.PRESENT):
            said = _intake_said(store, run_id)
            if said == "rejected":
                _settle(store.pending, run_id)
            elif time.time() - float(spooled_at) > WATCH_MAX_AGE_S and _settle(store.pending, run_id):
                logger.error(
                    "rule retire run %s (rule %s, duplicate of %s) never showed in the store after %ss "
                    "(intake: %s); settled with no audit row",
                    run_id,
                    rule_id,
                    survivor,
                    WATCH_MAX_AGE_S,
                    said or "no answer",
                )
            continue
        if not _settle(store.pending, run_id):
            continue
        _stamp(store.pending, rule_id, survivor)
        ledger.append(
            {
                "action_type": RULE_RETIRED_BY_SMD_ACTION_TYPE,
                "actor": "smd",
                "actor_role": "captain",
                "metadata": json.dumps(json.loads(row), sort_keys=True, separators=(",", ":")),
            }
        )
        retired.append(run_id)
    return retired


def probe_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """Where a retire stands, read off the installed store after the read-back
    settles whatever the store now shows; with ``run_id`` the intake's status."""
    store = broker.establishment
    if store is None:
        raise ValueError("rule_retire_probe needs the establishment spool")
    rule_id = _require_proposal_id(request.get("proposal_id"))
    survivor = _require_proposal_id(request.get("duplicate_of"), "duplicate_of")
    run_id = request.get("run_id")
    with broker._establish_lock:
        read_back(broker)
        installed = rule_store_read.read_store()
        row = store.pending.get(rule_id) if store.pending is not None else None
    gone = installed.presence(rule_id) == rule_store_read.ABSENT
    kept = installed.presence(survivor) == rule_store_read.PRESENT
    return {
        "ok": True,
        "proposal_id": rule_id,
        "duplicate_of": survivor,
        "retired": gone and kept,
        "in_store": installed.presence(rule_id),
        "survivor_in_store": installed.presence(survivor),
        "row_stamped": bool(row and row.get("replaced_by") == survivor),
        "intake": _intake_said(store, run_id) if isinstance(run_id, str) and run_id.isalnum() else None,
    }


__all__ = [
    "RULE_RETIRED_BY_SMD_ACTION_TYPE",
    "SCOPE",
    "VERBS",
    "WATCH_MAX_AGE_S",
    "check",
    "narrower",
    "probe_verb",
    "read_back",
    "retire_verb",
]
