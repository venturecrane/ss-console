"""Which documents a rule covers and whose, as it was read, checked for what is allowed.

The Operator Agent, or the workspace, reads what the person meant and declares it. Nothing here reads a meaning; it
checks what was declared against the broker's own records:

* ABOUT: how the client's documents are written, wording or layout, the files saved with them, or how the Operator
  writes its emails to everyone there (:func:`emails`). Anything else is SMD's.
* THE KINDS (:func:`kinds`): any kind of document by its name, or every document. With none declared, the rule is for
  the one kind of all the work in the email's thread.
* WHOSE (:func:`whose`): everyone's; the sender's own when the roster has them as a signing attorney; or another
  attorney's when one of the firm's administrators says so, or when the work in the thread was made for that attorney.
  Something LEARNED is always the attorney's whose document it was (:func:`made_for`), never the writer's to choose.
* THE MATTER (:func:`matter`): the one the work in the thread is on.
"""

from __future__ import annotations

import contextlib
import re
from pathlib import Path
from typing import Any

from . import (
    handover,
    delivered_record,
    handover_return,
    handover_settle,
    medchron_ledger,
    msgraph_lookup,
    rule_said,
    task_intake,
)
from .broker_context import BrokerContext
from .rule_record_words import NotTheirRule

wording_rules_store = rule_said.wording_rules_store
EVERYONE, SENDER = "everyone", "sender"
#: Who committed it, on the installed rule: SMD's operations address (the intake requires any non-empty address).
RECORDED_BY = "team@smd.services"
OUTPUT_CLASS, PROPERTY = "work_product", "voice"
#: What a rule is said to be about -> the store's property for it (shared.wording_rules ``PROPERTIES``).
ABOUT = {"wording": PROPERTY, "layout": "format", "files": PROPERTY}


class ForSmd(NotTheirRule):
    """A rule the seat does not record itself: SMD records it by hand."""


def fold(name: Any) -> str:
    """A name as the roster finds it: spacing run together, case folded."""
    return re.sub(r"\s+", " ", str(name or "")).strip().casefold()


def _roster(seat: str | Path | None = None) -> Any:
    """The roster by its one reader (ADR 0094); None when none is installed or it cannot be read. The seat image copies
    that one SDK file into the broker (operator/templates/Dockerfile). Imported here, not at the top: a process that
    loads the broker's verbs without the SDK on its path never asks who an email belongs to."""
    from operator_connector_sdk.library import roster

    found = roster.load(seat)
    return found if found.status == roster.OK else None


def attorney_by_email(email: str, seat: str | Path | None = None) -> str | None:
    """The roster attorney whose emails include ``email``, by name. Staff signers carry no email, so are never found."""
    found = _roster(seat)
    who = found.by_email(email) if found is not None else None
    return who.name if who is not None else None


def _attorney(name: Any) -> Any:
    found = _roster()
    who = found.by_name(str(name or "")) if found is not None else None
    return who if who is not None and who.attorney else None


def attorney_by_name(name: str) -> str | None:
    """The roster's own name for the attorney called ``name``; None for a staff signer, nobody, or no roster."""
    who = _attorney(name)
    return who.name if who is not None else None


def email_of(attorney: str) -> str:
    """The attorney's own address on the roster, or ``""``."""
    who = _attorney(attorney)
    return str(who.emails[0]).strip().lower() if who is not None and who.emails else ""


def administrator(broker: BrokerContext, sender: str) -> bool:
    return sender in (medchron_ledger.admins_from_customer_yaml(broker.customer_path) or ())


def _thread(broker: BrokerContext, internet_id: str) -> list[tuple[dict[str, Any], bool]]:
    """The hand-over rows of this email's thread, each with whether it holds the email itself. A row that ended
    because its email asked for nothing held no work."""
    if broker.msgraph is None:
        raise ForSmd("there is no mailbox to read the email's thread in")
    talks = msgraph_lookup.conversation_ids(broker.msgraph, internet_id)
    conn = handover_return._connect(str(broker.audit_db_path))
    try:
        rows = conn.execute(
            "SELECT id, request_ref, conversation_id, document_class, matter_number, envelope_json FROM smd_owed "
            "WHERE reason != '' AND COALESCE(closed_why, '') != ?",
            (handover_settle.closed_why(handover_settle.nothing_asked.FORM),),
        ).fetchall()
    finally:
        conn.close()
    held = [(dict(r), task_intake._holds(r, internet_id)) for r in rows]
    return [(r, ours) for r, ours in held if ours or r["conversation_id"] in talks]


def _of_row(row: dict[str, Any], own_email: bool) -> set[str]:
    """What each piece of work on a hand-over row makes: a document kind, else ``?`` and its work kind, else ``""``
    (not known). The row an email of its own opened says nothing until a piece of work is on it."""
    tasks, found = handover.tasks_of(task_intake._json(row["envelope_json"])), set()
    for task in tasks:
        klass = str(task.get("document_class") or (row["document_class"] if len(tasks) == 1 else "") or "")
        work_kind = str(task.get("lane") or "")
        known = klass.partition(".")[0] or (f"?{work_kind}" if work_kind else "")
        found.add("demand_letter" if "demand" in (klass, work_kind) else known)
    return found - {""} if own_email else found


def _slug(kind: Any) -> str:
    """A kind as the store keeps it: a variant (``.<variant>``) is its kind."""
    return "_".join(str(kind).casefold().replace("-", " ").split()).partition(".")[0]


def kinds(broker: BrokerContext, internet_id: str, declared: Any) -> list[str]:
    """The kinds the rule covers. Raises :class:`ForSmd` for one that is no kind's name, or when there is none."""
    asked = list(dict.fromkeys(_slug(k) for k in declared)) if isinstance(declared, list) else []
    every = wording_rules_store.EVERY
    if every in asked or set(asked) >= set(wording_rules_store.KINDS):
        return [every]
    if not asked and internet_id:
        asked = sorted({k for row, ours in _thread(broker, internet_id) for k in _of_row(row, ours)})
        if len(asked) != 1:
            raise ForSmd("no kind of document was given, and the email's thread does not hold one kind alone")
    apart = {wording_rules_store.OPERATOR_EMAILS, wording_rules_store.NAMED_IN_RULE}
    if not asked or apart & set(asked) or not all(wording_rules_store.KIND_SLUG.match(k) for k in asked):
        raise ForSmd("it names no kind of document the firm's rules can be kept for")
    return wording_rules_store.in_order(asked)


def emails(request: dict[str, Any]) -> list[str]:
    """The one value a rule about the Operator's own emails is kept under. Raises :class:`ForSmd` unless it is for
    everyone's: one person's is a preference of theirs, never a rule."""
    alone = [wording_rules_store.OPERATOR_EMAILS]
    everyones = " ".join(str(request.get("whose") or "").split()) == EVERYONE
    if not everyones or request.get("reader") or request.get("matter") or (request.get("kinds") or alone) != alone:
        raise ForSmd("a rule about the Operator's emails is for everyone here, and names no document and no reader")
    return alone


def made_for(broker: BrokerContext, internet_id: str, files: list[str] | None = None) -> str:
    """The one attorney these delivered ``files`` were made for, or with none named, every file delivered in the
    email's thread; by the roster's name, ``""`` when any delivery does not say or they say more than one."""
    db = str(broker.audit_db_path)
    if files:
        of = delivered_record.attorneys_of(db)
        said = {of.get(f, "") for f in files}
    else:
        said = set(delivered_record.attorneys_of(db, [r["id"] for r, _ in _thread(broker, internet_id)]).values())
    names = {attorney_by_name(n) or "" for n in said}
    return names.pop() if len(names) == 1 else ""


def whose(broker: BrokerContext, sender: str, internet_id: str, declared: Any) -> str | None:
    """The attorney whose own documents a stated rule is for, by the roster's name; None for everyone's."""
    said = " ".join(str(declared or "").split())
    if said == EVERYONE:
        return None
    own = attorney_by_email(sender)
    if said == SENDER:
        name = own or made_for(broker, internet_id)  # staff, of the attorney whose work this is
    else:
        name = attorney_by_name(said)
        if name and name != own and not administrator(broker, sender) and name != made_for(broker, internet_id):
            raise ForSmd("only an administrator may state a rule for another attorney's documents")
    if not name:
        raise ForSmd("it is for one person's own documents, and the roster does not have them as a signing attorney")
    return name


def declared(
    broker: BrokerContext, internet_id: str, sender: str, request: dict[str, Any], attorney: str = ""
) -> dict[str, Any]:
    """What a rule the seat may not keep says it is for, as far as it can be told: the attorney, by the roster's name
    when it has them, and the kinds. Never raises :class:`ForSmd`; what cannot be told is left out."""
    said = " ".join(str(request.get("whose") or "").split())[:200]
    if not attorney and said == SENDER:
        attorney = attorney_by_email(sender) or ""
        if not attorney:
            with contextlib.suppress(ForSmd):
                attorney = made_for(broker, internet_id)
    elif not attorney and said != EVERYONE:
        attorney = attorney_by_name(said) or said
    asked = request.get("kinds")
    named = [_slug(k) for k in asked] if isinstance(asked, list) else []
    out = {"output_class": OUTPUT_CLASS, "attorney": attorney, "doc_kinds": wording_rules_store.in_order(named)}
    return {k: v for k, v in out.items() if v}


def covers(reach: dict[str, Any], own: str = "") -> dict[str, Any]:
    """A kept rule's reach in the words a rule is declared in, for the second reading to weigh two by. ``own``: the
    attorney who is ``sender`` there."""
    attorney = str(reach.get("attorney") or "")
    whose = SENDER if attorney and fold(attorney) == fold(own) else attorney or EVERYONE
    said = {
        "kinds": reach.get("doc_kinds"),
        "whose": whose,
        "reader": reach.get("reader"),
        "matter": reach.get("matter"),
    }
    return {k: v for k, v in said.items() if v}


def reader(declared: Any) -> str:
    """Whom the documents are written to, or ``""`` for anybody."""
    said = str(declared or "")
    if said and said not in wording_rules_store.READER_WORDS:
        raise ForSmd("it is for documents written to a reader the firm's rules are not kept for")
    return said


def matter(broker: BrokerContext, internet_id: str, declared: Any) -> str:
    """The one matter the rule is for, ``""`` for every one. A rule for one matter is never kept wider, so one the
    thread's work is not on is SMD's."""
    said = " ".join(str(declared or "").split())
    if not said:
        return ""
    on: set[str] = set()
    for row, _ours in _thread(broker, internet_id) if internet_id else ():
        tasks = handover.tasks_of(task_intake._json(row["envelope_json"]))
        on |= {str(t.get("matter_number") or row["matter_number"] or "") for t in tasks}
    if on - {""} != {said}:
        raise ForSmd("it is for one matter, and the work in the email's thread is not on that matter alone")
    return said


__all__ = [
    "ABOUT",
    "EVERYONE",
    "OUTPUT_CLASS",
    "PROPERTY",
    "RECORDED_BY",
    "SENDER",
    "ForSmd",
    "administrator",
    "attorney_by_email",
    "attorney_by_name",
    "covers",
    "declared",
    "email_of",
    "emails",
    "fold",
    "kinds",
    "made_for",
    "matter",
    "reader",
    "whose",
]
