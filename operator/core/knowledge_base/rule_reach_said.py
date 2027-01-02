"""Which documents a rule covers and whose, as it was read, checked for what is allowed.

The Operator Agent, or the workspace, reads what the person meant and declares it. Nothing here reads a meaning; it
checks what was declared against the broker's own records:

* ABOUT: how the client's documents are written, wording or layout, the files saved with them, or how the Operator
  writes its emails to everyone there (:func:`emails`). Anything else is SMD's.
* THE KINDS (:func:`kinds`): any kind of document by its name, or every document. With none declared, the rule is for
  the one kind of all the work in the email's thread.
* WHOSE (:func:`whose`): everyone's; the sender's own; or another person's when one of the client's administrators
  says so, or when the work in the thread was made for them. A person is an address on the client's staff. Where the
  client has a roster of signing attorneys, documents go out under those names only, so a person there is one of them,
  and staff speak for the attorney the work was made for. Something LEARNED is always the person's whose document it
  was (:func:`made_for`), never the writer's to choose.
* WRITTEN TO WHOM (:func:`reader`): one of the readers the seat lists (``document_readers``; a law firm's when none).
* THE MATTER (:func:`matter`): the one piece of work the thread is on.

A record names its person twice: ``person``, their address, and ``attorney``, the roster's name or that address again;
and the work twice, ``subject`` and ``matter`` (:func:`owned`, ``rule_reach``). :func:`owner` is the one person any
record is for, whichever it carries.
"""

from __future__ import annotations

import contextlib
import re
from pathlib import Path
from typing import Any

from records_contract import both_names

from core.knowledge_base import rule_said
from workspace_broker import (
    handed,
    delivered_record,
    handed_return,
    handed_settle,
    medchron_ledger,
    msgraph_lookup,
    seat_config,
    task_intake,
)
from workspace_broker.broker_context import BrokerContext
from workspace_broker.recipient_policy import authored_policy
from core.knowledge_base.rule_record_words import NotTheirRule, RecordRefused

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


def _no_roster() -> bool:
    """Whether the client has no roster of attorneys at all. One that is there and cannot be read is not that."""
    from operator_connector_sdk.library import roster

    return roster.load().status == roster.ABSENT


def attorney_by_email(email: str, seat: str | Path | None = None) -> str | None:
    """The roster attorney whose emails include ``email``, by name. Staff signers carry no email, so are never found."""
    found = _roster(seat)
    who = found.by_email(email) if found is not None else None
    return who.name if who is not None else None


def _attorney(named: Any) -> Any:
    """The roster's attorney by name, or by an address of theirs."""
    found, said = _roster(), str(named or "")
    who = (found.by_name(said) or found.by_email(said)) if found is not None else None
    return who if who is not None and who.attorney else None


def attorney_by_name(name: str) -> str | None:
    """The roster's own name for the attorney called ``name``, or with that address; None for a staff signer, nobody, or no roster."""
    who = _attorney(name)
    return who.name if who is not None else None


def email_of(named: str) -> str:
    """The person's own address: the roster's for an attorney, else ``named`` when it is one, else ``""``."""
    who = _attorney(named)
    if who is not None:
        return str(who.emails[0]).strip().lower() if who.emails else ""
    return named.strip().lower() if "@" in named else ""


def owned(named: str) -> dict[str, str]:
    """How a record says it is ``named``'s: their address, and beside it the name a reader a release behind reads."""
    return {"person": email_of(named) or named, "attorney": attorney_by_name(named) or named}


def owner(record: dict[str, Any]) -> str:
    """The one person a record is for, folded, whichever of ``person`` and ``attorney`` it carries; ``""`` for
    everyone's. The roster is what makes an attorney's name and address one person."""
    named = str(record.get("attorney") or record.get("person") or "")
    return fold(email_of(named) or named)


def own(sender: str) -> str:
    """The name the sender's own documents go by: the roster's, or with no roster their address; ``""`` for staff of a
    client whose attorneys sign."""
    return attorney_by_email(sender) or (sender if _no_roster() else "")


def _settings(broker: BrokerContext) -> dict[str, Any]:
    try:
        doc = seat_config.load(Path(broker.customer_path), encoding="utf-8", on_missing="raise")
    except Exception as exc:
        raise RecordRefused(f"the seat's settings cannot be read now ({type(exc).__name__})") from exc
    return doc if isinstance(doc, dict) else {}


def _named(broker: BrokerContext, said: str) -> str:
    """Whom ``said`` names, as :func:`own` would: an attorney on the roster, or with no roster one of the client's
    staff, by address or by the name the seat has for them; ``""`` for nobody."""
    if not said or (name := attorney_by_name(said)) or not _no_roster():
        return name or "" if said else ""
    users = [u for u in _settings(broker).get("users") or () if isinstance(u, dict)]
    found = {str(u.get("email") or "").strip().lower() for u in users if fold(u.get("full_name")) == fold(said)}
    [who] = [said.lower()] if "@" in said else found if len(found) == 1 else [""]
    policy = authored_policy(broker.customer_path)
    return who if who and policy.allows_reply_to(who) and policy.device_reply_target(who) is None else ""


def administrator(broker: BrokerContext, sender: str) -> bool:
    return sender in (medchron_ledger.admins_from_customer_yaml(broker.customer_path) or ())


def _thread(broker: BrokerContext, internet_id: str) -> list[tuple[dict[str, Any], bool]]:
    """The handed request rows of this email's thread, each with whether it holds the email itself. A row that ended
    because its email asked for nothing held no work."""
    if broker.msgraph is None:
        raise ForSmd("there is no mailbox to read the email's thread in")
    talks = msgraph_lookup.conversation_ids(broker.msgraph, internet_id)
    conn = handed_return._connect(str(broker.audit_db_path))
    try:
        rows = conn.execute(
            "SELECT id, request_ref, conversation_id, document_class, matter_number, envelope_json FROM smd_owed "
            "WHERE reason != '' AND COALESCE(closed_why, '') NOT IN (?, ?)",
            both_names.spellings(handed_settle.closed_why(handed_settle.nothing_asked.FORM)),
        ).fetchall()
    finally:
        conn.close()
    held = [(dict(r), task_intake._holds(r, internet_id)) for r in rows]
    return [(r, ours) for r, ours in held if ours or r["conversation_id"] in talks]


def _of_row(row: dict[str, Any], own_email: bool) -> set[str]:
    """What each piece of work on a handed request row makes: a document kind, else ``?`` and its work kind, else ``""``
    (not known). The row an email of its own opened says nothing until a piece of work is on it."""
    tasks = handed.tasks_of(task_intake._json(row["envelope_json"]))
    found = {_of_task(task, row["document_class"] if len(tasks) == 1 else "") for task in tasks}
    return found - {""} if own_email else found


def _of_task(task: dict[str, Any], alone: str = "") -> str:
    """:func:`_of_row` of one piece of work. ``alone``: what its row makes, when it is the only one there."""
    klass, work_kind = str(task.get("document_class") or alone or ""), str(task.get("work_kind") or "")
    known = klass.partition(".")[0] or (f"?{work_kind}" if work_kind else "")
    return "demand_letter" if "demand" in (klass, work_kind) else known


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
    """The one person these delivered ``files`` were made for, or with none named, every file delivered in the
    email's thread, as :func:`own` names them; ``""`` when any delivery does not say or they say more than one."""
    db = str(broker.audit_db_path)
    if files:
        of = delivered_record.people_of(db)
        said = {of.get(f, "") for f in files}
    else:
        said = set(delivered_record.people_of(db, [r["id"] for r, _ in _thread(broker, internet_id)]).values())
    names = {_named(broker, n) for n in said}
    return names.pop() if len(names) == 1 else ""


def made_on(broker: BrokerContext, internet_id: str, owed_id: str) -> str:
    """The one person every file this request delivered was made for; ``""`` when it says none or more than one, or
    is no request of the email's own thread."""
    if owed_id not in {str(r["id"]) for r, _ in _thread(broker, internet_id)}:
        return ""
    names = {_named(broker, n) for n in delivered_record.people_of(str(broker.audit_db_path), [owed_id]).values()}
    return names.pop() if len(names) == 1 else ""


def kinds_made(broker: BrokerContext, files: list[str] | None = None, owed_id: str = "") -> set[str]:
    """What kind of document each of ``files`` was delivered as, or each file ``owed_id`` delivered: what its newest
    delivery that says so says. ``""`` stands for one no delivery says."""
    made: dict[str, str] = {}
    for row in delivered_record.deliveries(str(broker.audit_db_path)):
        tasks = handed.tasks_of(task_intake._json(row["envelope_json"]))
        for f in row["files"] if owed_id in ("", row["owed_id"]) else ():
            of = tasks if len(tasks) == 1 else [t for t in tasks if t.get("id") == f.get("task")]
            kind = _slug(_of_task(of[0], row["document_class"] if len(tasks) == 1 else "")) if of else ""
            file_id = str(f["file_id"])
            made[file_id] = kind if wording_rules_store.KIND_SLUG.match(kind) else made.get(file_id, "")
    return {made.get(f, "") for f in files} if files else set(made.values())


def by_staff(broker: BrokerContext, names: Any) -> bool:
    """Whether everybody a changed file names as having worked on it is one of the client's own people: on the roster,
    or in the seat's ``users``. False when it names nobody, and for SMD's own people, who work for the client."""
    said = {fold(n) for n in names} if isinstance(names, list) else set()
    found, policy = _roster(), authored_policy(broker.customer_path)
    ours = {fold(p.name) for p in found.people} if found is not None else set()
    for u in _settings(broker).get("users") or ():
        who = str(u.get("email") or "").strip().lower() if isinstance(u, dict) else ""
        if who and policy.allows_reply_to(who) and who.partition("@")[2] != RECORDED_BY.partition("@")[2]:
            ours |= {who, fold(u.get("full_name"))}
    return bool(said) and said <= ours - {""}


def whose(broker: BrokerContext, sender: str, internet_id: str, declared: Any) -> str | None:
    """The person whose own documents a stated rule is for, as :func:`own` names them; None for everyone's."""
    said = " ".join(str(declared or "").split())
    if said == EVERYONE:
        return None
    mine = own(sender)
    if said == SENDER:
        name = mine or made_for(broker, internet_id)  # staff, of the attorney whose work this is
    else:
        name = _named(broker, said)
        if name and name != mine and not administrator(broker, sender) and name != made_for(broker, internet_id):
            raise ForSmd("only an administrator may state a rule for another person's documents")
    if not name:
        raise ForSmd("it is for one person's own documents, and they are not on the client's roster or staff list")
    return name


def declared(
    broker: BrokerContext, internet_id: str, sender: str, request: dict[str, Any], attorney: str = ""
) -> dict[str, Any]:
    """What a rule the seat may not keep says it is for, as far as it can be told: the person and the kinds. Never raises :class:`ForSmd`; what cannot be told is left out."""
    said = " ".join(str(request.get("whose") or "").split())[:200]
    if not attorney and said == SENDER:
        attorney = own(sender)
        if not attorney:
            with contextlib.suppress(ForSmd):
                attorney = made_for(broker, internet_id)
    elif not attorney and said != EVERYONE:
        attorney = attorney_by_name(said) or said
    asked = request.get("kinds")
    named = [_slug(k) for k in asked] if isinstance(asked, list) else []
    who = owned(attorney) if attorney else {}
    out = {"output_class": OUTPUT_CLASS, **who, "doc_kinds": wording_rules_store.in_order(named)}
    return {k: v for k, v in out.items() if v}


def covers(reach: dict[str, Any], own: str = "") -> dict[str, Any]:
    """A kept rule's reach in the words a rule is declared in, for the second reading to weigh two by. ``own``: the
    person who is ``sender`` there."""
    who, named = owner(reach), str(reach.get("attorney") or reach.get("person") or "")
    whose = SENDER if who and who == owner({"attorney": own}) else named or EVERYONE
    said = {
        "kinds": reach.get("doc_kinds"),
        "whose": whose,
        "reader": reach.get("reader"),
        "matter": wording_rules_store.subject_of(reach),
    }
    return {k: v for k, v in said.items() if v}


def reader(broker: BrokerContext, declared: Any) -> str:
    """Whom the documents are written to, one of the readers the seat lists, or ``""`` for anybody."""
    said = str(declared or "")
    if said and said not in (wording_rules_store.readers_of(_settings(broker)) or wording_rules_store.READERS):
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
        tasks = handed.tasks_of(task_intake._json(row["envelope_json"]))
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
    "by_staff",
    "covers",
    "declared",
    "email_of",
    "emails",
    "fold",
    "kinds",
    "kinds_made",
    "made_for",
    "made_on",
    "matter",
    "own",
    "owned",
    "owner",
    "reader",
    "whose",
]
