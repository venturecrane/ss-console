"""SMD retires an installed firm rule as a duplicate of another (2026-12-02).

    rule_retire_by_smd   root only. A dry run unless ``confirm`` is true: checks
                         the two rules in the seat's installed store, then spools
                         a ``firm_retire`` run for the root intake and writes one
                         ``RULE_RETIRED_BY_SMD`` audit row.
    rule_retire_probe    root only. Whether the store no longer carries the
                         retired rule and still carries the one it duplicated;
                         when so, the retired rule's row is stamped
                         ``replaced_by`` the survivor so no duplicate check
                         finds it again.

WHY. The firm's stored rules must be exactly what the firm stated. A rule stored
twice (the second time a sentence that only points at the first) could not be
taken out: ``rule_close`` refuses a committed rule, and a record's ``replaces``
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

THE AUDIT ROW, ``RULE_RETIRED_BY_SMD``: the retired id, the survivor's id, the
property, the run, who retired it and SMD's own reason. Never a rule's words.
"""

from __future__ import annotations

import json
import secrets
import time
from typing import Any

from . import rule_store_read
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


def _key(store: rule_store_read.Store, rule_id: str) -> str | None:
    """The ``<class>.<property>`` whose installed body carries ``rule_id``."""
    return next((k for k, ids in sorted(store.props.items()) if ids is not None and rule_id in ids), None)


def _reach(rules: list[dict[str, Any]], rule_id: str) -> dict[str, Any] | None:
    """The rule's reach as ``wording.json`` carries it, or None."""
    for rule in rules:
        if isinstance(rule, dict) and rule.get("rule_id") == rule_id:
            return {k: rule.get(k) for k in ("doc_kinds", "set_types", "attorney", "reader")}
    return None


def narrower(survivor: dict[str, Any], retired: dict[str, Any]) -> list[str]:
    """Each way the survivor reaches fewer documents than the retired rule."""
    out: list[str] = []
    missing = set(retired.get("doc_kinds") or ()) - set(survivor.get("doc_kinds") or ())
    if missing:
        out.append(f"document kinds {sorted(missing)}")
    sets, theirs = survivor.get("set_types"), retired.get("set_types")
    # No set types reach every set; a survivor naming some must name all the retired rule's.
    if sets and (not theirs or not set(theirs) <= set(sets)):
        out.append("kinds of set")
    out += [f"its {k}" for k in ("attorney", "reader") if survivor.get(k) and survivor.get(k) != retired.get(k)]
    return out


def check(request: dict[str, Any]) -> dict[str, Any]:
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
    theirs, ours = _reach(rules, rule_id), _reach(rules, survivor)
    if theirs is None or ours is None:
        raise RecordRefused("both rules must be in the wording store, so their reach can be compared")
    short = narrower(ours, theirs)
    if short:
        raise RecordRefused(
            f"rule {survivor} reaches fewer documents than rule {rule_id} ({', '.join(short)}); nothing was retired"
        )
    output_class, _, prop = key.partition(".")
    return {
        "proposal_id": rule_id,
        "duplicate_of": survivor,
        "output_class": output_class,
        "property": prop,
        "retired": theirs,
        "survivor": ours,
        "retired_by": retired_by,
        "reason": reason,
    }


def _spool(store: Any, ledger: Any, p: dict[str, Any]) -> str:
    """The run the root intake installs, and its audit row. Under the lock."""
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
    store._materialize_run(run_id, submission, [], move=False)
    ledger.append(
        {
            "action_type": RULE_RETIRED_BY_SMD_ACTION_TYPE,
            "actor": "smd",
            "actor_role": "captain",
            "metadata": json.dumps(
                {
                    "proposal_id": p["proposal_id"],
                    "duplicate_of": p["duplicate_of"],
                    "output_class": p["output_class"],
                    "property": p["property"],
                    "run_id": run_id,
                    "retired_by": p["retired_by"],
                    # SMD's own sentence, never the firm's: why it is a duplicate.
                    "reason": p["reason"],
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
        }
    )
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
        p = check(request)
        if not confirm:
            return {"ok": True, "accepted": True, "dry_run": True, **p}
        with broker._establish_lock:
            p = check(request)
            run_id = _spool(store, ledger, p)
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


def probe_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """Where a retire stands, read off the installed store; with ``run_id`` the
    intake's one-shot result too, when it is still waiting."""
    store = broker.establishment
    if store is None:
        raise ValueError("rule_retire_probe needs the establishment spool")
    rule_id = _require_proposal_id(request.get("proposal_id"))
    survivor = _require_proposal_id(request.get("duplicate_of"), "duplicate_of")
    result = None
    if request.get("run_id") is not None:
        try:
            result = store.status({"run_id": request.get("run_id")})
        except (ValueError, OSError) as exc:
            result = {"ok": False, "error": str(exc)}
    with broker._establish_lock:
        installed = rule_store_read.read_store()
        gone = installed.presence(rule_id) == rule_store_read.ABSENT
        kept = installed.presence(survivor) == rule_store_read.PRESENT
        stamped = _stamp(store.pending, rule_id, survivor) if gone and kept else False
    return {
        "ok": True,
        "proposal_id": rule_id,
        "duplicate_of": survivor,
        "retired": gone and kept,
        "in_store": installed.presence(rule_id),
        "survivor_in_store": installed.presence(survivor),
        "row_stamped": stamped,
        "result": result,
    }


__all__ = ["RULE_RETIRED_BY_SMD_ACTION_TYPE", "SCOPE", "VERBS", "check", "narrower", "probe_verb", "retire_verb"]
