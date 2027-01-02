"""Remove what one person's documents are held to that a person stated or that was learned, as SMD (2026-12-22).

    python -m workspace_broker.preference_purge --person <address> --kind <kind> [--id <rule id>]
        # a dry run: the ids it would remove
    ... the same with --confirm                                          # remove them
    python -m workspace_broker.preference_purge --person <address> --kind <kind> --probe
        # exits 1 while any is still kept
    ... --attorney "<roster name>" in place of --person                  # the same person, by the roster's name
    ... --everyone --kind <kind> --id <rule id>                          # one rule kept for everybody at the firm

Root only, on the seat, the way ``rule_retire`` runs (its docstring names the interpreter). Only rules
kept by ``rule_record_stated``, stated and learned alike (``applied_by`` is ``preference_marker.APPLIED_AS``),
are removed: the broker finds them in the installed wording store and spools one ``firm_retire`` run per
property carrying ``withdraw``, and the root intake re-checks the mark and removes them
(``establish_intake/withdraw.py``). Once the store shows them gone, the probe's read-back deletes their
rows in the broker's rule store (which hold the sentence) and writes one ``PREFERENCE_PURGED`` audit row,
ids and the kind only. A person who takes back a rule they stated themselves comes the same way (``rule_undo``): the
row then names them (``asked_by``) and the Operator, not SMD. A rule whose install failed is in no store but the broker's rows: the live run
deletes those rows at once (:func:`waiting`), with the same audit row, and every other row that still holds the words and
is in no store (``rule_held.with_words``): held for its second reading, a candidate, SMD's to record, stopped on its way
to being kept, or a rule another took the place of. Layers: ``.claude/rules/removal-layers.md``.

Exit status: 0 done or a clean dry run, 1 the probe found some still kept, 2 refused, 3 the broker could not
be reached.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import secrets
import sys
import time
from typing import Any

from core.knowledge_base import (
    preference_marker,
    rule_held,
    rule_reach_said,
    rule_record_verbs,
    rule_said,
    rule_store_read,
)
from workspace_broker import ops_close, smd_owed
from workspace_broker.broker_context import BrokerContext
from core.knowledge_base.rule_record_words import RecordRefused

VERB, PROBE = "preference_purge", "preference_purge_probe"
ACTION_TYPE = "PREFERENCE_PURGED"
SCOPE = "firm_retire"
WITHDRAWN_BY = rule_reach_said.RECORDED_BY
WATCH_MAX_AGE_S = 2 * 60 * 60
_WATCH = """CREATE TABLE IF NOT EXISTS preference_purge_watch (
  run_id TEXT PRIMARY KEY, ids TEXT NOT NULL, kind TEXT NOT NULL, spooled_at REAL NOT NULL, done_at REAL)"""
#: Who took the rule back, when a person did in their own email (``rule_undo``); "" when SMD removed it.
_ASKED_BY = "ALTER TABLE preference_purge_watch ADD COLUMN asked_by TEXT NOT NULL DEFAULT ''"

#: Why an undo is refused once its run ended and the rule is still in the store.
NOT_REMOVED = "the run that was to remove rule {} ended without removing it"
_KIND = re.compile(r"^[a-z0-9_]{1,40}$")

logger = logging.getLogger(__name__)


class Refused(ValueError):
    """Nothing was removed, and why."""


def _matches(rule: dict[str, Any], person: str, kind: str) -> bool:
    """By either name the record gives them, or by what the roster says is the same person."""
    names = rule_reach_said.wording_rules_store.owners(rule)
    asked = {rule_reach_said.fold(person), rule_reach_said.owner({"person": person})}
    theirs = bool(asked & {*names, rule_reach_said.owner(rule)}) if person else not names
    return theirs and kind in (rule.get("doc_kinds") or [])


def _on_record(subject: dict[str, Any], person: str, kind: str) -> bool:
    """:func:`_matches` for a rule in no store. One that names no kind could be for any, so it is for this one too."""
    return _matches({**subject, "doc_kinds": subject.get("doc_kinds") or [kind]}, person, kind)


def _asked(request: dict[str, Any]) -> tuple[str, str, str]:
    person, attorney, kind = (" ".join(str(request.get(k) or "").split()) for k in ("person", "attorney", "kind"))
    rule_id = str(request.get("id") or "").strip().lower()
    if not _KIND.match(kind):
        raise Refused("kind must be given")
    if [bool(person), bool(attorney), request.get("everyone") is True].count(True) != 1:
        raise Refused("give one of the person whose rules they are, the attorney by name, or everyone")
    person = person or attorney
    if not person and not rule_id:
        raise Refused("a rule kept for everyone is removed one at a time: give its id")
    return person, kind, rule_id


def kept(person: str, kind: str, rule_id: str = "") -> dict[str, list[str]]:
    """The installed rules kept for this person's documents of this kind, ids by property."""
    rules, why = rule_store_read.wording_rules(rule_store_read.spec_dir())
    if rules is None:
        raise Refused(f"the installed rules cannot be read now ({why})")
    out: dict[str, list[str]] = {}
    for r in rules:
        if not isinstance(r, dict) or (rule_id and r.get("rule_id") != rule_id):
            continue
        ours = r.get("applied_by") == preference_marker.APPLIED_AS and _matches(r, person, kind)
        if rule_id and not ours:
            raise Refused(f"rule {rule_id} is installed, but not as one of theirs for that kind; nothing was removed")
        if ours:
            out.setdefault(str(r.get("property") or ""), []).append(str(r.get("rule_id")))
    return out


def waiting(broker: BrokerContext, person: str, kind: str) -> dict[str, str]:
    """Each rule kept this way whose words are on record and in no store: ``pending`` or ``failed`` once committed,
    ``held`` when it never was, ``left`` when it was installed and is not any more."""
    pending, store, out = rule_record_verbs._store(broker).pending, rule_store_read.read_store(), {}
    for row in rule_held.with_words(pending):
        rule_id = str(row["proposal_id"])
        if not _on_record(row["subject"] or {}, person, kind):
            continue
        if row["consumed_at"] is None:
            # A row on its way to a commit that never came is a plain rule's, and still names what it rests on.
            if row["kind"] == rule_held.KIND or (row["payload"] or {}).get("key"):
                out[rule_id] = "held"
            continue
        mark = preference_marker.mark_of(broker.audit_db_path, proposal_id=rule_id)
        if mark is None:
            raise RecordRefused("the audit log cannot be read now")
        if not mark:
            continue
        if row["installed_at"] is None and row["replaced_by"] is None:
            out[rule_id] = rule_record_verbs._install_state(broker, row, settle=False)
        elif store.presence(rule_id) == rule_store_read.ABSENT:
            out[rule_id] = "left"
    return out


def _connect(pending: Any) -> Any:
    conn = pending._connect()
    conn.execute(_WATCH)
    if "asked_by" not in {r[1] for r in conn.execute("PRAGMA table_info(preference_purge_watch)")}:
        conn.execute(_ASKED_BY)
    return conn


def _actor(asked_by: str) -> dict[str, str]:
    """Who the audit row names: the Operator, on the person's own word in their email, or SMD."""
    if asked_by:
        return {"actor": preference_marker.MARK, "actor_role": "agent"}
    return {"actor": "smd", "actor_role": "captain"}


def _by(asked_by: str) -> dict[str, str]:
    return {"asked_by": asked_by} if asked_by else {}


def runs_of(broker: BrokerContext, rule_id: str) -> list[dict[str, Any]]:
    """Every removal run that names the rule, newest first: its ``run_id``, ``spooled_at`` and ``done_at``."""
    conn = _connect(rule_record_verbs._store(broker).pending)
    try:
        rows = conn.execute(
            "SELECT run_id, ids, spooled_at, done_at FROM preference_purge_watch ORDER BY spooled_at DESC"
        ).fetchall()
    finally:
        conn.close()
    return [{"run_id": r[0], "spooled_at": float(r[2]), "done_at": r[3]} for r in rows if rule_id in json.loads(r[1])]


def leaving(broker: BrokerContext, rule_id: str) -> bool:
    """Whether a removal of the rule is on its way and not settled."""
    return any(r["done_at"] is None for r in runs_of(broker, rule_id))


def _spool(store: Any, prop: str, ids: list[str], kind: str, asked_by: str = "") -> str:
    run_id = secrets.token_hex(16)
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    submission = {
        "phase": "install",
        "scope": SCOPE,
        "run_id": run_id,
        "output_class": rule_reach_said.OUTPUT_CLASS,
        "property": prop,
        "withdraw": {"ids": ids, "withdrawn_by": asked_by or WITHDRAWN_BY, "at": at},
        "created_at": time.time(),
    }
    conn = _connect(store.pending)
    try:
        with conn:
            conn.execute(
                "INSERT INTO preference_purge_watch (run_id, ids, kind, spooled_at, asked_by) VALUES (?,?,?,?,?)",
                (run_id, json.dumps(ids), kind, time.time(), asked_by),
            )
    finally:
        conn.close()
    store._materialize_run(run_id, submission, [], move=False)
    return run_id


def purge_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """A dry run unless ``confirm`` is true; the live run reads the store again under the lock."""
    store = broker.establishment
    if store is None or store.pending is None or broker.ledger is None:
        raise ValueError("preference_purge needs the audit ledger and the establishment spool")
    try:
        person, kind, rule_id = _asked(request)
        if request.get("confirm") is not True:
            never = _failed(broker, person, kind, rule_id)
            return {
                "ok": True,
                "accepted": True,
                "dry_run": True,
                "ids": kept(person, kind, rule_id),
                "failed": never,
            }
        with broker._establish_lock:
            read_back(broker)
            found = kept(person, kind, rule_id)
            never = _failed(broker, person, kind, rule_id)
            runs = [_spool(store, prop, ids, kind) for prop, ids in sorted(found.items())]
            if never:
                _drop(broker, store, never, kind)
    except (Refused, ValueError) as exc:
        return {"ok": True, "accepted": False, "reason": str(exc)}
    return {"ok": True, "accepted": True, "dry_run": False, "ids": found, "run_ids": runs, "failed": never}


def _waiting(broker: BrokerContext, person: str, kind: str, rule_id: str) -> dict[str, str]:
    """The rules asked about that no store holds yet, and whether each is pending or failed. Refused when the id named is waiting as somebody else's or
    another kind's, so "none left" is never said of a rule that is still on its way."""
    found = waiting(broker, person, kind)
    if not rule_id:
        return found
    row = (rule_record_verbs._store(broker).pending.get(rule_id) or {}) if rule_id not in found else {}
    if row.get("subject") and not _on_record(row["subject"], person, kind):
        raise Refused(f"rule {rule_id} is on record, but not as one of theirs for that kind")
    return {i: state for i, state in found.items() if i == rule_id}


def _failed(broker: BrokerContext, person: str, kind: str, rule_id: str) -> list[str]:
    """Those no store holds or will: not kept, not any more, or their install failed. Refused when the one rule named is still on its way: it would install after."""
    waits = _waiting(broker, person, kind, rule_id)
    if waits.get(rule_id) == "pending":
        raise Refused(f"rule {rule_id} is not installed yet; ask again once it is")
    return sorted(i for i, state in waits.items() if state in ("failed", "held", "left"))


def _drop(broker: BrokerContext, store: Any, ids: list[str], kind: str, asked_by: str = "") -> None:
    """Rules in no store: their rows (the sentence) deleted now, one audit row, ids and the kind only."""
    conn = _connect(store.pending)
    try:
        with conn:
            rule_held.forget(conn, ids, asked_by or WITHDRAWN_BY)
    finally:
        conn.close()
    meta = {"run_id": "", "ids": ids, "kind": kind, "install_failed": True, **_by(asked_by)}
    broker.ledger.append(  # type: ignore[union-attr] - checked by the verb
        {"action_type": ACTION_TYPE, **_actor(asked_by), "metadata": json.dumps(meta)}
    )


def _taken_back_early(broker: BrokerContext, store: Any) -> None:
    """Start the removal of each rule taken back before it was installed (``rule_undo``), now that it is; one whose
    install failed goes from its row. One still on its way waits for the next look."""
    for row in rule_held.withdrawn(store.pending):
        rule_id, by = str(row["proposal_id"]), str(row["payload"]["withdrawn"])
        kind = "+".join(row["subject"].get("doc_kinds") or [])
        state = rule_record_verbs._install_state(broker, row, settle=False)
        if state == "failed":
            _drop(broker, store, [rule_id], kind, by)
        elif state == "installed" and not runs_of(broker, rule_id):
            _spool(store, str(row["subject"].get("property") or ""), [rule_id], kind, by)


def _still_there(broker: BrokerContext, ids: list[str], asked_by: str) -> None:
    """A removal a person asked for that did not happen is SMD's: nobody may still be asking when that is known."""
    for r in rule_said.undone(str(broker.audit_db_path), asked_by):
        if r["rule_id"] in ids:
            # The turn that asked, when it is still asking, says it in these words too, so it is one item.
            detail = f"a rule to undo; not done: {NOT_REMOVED.format(r['rule_id'])}; undo it by hand, send them nothing"
            detail += f"; from {asked_by}"
            kind, append = smd_owed.KIND_RULE_UNRECORDED, getattr(broker.ledger, "append", None)
            smd_owed.record(broker.audit_db_path, append, kind, r["request_ref"], detail)


def _intake_said(store: Any, run_id: str) -> str:
    try:
        result = json.loads((store.results_dir / f"{run_id}.json").read_text("utf-8"))
    except (OSError, ValueError):
        return ""
    return str(result.get("status") or "") if isinstance(result, dict) else ""


def _settle(conn: Any, run_id: str) -> bool:
    with conn:
        done = conn.execute(
            "UPDATE preference_purge_watch SET done_at=? WHERE run_id=? AND done_at IS NULL", (time.time(), run_id)
        )
    return bool(done.rowcount)


def read_back(broker: BrokerContext) -> list[str]:
    """Settle every purge the store now shows done: the rules' rows (their sentences) deleted and one audit row
    written, once. A run the intake rejected, or one past ``WATCH_MAX_AGE_S``, settles with neither."""
    store = broker.establishment
    if store is None or store.pending is None or broker.ledger is None:
        return []
    _taken_back_early(broker, store)
    conn = _connect(store.pending)
    try:
        waiting = conn.execute(
            "SELECT run_id, ids, kind, spooled_at, asked_by FROM preference_purge_watch WHERE done_at IS NULL"
        ).fetchall()
        installed = rule_store_read.read_store()
        done: list[str] = []
        for run_id, raw, kind, spooled_at, asked_by in waiting:
            ids = json.loads(raw)
            if not all(installed.presence(i) == rule_store_read.ABSENT for i in ids):
                old = time.time() - float(spooled_at) > WATCH_MAX_AGE_S
                if (_intake_said(store, run_id) == "rejected" or old) and _settle(conn, run_id):
                    logger.error("preference purge run %s did not remove %s; settled with no audit row", run_id, ids)
                    if asked_by:
                        _still_there(broker, ids, asked_by)
                continue
            if not _settle(conn, run_id):
                continue
            with conn:
                rule_held.forget(conn, ids, asked_by or WITHDRAWN_BY)
            meta = {"run_id": run_id, "ids": ids, "kind": kind, **_by(asked_by)}
            broker.ledger.append({"action_type": ACTION_TYPE, **_actor(asked_by), "metadata": json.dumps(meta)})
            done.append(run_id)
    finally:
        conn.close()
    return done


def probe_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """What is still kept for the person and kind, after the read-back settles what the store shows."""
    try:
        person, kind, rule_id = _asked(request)
        with broker._establish_lock:
            settled = read_back(broker)
            installed = kept(person, kind, rule_id)
            waiting = sorted(_waiting(broker, person, kind, rule_id))
    except (Refused, ValueError) as exc:
        return {"ok": True, "accepted": False, "reason": str(exc)}
    remaining = sorted({i for ids in installed.values() for i in ids} | set(waiting))
    return {"ok": True, "accepted": True, "remaining": remaining, "settled": settled}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="workspace_broker.preference_purge", description=(__doc__ or "").split("\n")[0])
    whose = ap.add_mutually_exclusive_group(required=True)
    whose.add_argument("--person", default="", help="the address of the person whose documents they are for")
    whose.add_argument("--attorney", default="", help="the attorney's name as the firm's roster gives it")
    whose.add_argument("--everyone", action="store_true", help="a rule for everybody at the firm; needs --id")
    ap.add_argument("--kind", required=True, help="the document kind the rules are for")
    ap.add_argument("--id", default="", help="one rule only (the XXXX in [rule XXXX])")
    ap.add_argument("--confirm", action="store_true", help="remove them; without this, a dry run")
    ap.add_argument("--probe", action="store_true", help="print what is still kept; exit 1 while any is")
    ap.add_argument("--socket", default=os.environ.get(ops_close.SOCKET_ENV, ops_close.DEFAULT_SOCKET))
    a = ap.parse_args(argv)
    request = {"person": a.person, "attorney": a.attorney, "everyone": a.everyone, "kind": a.kind, "id": a.id}
    request |= {"action": PROBE} if a.probe else {"action": VERB, "confirm": a.confirm}
    try:
        reply = ops_close.call_broker(request, a.socket)
    except (OSError, ValueError) as exc:
        print(f"UNREACHABLE: could not talk to the broker at {a.socket}: {exc}", file=sys.stderr)
        return 3
    if not reply.get("ok") or reply.get("accepted") is False:
        print(f"REFUSED: {reply.get('reason') or reply.get('error') or 'unknown refusal'}", file=sys.stderr)
        return 2
    print(json.dumps(reply, indent=1, sort_keys=True))
    return 1 if a.probe and reply.get("remaining") else 0


if __name__ == "__main__":
    sys.exit(main())
