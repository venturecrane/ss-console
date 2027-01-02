"""A standing rule a person stated in their own email, taken back the same way, in any words.

    rule_undo_list      agent only: the rules this person may take back, and those someone else stated.
    rule_stated_undo    agent only: take one back, on the person's own words in this email. Asked again with the
                        same rule it says where that stands, so the caller asks until it is done.

WHOSE RULES: a person takes back the ones they stated; one of the firm's administrators takes back anybody's. Only a
rule a person stated themselves (``preference_marker.APPLIED_AS``) is ever listed: one SMD recorded by hand is SMD's to
remove, and the root intake refuses any other. The list is read from the installed wording store, which holds a rule
for as long as it applies, with the ones still on their way and those still held for a second reading.

TAKEN BACK BEFORE IT APPLIES. A held rule ends there and never installs. One already committed is marked on its own row,
and is removed as soon as it is in the store (``preference_purge.read_back``), whether or not anybody asks again.

THE OPERATOR AGENT PICKS the rule from that list and copies the words that asked. Here the rule must be on this
sender's list and the words must be ones they wrote in THIS email, above any quoted text (``rule_record_verbs``
``_evidence``), however few. Then it is removed by the route SMD's own removal takes (``preference_purge``), and its row
goes too, so saying the rule again records it again.
"""

from __future__ import annotations

import json
import time
from typing import Any

from core.knowledge_base import (
    preference_marker,
    preference_purge,
    rule_held,
    rule_record_verbs,
    rule_said,
    rule_store_read,
)
from workspace_broker.broker_context import BrokerContext
from workspace_broker.establishment_validation import EstablishmentValidationError, require_address
from core.knowledge_base.rule_reach import LEARNED, STATED
from core.knowledge_base.rule_reach_said import ForSmd, administrator, covers, owner
from core.knowledge_base.rule_reach_said import own as own_name
from core.knowledge_base.rule_record_stated import may_state, refused
from core.knowledge_base.rule_record_words import NotTheirRule, RecordRefused, fold, stands_in

VERB, LIST = "rule_stated_undo", "rule_undo_list"
#: How many rules the Operator Agent is shown at most, the newest first.
LIST_MAX = 40
MINE, THEIRS, GONE = "yours", "someone_else", "already_undone"
_REACH = ("doc_kinds", "set_types", "attorney", "reader", "matter")


def _installed() -> list[dict[str, Any]]:
    rules, why = rule_store_read.wording_rules(rule_store_read.spec_dir())
    if rules is None:
        raise RecordRefused(f"the installed rules cannot be read now ({why})")
    return [
        {**{k: r.get(k) for k in ("text", "property", "instructed_by", "how", *_REACH)}, "id": str(r.get("rule_id") or ""),
         "state": "installed", "at": str(r.get("at") or "")}
        for r in rules if isinstance(r, dict) and r.get("applied_by") == preference_marker.APPLIED_AS
    ]  # fmt: skip


def _on_their_way(broker: BrokerContext) -> list[dict[str, Any]]:
    """The stated rules committed and not installed, each ``pending`` or ``failed``."""
    pending = rule_record_verbs._store(broker).pending
    conn = pending._connect()
    try:
        ids = [r[0] for r in conn.execute(
            "SELECT proposal_id FROM pending_rules WHERE scope=? AND consumed_at IS NOT NULL AND installed_at IS NULL "
            "AND declined_at IS NULL AND replaced_by IS NULL",
            (rule_record_verbs.SCOPE,),
        )]  # fmt: skip
    finally:
        conn.close()
    out = []
    for rule_id in ids:
        mark = preference_marker.mark_of(broker.audit_db_path, proposal_id=str(rule_id))
        if mark is None:
            raise RecordRefused("the audit log cannot be read now")
        row = pending.get(str(rule_id))
        if not mark or row is None:
            continue
        subject = row["subject"]
        out.append(
            {**{k: subject.get(k) for k in ("property", *_REACH)}, "id": str(rule_id), "text": row["text"],
             "instructed_by": row["instructed_by"], "at": "", "how": (row["payload"] or {}).get("how"),
             "state": rule_record_verbs._install_state(broker, row, settle=False)}
        )  # fmt: skip
    return out


def _held(broker: BrokerContext) -> list[dict[str, Any]]:
    """The stated rules still held for a second reading. A candidate is shown to nobody, and SMD has one it is to record."""
    rows = rule_held.open_rows(rule_record_verbs._store(broker).pending)
    return [
        {**{k: row["subject"].get(k) for k in ("property", *_REACH)}, "id": row["proposal_id"], "text": row["text"],
         "instructed_by": row["instructed_by"], "at": "", "how": STATED, "state": "held"}
        for row in rows if row["payload"].get("how") == STATED and not row["payload"].get("no")
    ]  # fmt: skip


def rules_for(broker: BrokerContext, sender: str) -> dict[str, dict[str, Any]]:
    """Every rule a person stated and everything learned, by id, with whose it is to ``sender`` (``whose``), and
    whether they gave it (``own``; one still held is nothing yet for another to be the same as). What was learned about
    a person's own documents is also that person's to end. One still held is listed for whoever may end it alone."""
    every, me = administrator(broker, sender), owner({"attorney": own_name(sender)})
    found = {r["id"]: r for r in [*_held(broker), *_on_their_way(broker), *_installed()] if r["id"]}
    for r in found.values():
        gave, r["how"] = str(r["instructed_by"] or "").strip().lower() == sender, r["how"] or STATED
        about_me = r["how"] == LEARNED and bool(me) and owner(r) == me
        r["own"], r["whose"] = gave and r["state"] != "held", MINE if every or gave or about_me else THEIRS
    return {i: r for i, r in found.items() if r["state"] != "held" or r["whose"] == MINE}


def _again(broker: BrokerContext, sender: str, found: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The rules ``sender`` took back lately, so asking twice gets the same answer; none stated again since."""
    now = [(fold(str(r["text"])), rule_said.reach(r)) for r in found.values()]
    store, out = rule_store_read.read_store(), {}
    for r in rule_said.undone(str(broker.audit_db_path), sender):
        reach = json.loads(r["reach_json"])
        if (fold(r["words"]), reach) not in now and store.presence(r["rule_id"]) == rule_store_read.ABSENT:
            out.setdefault(r["rule_id"], {**reach, "id": r["rule_id"], "text": r["words"], "whose": GONE})
    return list(out.values())


def list_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``rules``: ``{id, text, for, covers, whose, own, how}`` each, empty when there is nothing to take back.
    ``covers`` is what a second reading is shown of each (``rule_kept.beside``)."""
    if broker.ledger is None or broker.establishment is None or may_state(broker, request.get("sender")) is not None:
        return {"ok": True, "rules": []}
    sender = require_address(request.get("sender"), "sender")
    with broker._establish_lock:
        preference_purge.read_back(broker)
    try:
        found = rules_for(broker, sender)
    except RecordRefused as exc:
        return {"ok": True, "rules": [], "reason": str(exc)}
    mine = sorted(found.values(), key=lambda r: (r["whose"] == MINE, r["at"] or "~"), reverse=True)
    shown = [*mine, *_again(broker, sender, found)][:LIST_MAX]
    return {
        "ok": True,
        "rules": [
            {
                "id": r["id"],
                "text": rule_said.quoted(r["text"]),
                "for": rule_said.wording_rules_store.kinds_said(r["doc_kinds"] or []),
                "covers": covers(r, own_name(sender)),
                "whose": r["whose"],
                "own": bool(r.get("own")),
                "how": r.get("how") or STATED,
            }
            for r in shown
        ],
    }


def _asked(broker: BrokerContext, sender: str, request: dict[str, Any]) -> dict[str, str]:
    """The email, once the words that asked are found in what ``sender`` wrote in it."""
    email, own = rule_record_verbs._evidence(broker, sender, str(request.get("message_id") or "").strip())
    quote = str(request.get("quote") or "")
    if not any(c.isalnum() for c in quote) or not stands_in(own, [quote]):
        raise NotTheirRule("the quoted words are not in what the sender wrote in this email")
    return email


def _twin(
    broker: BrokerContext, email: dict[str, str], sender: str, rule_id: str, found: dict[str, dict[str, Any]]
) -> dict[str, Any] | None:
    """The same rule as one this email took back, still kept for somebody else who stated it too."""
    for r in rule_said.undone(str(broker.audit_db_path), sender):
        if r["rule_id"] == rule_id and r["request_ref"] == email["internet_message_id"]:
            same = (fold(r["words"]), json.loads(r["reach_json"]))
            return next((f for f in found.values() if (fold(str(f["text"])), rule_said.reach(f)) == same), None)
    return None


def _done(broker: BrokerContext, email: dict[str, str], sender: str, rule: dict[str, Any]) -> dict[str, Any]:
    say = rule_said.undone_sentence(rule)
    say = rule_said.note(str(broker.audit_db_path), email, sender, rule, rule_said.UNDONE, say)
    return {"ok": True, "accepted": True, "say": say}


def _remove(broker: BrokerContext, rule: dict[str, Any], email: dict[str, str], sender: str) -> dict[str, Any]:
    """Start the rule's removal, or say it is on its way (``wait``): from then on it goes with nobody asking again. Raises when an earlier one did not remove it."""
    store, rule_id = rule_record_verbs._store(broker), rule["id"]
    if rule["state"] == "held":
        row = store.pending.get(rule_id)
        if row is None or not rule_held.is_open(row):  # read, and kept or let go, since it was listed
            raise RecordRefused(f"rule {rule_id} was read just now; ask again")
        rule_held.end(store.pending, row, sender, ended=rule_held.UNDONE)
        return _done(broker, email, sender, rule)
    if rule["state"] == "pending":
        rule_held.withdraw(store.pending, rule_id, sender)
        _done(broker, email, sender, rule)  # kept now, as below
        return {"ok": True, "accepted": True, "wait": True}
    kind = "+".join(rule["doc_kinds"] or [])
    if rule["state"] == "failed":
        preference_purge._drop(broker, store, [rule_id], kind, sender)
        return _done(broker, email, sender, rule)
    runs = preference_purge.runs_of(broker, rule_id)
    if (
        runs
        and runs[0]["done_at"] is not None
        and time.time() - runs[0]["spooled_at"] < preference_purge.WATCH_MAX_AGE_S
    ):
        raise RecordRefused(preference_purge.NOT_REMOVED.format(rule_id))
    if not runs or runs[0]["done_at"] is not None:
        preference_purge._spool(store, str(rule["property"] or ""), [rule_id], kind, sender)
    _done(broker, email, sender, rule)  # kept now, said only once the store no longer holds the rule
    return {"ok": True, "accepted": True, "wait": True}


def _undo(broker: BrokerContext, request: dict[str, Any]) -> dict[str, Any]:
    sender = require_address(request.get("sender"), "sender")
    email = _asked(broker, sender, request)
    rule_id = str(request.get("rule_id") or "").strip().lower()
    with broker._establish_lock:
        preference_purge.read_back(broker)
        found = rules_for(broker, sender)
        rule = found.get(rule_id) or _twin(broker, email, sender, rule_id, found)
        if rule is None:
            gone = next((r for r in _again(broker, sender, found) if r["id"] == rule_id), None)
            if gone is None:
                raise ForSmd("no rule on this person's list is the one they want gone")
            if rule_said.in_force(gone["text"], gone):
                raise ForSmd("the rule is gone, and another in the same words still applies")
            return _done(broker, email, sender, gone)
        if rule["whose"] == THEIRS:
            say = rule_said.someone_elses(rule)
            rule_said.note(str(broker.audit_db_path), email, sender, rule, rule_said.LEFT, say)
            return {"ok": True, "accepted": True, "say": say}
        return _remove(broker, rule, email, sender)


def undo_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``say``: the sentence for the reply, which is true now. ``wait``: the removal is on its way, ask again. A
    refusal is ``rule_record_stated``'s: ``to_smd``, ``technical``, or neither (not their words, or not staff)."""
    if broker.ledger is None or broker.establishment is None:
        raise ValueError("rule_stated_undo needs the audit ledger and the establishment spool")
    no = may_state(broker, request.get("sender"))
    if no is not None:
        return no
    try:
        return _undo(broker, request)
    except ForSmd as exc:
        return refused(str(exc), to_smd=True)
    except NotTheirRule as exc:
        return refused(str(exc))
    except (RecordRefused, EstablishmentValidationError) as exc:
        return refused(str(exc), technical=True)


__all__ = ["GONE", "LIST", "LIST_MAX", "MINE", "THEIRS", "VERB", "list_verb", "rules_for", "undo_verb"]
