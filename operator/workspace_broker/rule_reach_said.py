"""Which documents a stated rule covers and whose, as the Operator Agent read them, checked for what is allowed.

The Operator Agent reads what the person meant and declares it. Nothing here reads a meaning; it checks three things
against the broker's own records, and the reply then says back exactly what was recorded, so a wrong reading is seen
and taken back:

* ABOUT: how the client's documents are written, wording or layout, the files saved with them, or how the Operator writes its emails to everyone
  there (:func:`emails`). Anything else is SMD's.
* THE KINDS (:func:`kinds`): each one a kind the firm's rules are kept for, or the one value for the documents the
  rule's own words name. With none declared, the rule is for the one
  kind of all the work in the email's thread.
* WHOSE (:func:`whose`): everyone's, the sender's own when the roster has them as a signing attorney, or another
  attorney's own when one of the firm's administrators says so.
"""

from __future__ import annotations

from typing import Any

from records_contract import both_names

from . import (
    handover,
    handover_return,
    handover_settle,
    task_intake,
    medchron_ledger,
    msgraph_lookup,
    preference_record,
    rule_said,
)
from .broker_context import BrokerContext
from .rule_record_words import NotTheirRule

EVERYONE, SENDER = "everyone", "sender"


class ForSmd(NotTheirRule):
    """A rule the seat does not record itself: SMD records it by hand."""


def administrator(broker: BrokerContext, sender: str) -> bool:
    return sender in (medchron_ledger.admins_from_customer_yaml(broker.customer_path) or ())


def _of_row(row: Any, own_email: bool) -> set[str]:
    """What each piece of work on a handed request row makes: a document kind, else its kind of work, else ``""`` (not
    known). The row an email of its own opened says nothing until a piece of work is on it."""
    tasks, found = handover.tasks_of(task_intake._json(row["envelope_json"])), set()
    for task in tasks:
        klass = str(task.get("document_class") or (row["document_class"] if len(tasks) == 1 else "") or "")
        work_kind = str(task.get("lane") or "")
        found.add("demand_letter" if "demand" in (klass, work_kind) else klass.partition(".")[0] or work_kind)
    return found - {""} if own_email else found


def thread_work(broker: BrokerContext, internet_id: str) -> set[str]:
    """What every piece of work the broker's handed request rows hold for this email's thread makes. A row that ended
    because its email asked for nothing held no work."""
    if broker.msgraph is None:
        raise ForSmd("there is no mailbox to read the email's thread in")
    talks = msgraph_lookup.conversation_ids(broker.msgraph, internet_id)
    conn = handover_return._connect(str(broker.audit_db_path))
    try:
        rows = conn.execute(
            "SELECT request_ref, conversation_id, document_class, envelope_json FROM smd_owed "
            "WHERE reason != '' AND COALESCE(closed_why, '') NOT IN (?, ?)",
            both_names.spellings(handover_settle.closed_why(handover_settle.nothing_asked.FORM)),
        ).fetchall()
    finally:
        conn.close()
    found: set[str] = set()
    for row in rows:
        ours = task_intake._holds(row, internet_id)
        if ours or row["conversation_id"] in talks:
            found |= _of_row(row, ours)
    return found


def kinds(broker: BrokerContext, internet_id: str, declared: Any) -> list[str]:
    """The kinds the rule covers. Raises :class:`ForSmd` for one that is not known, or when there is none."""
    asked = [str(k) for k in declared] if isinstance(declared, list) else []
    if set(asked) >= set(rule_said.wording_rules_store.KINDS):  # every document, so also any the rule names itself
        asked = [k for k in asked if k != rule_said.wording_rules_store.NAMED_IN_RULE]
    if set(asked) - {*rule_said.wording_rules_store.KINDS, rule_said.wording_rules_store.NAMED_IN_RULE}:
        raise ForSmd("it is for a kind of document the firm's rules are not kept for")
    if asked:
        return rule_said.wording_rules_store.in_order(asked)
    work = thread_work(broker, internet_id)
    if len(work) != 1 or not work <= set(rule_said.wording_rules_store.KINDS):
        raise ForSmd("no kind of document was given, and the email's thread does not hold that one kind alone")
    return list(work)


def emails(request: dict[str, Any]) -> list[str]:
    """The one value a rule about the Operator's own emails is kept under. Raises :class:`ForSmd` unless it is for
    everyone's: one person's is a preference of theirs, never a rule."""
    alone = [rule_said.wording_rules_store.OPERATOR_EMAILS]
    everyones = " ".join(str(request.get("whose") or "").split()) == EVERYONE
    if not everyones or request.get("reader") or (request.get("doc_kinds") or alone) != alone:
        raise ForSmd("a rule about the Operator's emails is for everyone here, and names no document and no reader")
    return alone


def whose(broker: BrokerContext, sender: str, declared: Any) -> str | None:
    """The attorney whose own documents the rule is for, by the roster's name; None for everyone's."""
    said = " ".join(str(declared or "").split())
    if said == EVERYONE:
        return None
    own = preference_record.attorney_by_email(sender)
    if said == SENDER:
        name = own
    else:
        name = preference_record.attorney_by_name(said)
        if name is not None and name != own and not administrator(broker, sender):
            raise ForSmd("only an administrator may state a rule for another attorney's documents")
    if name is None:
        raise ForSmd("it is for one person's own documents, and the roster does not have them as a signing attorney")
    return name


def reader(declared: Any) -> str:
    """Whom the documents are written to, or ``""`` for anybody."""
    said = str(declared or "")
    if said and said not in rule_said.wording_rules_store.READER_WORDS:
        raise ForSmd("it is for documents written to a reader the firm's rules are not kept for")
    return said


__all__ = ["EVERYONE", "SENDER", "ForSmd", "administrator", "emails", "kinds", "reader", "thread_work", "whose"]
