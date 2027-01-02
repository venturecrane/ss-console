"""What somebody at the firm said about how work is done, stated as a rule or learned from a correction, kept.

    rule_record_stated   the Operator Agent's turn, its sweeper, and the workspace. The one way anything is kept
                         without SMD.
    rule_held            agent only: what waits for its second reading (``rule_held.py``).

WHO: anyone on the staff list the seat answers (``scope.inbound_allow_from``), never a device
(``scope.device_senders``) and never the Operator's own address (:func:`may_state`). What the Operator may do, how it
sends and who decides that stay the firm's administrators', and nothing here touches them.

WHAT: only how the client's own documents are written, or what is saved with them, under what name and where, for a kind
of document, or how the Operator writes its emails to everyone there. Whoever asks reads what the person meant and
declares it: ``rule``, one line; ``proof``, the person's own words for it; ``about``, ``kinds``, ``whose``, ``reader``,
``matter``; and ``how``, ``stated`` or ``learned``, with the ``evidence`` of what it was learned from.

WHAT CODE CHECKS, before anything is held:
* the email is a received message from them in this mailbox, logged arriving, and every piece of ``proof`` is word for
  word in what they wrote there, above anything quoted or forwarded;
* its reach is allowed (``rule_reach_said``). Something learned is only ever the person's whose document was
  corrected, read from our own delivery of it, and never for every document;
* a changed document, with nobody saying anything, counts only when a request of the firm's delivered it, the workspace
  gives the lines it reads the lesson from, and everybody the file names is the client's own
  (``rule_reach_said.by_staff``): a paper the other side worked on teaches nothing. Its kind is the delivery's;
* something ``asked`` for in one request alone is the person's whose document that request made, of its kind, and is no
  rule until it is asked again on another request.

HELD, THEN KEPT. It is held at once, so no email is ever read twice for it, and nobody waits. A second reading, by the
Operator's own model, says whether ``rule`` is what those words mean; ``rule_kept`` does what it answers. The turn
hands the answer over with the rule; the rest wait for the sweeper. The same words of the same email are held once.

A no says two things. ``technical``: the write failed, and SMD is paged. ``to_smd``: nothing failed, but the rule is
not one the seat records, so it goes to SMD to record by hand. With neither, it is not theirs to state or not their
words. Nobody is ever written to about something learned, or about a rule handed ``after_reply``: the asker says
that the reply to its email has gone, so there is no reply left for the sentence.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from core.knowledge_base import (
    preference_purge,
    rule_email,
    rule_held,
    rule_kept,
    rule_reach_said,
    rule_record_verbs,
    rule_said,
)
from workspace_broker import handed_mail
from workspace_broker.broker_context import BrokerContext
from workspace_broker.establishment_validation import EstablishmentValidationError, normalize_rule_text, require_address
from workspace_broker.recipient_policy import authored_policy, normalize_address
from core.knowledge_base.rule_reach import LEARNED, STATED
from core.knowledge_base.rule_reach_said import ForSmd
from core.knowledge_base.rule_record_words import NOT_IN_EMAIL, NotTheirRule, RecordRefused, stands_in

logger = logging.getLogger(__name__)

VERB, HELD = "rule_record_stated", "rule_held"
RULE_MAX, PROOF_MAX, OWN_MAX = 600, 2000, 20_000
SAID, EDIT, ASKED = rule_kept.SAID, rule_kept.EDIT, rule_kept.ASKED
CHANGED_MAX = 4000
NO_EMAIL = {"graph_message_id": "", "internet_message_id": "", "received_at": "", "subject": ""}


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


def _subject(
    broker: BrokerContext, internet_id: str, sender: str, request: dict[str, Any], person: str
) -> dict[str, Any]:
    """The rule's reach as declared, once every part of it is allowed. Raises :class:`ForSmd` when one is not.
    ``person``: whose something learned is; "" for a stated rule, which declares it."""
    about = str(request.get("about") or "")
    if about == rule_said.wording_rules_store.ABOUT_EMAILS and not person:
        reach = {"property": rule_reach_said.PROPERTY, "doc_kinds": rule_reach_said.emails(request)}
        return {"output_class": rule_reach_said.OUTPUT_CLASS, **reach}
    prop = rule_reach_said.ABOUT.get(about)
    if prop is None:
        raise ForSmd(
            "it is not about how the client's documents are written or saved, or how the Operator's emails are written"
        )
    named = person or rule_reach_said.whose(broker, sender, internet_id, request.get("whose"))
    kinds = rule_reach_said.kinds(broker, internet_id, request.get("kinds"))
    if person and rule_said.wording_rules_store.EVERY in kinds:
        raise ForSmd("something learned is for the kind of document it was learned on, never every one")
    work = rule_reach_said.matter(broker, internet_id, request.get("matter"))
    only = {
        **(rule_reach_said.owned(named) if named else {}),
        "reader": rule_reach_said.reader(broker, request.get("reader")),
        "matter": work,
        "subject": work,
    }
    fields = {"output_class": rule_reach_said.OUTPUT_CLASS, "property": prop, "doc_kinds": kinds}
    return {**fields, **{k: v for k, v in only.items() if v}}


def _proof(own: str, raw: Any) -> list[str]:
    """The person's own words for it, each piece found in what they wrote."""
    pieces = [" ".join(p.split()) if isinstance(p, str) else "" for p in raw] if isinstance(raw, list) else []
    if not pieces or not all(any(c.isalnum() for c in p) and stands_in(own, [p]) for p in pieces):
        raise NotTheirRule(NOT_IN_EMAIL)
    if sum(len(p.encode()) for p in pieces) > PROOF_MAX:
        raise NotTheirRule("the words it rests on are longer than one rule's")
    return pieces


def _evidence(broker: BrokerContext, request: dict[str, Any], email: dict[str, str]) -> list[dict[str, str]]:
    """What it was learned from: each a thing ``said`` in this email, of a document we delivered when one is named; an
    ``edit`` of one, by the client's own people; or a thing ``asked`` for in this email, on the request that answered
    it. ``request`` is the workspace's own name for the request it was noticed on."""
    raw = request.get("evidence")
    raw = raw if isinstance(raw, list) and raw else [{"kind": SAID}]
    out: list[dict[str, str]] = []
    outside = False
    for e in raw[: rule_kept.EVIDENCE_MAX]:
        e = e if isinstance(e, dict) else {}
        kind, file, on = (" ".join(str(e.get(k) or "").split())[:200] for k in ("kind", "file", "request"))
        if kind in (SAID, ASKED) and email["internet_message_id"] and (kind == SAID or on):
            at = rule_record_verbs.stated_at(email["received_at"])
            seen = {"kind": kind, "file": file, "request": on, "email": email["internet_message_id"], "at": at}
            seen["file" if kind == ASKED else "request"] = ""
        elif kind == EDIT and file:
            if not e.get("changed") or not rule_reach_said.by_staff(broker, e.get("by")):
                outside = True
                continue
            seen = {"kind": EDIT, "file": file, "request": on}
            seen["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        else:
            raise NotTheirRule("the evidence is neither something in this email nor a change to a named document")
        out.append({k: v for k, v in seen.items() if v})
    if outside and not out:
        raise NotTheirRule("the document does not show that only the client's own people changed it")
    return out


def _only_changed(request: dict[str, Any]) -> bool:
    """Whether it was learned from changed documents alone: no email says it, so none is read for it."""
    seen = request.get("evidence")
    kinds = {e.get("kind") for e in seen if isinstance(e, dict)} if isinstance(seen, list) else set()
    return request.get("how") == LEARNED and kinds == {EDIT}


def _changed(request: dict[str, Any], evidence: list[dict[str, str]]) -> str:
    """The lines that say what was changed in the documents it was learned from, for the second reading."""
    files, given = {e["file"] for e in evidence if e["kind"] == EDIT}, request.get("evidence") or ()
    of = [e.get("changed") for e in given if isinstance(e, dict) and e.get("kind") == EDIT and e.get("file") in files]
    lines = [" ".join(line.split()) for each in of if isinstance(each, list) for line in map(str, each)]
    return "\n".join(lines)[:CHANGED_MAX]


def _learned_on(broker: BrokerContext, ref: str, declared: Any, evidence: list[dict[str, str]]) -> tuple[str, Any]:
    """``(whose it is, the kinds it is for)``, each from our own record of what was delivered; the kinds as declared
    only where the person's words are about a document we made before."""
    files, kinds = [e["file"] for e in evidence if e.get("file")], {e["kind"] for e in evidence}
    if ASKED in kinds:
        [on, *more] = {e["request"] for e in evidence if e["kind"] == ASKED}
        made = set() if more or files else rule_reach_said.kinds_made(broker, owed_id=on)
        said = {rule_reach_said._slug(k) for k in declared} if isinstance(declared, list) else set()
        kind = said if len(said) == 1 and said <= made else made
        return (rule_reach_said.made_on(broker, ref, on) if len(kind) == 1 and kind != {""} else ""), [*kind]
    person = rule_reach_said.made_for(broker, ref, files)
    if kinds == {EDIT}:
        made = rule_reach_said.kinds_made(broker, files)
        return (person if len(made) == 1 and made != {""} else ""), [*made]
    return person, declared


def _item(broker: BrokerContext, request: dict[str, Any]) -> dict[str, Any]:
    """The row to hold, every part of it checked, with ``key``, the email and words it rests on, and ``no``: why it is
    SMD's to record by hand, or ``""``. Raises :class:`NotTheirRule`, or :class:`RecordRefused` for a failed read."""
    how = str(request.get("how") or STATED)
    if how not in (STATED, LEARNED):
        raise NotTheirRule("it is neither stated nor learned")
    try:
        rule = normalize_rule_text(request.get("rule"))
    except EstablishmentValidationError as exc:
        raise NotTheirRule(str(exc)) from exc
    if len(rule) > RULE_MAX:
        raise NotTheirRule(f"a rule is one line of at most {RULE_MAX} characters")
    message_id = str(request.get("message_id") or "").strip()
    if message_id:
        sender = require_address(request.get("sender"), "sender")
        email, own = rule_record_verbs._evidence(broker, sender, message_id)
    else:
        sender, email, own = "", NO_EMAIL, ""
    evidence = _evidence(broker, request, email) if how == LEARNED else []
    said = not evidence or any(e["kind"] != EDIT for e in evidence)
    if said and not message_id:
        raise NotTheirRule("no email was named")
    proof = _proof(own, request.get("proof")) if said else []
    ref, person = email["internet_message_id"], ""
    if how == LEARNED:
        person, kinds = _learned_on(broker, ref, request.get("kinds"), evidence)
        if not person:
            raise NotTheirRule("no delivery of ours says whose document, of which kind, it was learned on")
        request = {**request, "kinds": kinds}
        sender = sender or rule_reach_said.email_of(person)
        if not sender:
            raise NotTheirRule("the person whose document it was has no address on record")
    about_emails = request.get("about") == rule_said.wording_rules_store.ABOUT_EMAILS
    source = ref if said else "\n".join([EDIT, *(e["file"] for e in evidence)])
    payload = {k: str(request.get(k) or "") for k in ("about", "whose", "reader", "matter")}
    payload |= {"key": rule_held.key_of(source, proof or [rule], about_emails), "email": email, "proof": proof}
    payload |= {"own_text": own[:OWN_MAX], "how": how, "evidence": evidence}
    payload |= {"changed": _changed(request, evidence)}
    payload |= {"after_reply": bool(request.get("after_reply"))}
    item = {"sender": sender, "rule": rule, "payload": payload, "no": ""}
    try:
        item["subject"] = _subject(broker, ref, sender, request, person)
    except ForSmd as exc:
        # Whose and which documents it says it is for, so a removal of that person's finds the words SMD is left with.
        item |= {"no": str(exc), "subject": rule_reach_said.declared(broker, ref, sender, request, person)}
        payload["no"] = item["no"]  # SMD's from the start: never offered for a reading, whatever stops below
    return item


def _hold(broker: BrokerContext, item: dict[str, Any], turn: bool) -> tuple[dict[str, Any], bool]:
    """``(the row that holds this rule on these words, whether it is this item's)``: written now, or the one already
    there. Another rule on the same words is another row, and the second reading says when the two are one. What a
    person states takes the place of what was only learned from the same words, and a turn says it better than the
    workspace did. Under the establishment lock."""
    pending, key = rule_record_verbs._store(broker).pending, item["payload"]["key"]
    found = rule_held.find(pending, key, item["rule"])
    if found is None and item["payload"]["how"] == STATED:
        found = rule_held.lesson_on(pending, key)
    if found is None:
        return rule_held.put(pending, item), True
    if found["kind"] != rule_held.KIND:  # committed
        return found, False
    learned = (found["payload"] or {}).get("how") == LEARNED
    stronger = item["payload"]["how"] == STATED and learned
    if turn and not (found["payload"] or {}).get("became") or rule_held.is_open(found) and stronger:
        return rule_held.put(pending, item, found["proposal_id"]), True
    return found, False


def _given(broker: BrokerContext, request: dict[str, Any], root: bool) -> dict[str, Any]:
    """A new item: held, and settled now when it came with the second reading's answer."""
    turn = not root and bool(request.get("read"))
    with broker._establish_lock:
        preference_purge.read_back(broker)  # a rule just taken back is gone before its words are looked for
    item = _item(broker, request)
    if item["no"] and (not root or item["payload"]["how"] == LEARNED):
        raise ForSmd(item["no"])  # the turn's own item says so; nothing learned is ever SMD's
    with broker._establish_lock:
        row, ours = _hold(broker, item, turn)
    if item["no"]:
        if ours:
            rule_kept.to_smd(broker, row, item["no"])
        raise ForSmd(item["no"])
    if not turn and rule_held.is_open(row):
        return {"ok": True, "accepted": True, "held": row["proposal_id"]}
    if not ours:
        return rule_kept.already(broker, row, request, item["payload"]["email"]["internet_message_id"])
    return rule_kept.settle(broker, row, request, turn=True)


def _waited(broker: BrokerContext, request: dict[str, Any], caller: int) -> dict[str, Any]:
    """The sweeper's answer for a row it was shown. The row says what is kept, never the request."""
    row = rule_record_verbs._store(broker).pending.get(str(request["held"]).strip().lower())
    if row is None or (row["payload"] or {}).get("key") is None:
        raise NotTheirRule("nothing is held under that id")
    if not rule_held.is_open(row):
        return rule_kept.already(broker, row, request)
    if not rule_held.is_theirs(row, caller):
        raise NotTheirRule("another reader has it now")
    if row["payload"]["email"]["graph_message_id"] and (no := may_state(broker, row["instructed_by"])) is not None:
        if not no["technical"]:
            rule_kept.drop(broker, row)
        return no
    return rule_kept.settle(broker, row, request, turn=False)


def _of_a_row(broker: BrokerContext, request: dict[str, Any], pid: int) -> dict[str, Any]:
    """A rule from a workspace one release behind, which names the handed row and no email: asked of each message the
    requester sent there, the request first, until one carries the words. A refusal that says more than "not their
    words" is the answer."""
    if broker.msgraph is None:
        raise RecordRefused("this seat has no mailbox to read the request from")
    out = refused("no email was named")
    for gid in handed_mail.from_the_requester(str(broker.audit_db_path or ""), broker.msgraph, request["owed_id"]):
        out = record_verb(broker, VERB, {**request, "message_id": gid}, pid, 0)
        if out["accepted"] or out["technical"] or out["to_smd"]:
            break
    return out


def record_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], pid: int, uid: int | None
) -> dict[str, Any]:
    """Hold it (``held``: its id, which stays its name), and settle it when the second reading's answer is there:
    ``say`` is the sentence the reply carries once a stated rule is installed. Or refuse with nothing held (the module
    says what a refusal's ``technical`` and ``to_smd`` mean)."""
    if broker.ledger is None or broker.establishment is None:
        raise ValueError("rule_record_stated needs the audit ledger and the establishment spool")
    root = uid == 0
    try:
        if request.get("held") and not root:
            return _waited(broker, request, pid)
        if root and _only_changed(request):  # it is the person's whose document was changed, whoever wrote what email
            request = {k: v for k, v in request.items() if k not in ("owed_id", "message_id", "sender")}
        if root and request.get("owed_id") and not request.get("message_id"):
            return _of_a_row(broker, request, pid)
        if root and request.get("message_id"):  # the workspace names the email; the mailbox says who wrote it
            sender = rule_email.read(broker, str(request["message_id"]).strip())["sender"]
            request = {**request, "sender": sender}
        if (request.get("message_id") or not root) and (no := may_state(broker, request.get("sender"))) is not None:
            return no
        return _given(broker, request, root)
    except ForSmd as exc:
        return refused(str(exc), to_smd=True)
    except NotTheirRule as exc:
        return refused(str(exc))
    except (RecordRefused, EstablishmentValidationError) as exc:
        return refused(str(exc), technical=True)


def held_verb(
    broker: BrokerContext, _action: str, _request: dict[str, Any], pid: int, _uid: int | None
) -> dict[str, Any]:
    """``held``: ``{id, request, own_text, theirs}`` for each row to read now, which is this caller's alone for
    a while. ``request`` goes back whole with the answer; ``theirs`` is what it may be the same as, or take the place
    of. One that cannot be shown now is left out, and ends as one never read does; it never keeps back the others."""
    if broker.ledger is None or broker.establishment is None:
        return {"ok": True, "held": []}
    store = rule_record_verbs._store(broker)
    with broker._establish_lock:
        preference_purge.read_back(broker)
        store.pending.sweep(ledger=broker.ledger)
        rows = rule_held.claim(store.pending, pid)
    held = []
    for row in rows:
        try:
            held.append(_shown(broker, row))
        except Exception:  # this row's own: it was offered, so it is not here again until its time
            logger.exception("held rule %s could not be shown", row["proposal_id"])
    return {"ok": True, "held": held}


def _shown(broker: BrokerContext, row: dict[str, Any]) -> dict[str, Any]:
    p = row["payload"]
    said = {k: p[k] for k in ("proof", "about", "whose", "reader", "matter", "how", "evidence", "changed") if p.get(k)}
    said |= {"held": row["proposal_id"], "rule": row["text"], "kinds": row["subject"]["doc_kinds"]}
    if p["how"] == LEARNED:
        said["whose"] = row["subject"]["attorney"]
    if p["email"]["graph_message_id"]:
        said |= {"sender": row["instructed_by"], "message_id": p["email"]["graph_message_id"]}
    said.setdefault("proof", [])
    theirs = rule_kept.beside(broker, row)
    return {"id": row["proposal_id"], "request": said, "own_text": p.get("own_text") or "", "theirs": theirs}


__all__ = ["HELD", "VERB", "ForSmd", "held_verb", "may_state", "record_verb", "refused"]
