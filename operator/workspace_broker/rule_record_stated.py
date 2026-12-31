"""A standing rule one of the client's staff stated in their email, recorded and in force in the same turn.

    rule_record_stated   agent only. The one way a rule is recorded without SMD.

WHO: anyone on the staff list the seat answers (``scope.inbound_allow_from``), never a device
(``scope.device_senders``) and never the Operator's own address (:func:`may_state`). What the Operator may do, how it
sends and who decides that stay the firm's administrators', and nothing here touches them.

WHAT: only a rule about how the client's own documents are written, or what is saved with them, under what name and
where, for a kind of document, or how the Operator writes its emails to everyone there (kept as wording, for
``OPERATOR_EMAILS`` and no document). The Operator Agent reads what the person meant and declares it (``about``,
``doc_kinds``, ``whose``, ``reader``); ``rule_reach_said`` checks what it declared, and the sentence for the reply says
back exactly what was recorded.

THE SAME CHECKS AND PATH as SMD's own recorder (``rule_record_verbs.preview`` and ``_record``): the email is a
received message from them in this mailbox, logged arriving, and every piece of the rule is word for word in what they
wrote. That the pieces say the whole rule, and nothing else, the seat's model reads before it asks
(``shared/rule_reading.py``). The rule carries the mark of one a person stated themselves (``preference_marker``),
which is what lets them take it back (``rule_undo``). The same words for the same documents are one rule, whoever says
them second. One said again after a later one for some of the same documents is the latest again (:func:`_latest`),
as the later of two that disagree wins.

Every rule on a seat with no mailbox the broker can read, Microsoft 365 or AgentMail, goes to SMD (:func:`may_state`).

A no says two things. ``technical``: the write failed, and SMD is paged. ``to_smd``: nothing failed, but the rule is
not one the seat records (not about a document or its emails, no one kind, not theirs to state, not certain), so it
goes to SMD to record by hand. With neither, it is not theirs to state or not their words. The overlay tells the
person of every one of them, and SMD.
"""

from __future__ import annotations

from typing import Any

from . import (
    preference_purge,
    preference_record,
    rule_email,
    rule_owed_close,
    rule_reach_said,
    rule_record_verbs,
    rule_said,
)
from .broker_context import BrokerContext
from .establishment_validation import EstablishmentValidationError, require_address
from .recipient_policy import authored_policy, normalize_address
from .rule_reach_said import ForSmd
from .rule_record_words import NotTheirRule, RecordRefused

VERB = "rule_record_stated"
#: Who committed it, on the installed rule: SMD's operations address (the intake requires any non-empty address).
RECORDED_BY = "team@smd.services"
#: Why, kept off the ledger like every recorder's reason.
REASON = "Stated by one of the client's staff in their own email."


def refused(reason: str, technical: bool = False, to_smd: bool = False) -> dict[str, Any]:
    return {**rule_record_verbs._refusal(reason), "technical": technical, "to_smd": to_smd}


def may_state(broker: BrokerContext, sender: Any) -> dict[str, Any] | None:
    """The refusal when ``sender`` is not staff this seat takes rules from; else None. A seat with no
    mailbox can never check the email, which is how it is set up and no failure: their rule is SMD's by hand."""
    who = normalize_address(sender)
    try:
        policy = authored_policy(broker.customer_path)
        ours = rule_email.address(broker)
    except Exception as exc:  # noqa: BLE001 - who is staff cannot be read: nothing was decided
        return refused(f"the seat's staff list cannot be read ({type(exc).__name__})", technical=True)
    if not policy.allows_reply_to(who) or policy.device_reply_target(who) is not None or who == normalize_address(ours):
        return refused("the sender is not on the client's staff list (scope.inbound_allow_from)")
    if ours is None:
        # ``no_mailbox``: how the seat is set up, so not even an undo it cannot do pages SMD.
        return {
            **refused("this seat has no mailbox to check the email against", to_smd=True),
            "no_mailbox": True,
        }
    return None


def _subject(broker: BrokerContext, email: dict[str, Any], sender: str, request: dict[str, Any]) -> dict[str, Any]:
    """The rule's reach as declared, once every part of it is allowed. Raises :class:`ForSmd` when one is not."""
    about = str(request.get("about") or "")
    if about == rule_said.wording_rules_store.ABOUT_EMAILS:
        reach = {"property": preference_record.PROPERTY, "doc_kinds": rule_reach_said.emails(request)}
        return {"output_class": preference_record.OUTPUT_CLASS, **reach}
    prop = preference_record.ABOUT.get(about)
    if prop is None:
        raise ForSmd(
            "it is not about how the client's documents are written or saved, or how the Operator's emails are written"
        )
    attorney = rule_reach_said.whose(broker, sender, request.get("whose"))
    reader = rule_reach_said.reader(request.get("reader"))
    found = rule_reach_said.kinds(broker, email["internet_message_id"], request.get("doc_kinds"))
    return {
        "output_class": preference_record.OUTPUT_CLASS,
        "property": prop,
        "doc_kinds": found,
        **({"attorney": attorney} if attorney else {}),
        **({"reader": reader} if reader else {}),
    }


def _latest(p: dict[str, Any], rule: dict[str, Any], sender: str) -> dict[str, Any] | None:
    """The reach and the rules replaced that make ``rule``, said again after another took its place, the latest one:
    the same rule recorded anew. It replaces the first when ``sender`` stated that too; somebody else's stays beside
    it, since only a person's own is ever replaced (``rule_record_replace``). None when it already holds as it is."""
    again = rule_record_verbs.stated_at(p["email"]["received_at"])
    if not rule_said.overtaken(rule) or again <= str(rule.get("at") or ""):
        return None
    subject = {**p["subject"], "property": rule["property"], "doc_kinds": rule["doc_kinds"]}
    return {"subject": subject, "replaces": [rule["rule_id"]] if rule.get("instructed_by") == sender else []}


def _recorded(broker: BrokerContext, request: dict[str, Any]) -> dict[str, Any]:
    with broker._establish_lock:
        preference_purge.read_back(broker)  # a rule just taken back is gone before its words are looked for
    sender = require_address(request.get("sender"), "sender")
    message_id = str(request.get("message_id") or "").strip()
    read = rule_record_verbs._evidence(broker, sender, message_id)
    email = read[0]
    subject = _subject(broker, email, sender, request)
    fields = {"sender": sender, "message_id": message_id, "text": request.get("text"), "subject": subject}
    fields |= {"recorded_by": RECORDED_BY, "reason": REASON}
    p = rule_record_verbs.preview(broker, fields, read)
    if p["replacing"]:
        raise ForSmd("the rule would replace an installed rule; SMD decides that")
    rule = rule_said.installed(p["text"], p["subject"])
    held = str(rule.get("rule_id") or "") if rule else ""
    if held and preference_purge.leaving(broker, held):
        raise RecordRefused(f"rule {held} with these words is being removed now")
    if rule and (latest := _latest(p, rule, sender)):
        p, held = rule_record_verbs.preview(broker, {**fields, **latest}, read), ""
    out = (
        {"ok": True, "accepted": True, "already_recorded": True, "proposal_id": held}
        if held
        else rule_record_verbs._record(broker, p, automatic=True, stated_in_revision=True)
    )
    if out.get("already_recorded") and not held and rule_said.installed(p["text"], p["subject"]) is None:
        raise RecordRefused(f"rule {out['proposal_id']} with these words is recorded but no longer installed")
    installed = bool(held or out.get("installed_at"))
    ref, rule_id = email["internet_message_id"], str(out["proposal_id"])
    rule_owed_close.sent_back(broker.audit_db_path, ref, request.get("sent_back"), rule_id, installed)
    theirs = preference_record.attorney_by_email(sender) if p["subject"].get("attorney") else None
    say = rule_said.set_sentence(p["text"], p["subject"], theirs)
    rule = {"id": str(out["proposal_id"]), "text": p["text"], **p["subject"]}
    rule_said.note(str(broker.audit_db_path), p["email"], sender, rule, rule_said.SET, say)
    keep = ("ok", "accepted", "already_recorded", "proposal_id", "run_id", "installed_at")
    return {**{k: out.get(k) for k in keep}, "say": say}


def record_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """Record the rule as stated, with the sentence the reply carries (``say``) once it is installed; or refuse with
    nothing written (the module says what a refusal's ``technical`` and ``to_smd`` mean)."""
    if broker.ledger is None or broker.establishment is None:
        raise ValueError("rule_record_stated needs the audit ledger and the establishment spool")
    no = may_state(broker, request.get("sender"))
    if no is not None:
        return no
    try:
        return _recorded(broker, request)
    except ForSmd as exc:
        return refused(str(exc), to_smd=True)
    except NotTheirRule as exc:
        return refused(str(exc))
    except (RecordRefused, EstablishmentValidationError) as exc:
        return refused(str(exc), technical=True)


__all__ = ["REASON", "RECORDED_BY", "VERB", "ForSmd", "may_state", "record_verb", "refused"]
