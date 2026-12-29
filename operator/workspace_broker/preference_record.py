"""A signer's sentence from their revision request, kept as their rule for that kind (2026-12-22).

    preference_record   root only: the firm's workspace, through ``tasks.handover_seat prefer``, before
                        the work is saved and its reply goes.

WHY. Every revision an attorney asks for is a correction the next draft of the kind repeats unless
somebody keeps it. When the attorney says, in the revision request, how they want EVERY document of
the kind written ("Put the verification on its own page in every response."), the workspace lead
names that sentence in its result (``preferences``), and this verb keeps it as a rule scoped to that
attorney and the documents they meant, so their next one is written that way the first time.

WHO DECIDES WHAT. The lead decides whether a sentence states a general preference or only fixes this
document; code never judges that (no word lists). Code decides only that the sentence is really the
signer's own, and keeps it:

* the hand-over row names the request email (``request_graph_id``) and its thread; the requester is
  that email's sender, read from the mailbox, never from the request;
* the requester is an ATTORNEY on the firm's roster by their own email (read by the roster's one
  reader, operator_connector_sdk.library.roster, which the seat image copies into the broker), and is
  the signer the workspace laid the row's files for: anybody else's sentence, a paralegal's, a staff
  signer's (staff carry no email) or an attorney's on another attorney's document, is not recorded;
* the sentence is checked against the mailbox the way SMD's own recorder checks one
  (``rule_record_verbs.preview``): a message the requester sent into this Inbox, logged arriving, the
  words verbatim in what they wrote (quoted history off; ``quote`` is one text or a list of pieces in the order
  they stand, joined), at most :data:`MAX_CHARS` characters; each
  message of theirs in the thread up to the claim is tried, the request first;
* ``kind`` says which documents they meant: one of the store's own kinds
  (``shared.wording_rules_store.KINDS``; the seat image copies that file into the broker), or, for any others
  (2026-12-29), plain words of at most ``SCOPE_MAX`` characters, kept as they were given (``AS_SAID`` and ``scope``).
  No code judges what those words cover, or whether they are the ones the attorney would use: the workspace's Checker
  read them against the email, and the attorney is told them. ``about`` says whether it is about wording or layout
  (:data:`ABOUT`, the store's two properties);
* at most :data:`PER_ATTORNEY_KIND` such rules per attorney and kind (or words for which), and none once the property
  holds :data:`PROPERTY_CAP` rules (the applier's own ceiling is shared with every confirmed rule); a
  rule whose install failed counts toward neither, and the purge removes it (``failed``);
* the same sentence for the same attorney and kind is recorded once: asked again (a lost answer
  retried) it answers ``already_recorded``.

ONE SENTENCE, ONE RULE. The Operator's own turn on the email owns a standing rule stated there
(``rule_record_stated``): it runs first, and the reply names the rule. So a sentence of an email it recorded a rule
from, for the attorney or for everyone, answers ``already_recorded`` here, and one the sender has taken back since is
not kept again, whatever documents it is now said to be for (:func:`_the_seats`). Whole sentences of the same email
are compared, never a part of one. This path keeps the sentences that turn did not record.

THEY ARE TOLD, BY CODE, ONLY WHAT IS TRUE (:func:`_told`). A rule kept here is noted for the request's one reply
(``rule_said``), which carries its sentence only while the installed store holds the rule. No sentence of the
workspace's own says a rule was kept.

THEN the install path every rule takes (``rule_record_verbs._record``), the audit row and the
installed rule marked (``preference_marker``). Nothing is sent to anyone and nothing is shown to the
firm beyond the one feed line the mark gives. A refusal is an answer, never an error: the workspace
records it and the delivery it follows is unchanged.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path
from typing import Any

# The kinds the root's store holds (the one list, shared.wording_rules_store.KINDS): the seat image copies that one
# stdlib file into the broker beside the roster's reader, under the overlay's own import name. A process with no
# overlay (the jobs runner's wire census) reads the runner's copy, byte for byte the same file
# (tests/test_wording_rules_store_parity.py).
try:
    from shared import wording_rules_store
except ImportError:  # pragma: no cover - the jobs runner's venv
    from tasks import wording_rules_store  # pyright: ignore[reportMissingImports]

from . import (
    handover_mail,
    handover_return,
    preference_marker,
    rule_record_verbs,
    rule_record_words,
    rule_said,
    rule_store_read,
)
from .broker_context import BrokerContext
from .establishment_validation import EstablishmentValidationError
from .rule_reach import canon_subject
from .rule_record_words import NotTheirRule, RecordRefused

logger = logging.getLogger(__name__)

VERB = "preference_record"
#: Who committed it, as every recorder's commit needs an address; the rule's own mark is ``APPLIED_AS``.
RECORDED_BY = "team@smd.services"
REASON = "Stated by the signing attorney in their own revision request as how every document of the kind is written."
MAX_CHARS = 300
PER_ATTORNEY_KIND = 5
#: Rules recorded this way stop when the property holds this many (the applier refuses past 50).
PROPERTY_CAP = 30
OUTPUT_CLASS, PROPERTY = "work_product", "voice"
#: What the lead says a sentence is about -> the store's property for it (shared.wording_rules ``PROPERTIES``,
#: voice and format; a test pins them). The lead names it; code never classifies a sentence.
ABOUT = {"wording": PROPERTY, "layout": "format"}
_ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_KIND = re.compile(r"^[a-z0-9_]{1,40}$")


def fold(name: Any) -> str:
    """A name as the roster finds it: spacing run together, case folded."""
    return re.sub(r"\s+", " ", str(name or "")).strip().casefold()


def attorney_by_email(email: str, seat: str | Path | None = None) -> str | None:
    """The roster attorney whose emails include ``email``, by name, read by the roster's one reader (ADR 0094
    amendment 2026-11-07); None when nobody has it, or when no roster is installed or it cannot be read.
    Staff signers carry no email, so they are never found."""
    # The roster's one reader (ADR 0094): the SDK's own module; the seat image copies that one file into the broker
    # (operator/templates/Dockerfile, whose build imports it), since the broker's venv has none of the SDK's other
    # packages. Imported here, not at the top: a process that loads the broker's verbs without the SDK on its
    # path (the overlay's own tests) never asks who an email belongs to. One with no reader fails loudly here.
    from operator_connector_sdk.library import roster

    found = roster.load(seat)
    who = found.by_email(email) if found.status == roster.OK else None
    return who.name if who is not None else None


def attorney_by_name(name: str) -> str | None:
    """The roster's own name for the attorney called ``name``; None for a staff signer, nobody, or no roster."""
    from operator_connector_sdk.library import roster

    found = roster.load(None)
    who = found.by_name(name) if found.status == roster.OK else None
    return who.name if who is not None and who.attorney else None


def _refused(reason: str, technical: bool = False) -> dict[str, Any]:
    return {**rule_record_verbs._refusal(reason), "technical": technical}


def _row(db_path: str, owed_id: str) -> dict[str, Any]:
    """The hand-over row's request email and thread, open or delivered. ``request_ref`` is the id the row's reply
    finds its sentences by (``rule_said._refs``)."""
    conn = handover_return._connect(db_path)
    try:
        row = conn.execute(
            "SELECT request_graph_id, conversation_id, claimed_at, request_ref FROM smd_owed WHERE id = ? AND reason != ''",
            (owed_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None or not row[0] or not row[1]:
        raise RecordRefused("the hand-over row names no request email in this mailbox")
    keys = ("request_graph_id", "conversation_id", "claimed_at", "request_ref")
    return {k: str(v or "") for k, v in zip(keys, row, strict=True)}


def _theirs(broker: BrokerContext, row: dict[str, Any]) -> tuple[str, list[str]]:
    """(the requester, the Graph ids of their messages in the thread up to the claim, the request first)."""
    if broker.msgraph is None:
        raise RecordRefused("this seat has no Graph mailbox to read the request from")
    until = handover_mail._iso(row["claimed_at"])
    thread = handover_mail.thread(broker.msgraph, row["conversation_id"], until)
    request = next((m for m in thread if m["graph_message_id"] == row["request_graph_id"]), None)
    if request is None or request["ours"]:
        raise RecordRefused("the request email is not in its thread")
    who = request["sender"]
    later = [m["graph_message_id"] for m in thread if m is not request and not m["ours"] and m["sender"] == who]
    return who, [request["graph_message_id"], *later]


def _matches(rule: dict[str, Any], attorney: str, kind: str, scope: str | None = None) -> bool:
    """``scope`` None: whatever documents a rule kept as said is for."""
    if fold(rule.get("attorney")) != fold(attorney) or kind not in (rule.get("doc_kinds") or []):
        return False
    return scope is None or fold(rule.get("scope")) == fold(scope)


def held(broker: BrokerContext, attorney: str, kind: str, scope: str | None = None) -> set[str]:
    """The ids of the rules recorded this way for ``attorney`` and ``kind`` (and ``scope``) that count toward the cap:
    installed, and committed and on their way (never one whose install failed, :func:`failed`). Raises
    when the installed store or the audit log cannot be read."""
    rules, why = rule_store_read.wording_rules(rule_store_read.spec_dir())
    if rules is None:
        raise RecordRefused(f"the installed rules cannot be read now ({why})")
    ids = {
        str(r.get("rule_id"))
        for r in rules
        if isinstance(r, dict)
        and r.get("applied_by") == preference_marker.APPLIED_AS
        and _matches(r, attorney, kind, scope)
    }
    return ids | {i for i, state in waiting(broker, attorney, kind, scope).items() if state != "failed"}


def failed(broker: BrokerContext, attorney: str, kind: str) -> set[str]:
    """The rules recorded this way whose install failed: in no store but the broker's own rows, which hold the
    sentence until the purge deletes them."""
    return {i for i, state in waiting(broker, attorney, kind).items() if state == "failed"}


def waiting(broker: BrokerContext, attorney: str, kind: str, scope: str | None = None) -> dict[str, str]:
    """Each rule recorded this way, committed and not installed, and whether it is ``pending`` or ``failed``."""
    pending = rule_record_verbs._store(broker).pending
    conn = pending._connect()
    try:
        waiting = conn.execute(
            "SELECT proposal_id FROM pending_rules WHERE scope=? AND consumed_at IS NOT NULL AND installed_at IS NULL "
            "AND declined_at IS NULL AND replaced_by IS NULL",
            (rule_record_verbs.SCOPE,),
        ).fetchall()
    finally:
        conn.close()
    out: dict[str, str] = {}
    for (proposal_id,) in waiting:
        row = pending.get(str(proposal_id)) or {}
        if not _matches(row.get("subject") or {}, attorney, kind, scope):
            continue
        mark = preference_marker.mark_of(broker.audit_db_path, proposal_id=proposal_id)
        if mark is None:
            raise RecordRefused("the audit log cannot be read now")
        if mark:
            out[str(proposal_id)] = rule_record_verbs._install_state(broker, row, settle=False)
    return out


def _already(broker: BrokerContext, sender: str, text: str, subject: dict[str, Any]) -> dict[str, Any] | None:
    """The same sentence already committed for this attorney and kind, installed or on its way; None if not."""
    pending = rule_record_verbs._store(broker).pending
    done = pending.find_committed_duplicate(instructed_by=sender, scope=rule_record_verbs.SCOPE, text=text)
    if done is None or canon_subject(done["subject"]) != canon_subject(subject):
        return None
    if rule_record_verbs._install_state(broker, done, settle=False) == "failed":
        raise RecordRefused(f"rule {done['proposal_id']} with these words failed to install; owed to SMD")
    return {"ok": True, "accepted": True, "already_recorded": True, "proposal_id": done["proposal_id"]}


def _the_seats(broker: BrokerContext, sender: str, ids: list[str], text: str) -> dict[str, Any] | None:
    """The rule already recorded from the same sentence of one of these emails (``ids``), by the Operator's own turn on
    the email (``rule_record_stated``) or here, whoever's and whichever documents it covers: one sentence is one rule.
    Raises ``NotTheirRule`` when they have since taken it back. None when nothing was recorded from it."""
    store, gone = rule_store_read.read_store(), False
    pending = rule_record_verbs._store(broker).pending
    for r in rule_said.stated_in(str(broker.audit_db_path or ""), sender, ids):
        _email, own = rule_record_verbs._evidence(broker, sender, r["graph_id"])
        if not rule_record_words.same_rule(own, text, r["words"]):
            continue
        row = None if r["gone"] else pending.get(r["rule_id"])
        on_its_way = row is not None and rule_record_verbs._install_state(broker, row, settle=False) == "pending"
        if on_its_way or store.presence(r["rule_id"]) == rule_store_read.PRESENT:
            return {"ok": True, "accepted": True, "already_recorded": True, "proposal_id": r["rule_id"]}
        gone = gone or bool(r["gone"])
    if gone:
        raise NotTheirRule("the sender took these words back")
    return None


def _checked(request: dict[str, Any]) -> tuple[str, dict[str, Any], str, str]:
    """(owed id, which documents, the signer, the property). Raises ``NotTheirRule``: no words for which documents,
    more than a rule holds, or an ``about`` that is neither wording nor layout, before anything is read or written."""
    owed, kind, signer = (str(request.get(k) or "").strip() for k in ("owed_id", "kind", "signer"))
    scope = "" if kind in wording_rules_store.KINDS else wording_rules_store.scope_words(kind)
    which = {"doc_kinds": [wording_rules_store.AS_SAID], "scope": scope} if scope else {"doc_kinds": [kind]}
    if not _ULID.match(owed) or not signer or not (scope or kind in wording_rules_store.KINDS):
        most = wording_rules_store.SCOPE_MAX
        raise NotTheirRule(f"owed_id, kind (which documents, in at most {most} characters) and signer must be given")
    about = request.get("about") or "wording"
    if about not in ABOUT:
        raise NotTheirRule(f"about must be one of {sorted(ABOUT)}")
    return owed, which, signer, ABOUT[str(about)]


def _preview(broker: BrokerContext, sender: str, ids: list[str], quote: Any, subject: dict[str, Any]) -> dict[str, Any]:
    """The recorder's checks on the first of the requester's messages whose own words carry the sentence."""
    why = "the sentence is in no message the requester sent in this thread"
    for gid in ids:
        ask = {"sender": sender, "recorded_by": RECORDED_BY, "reason": REASON, "subject": subject}
        try:
            return rule_record_verbs.preview(broker, {**ask, "text": quote, "message_id": gid})
        except NotTheirRule as exc:
            why = str(exc)
    raise NotTheirRule(why)


def _told(
    broker: BrokerContext, row: dict[str, Any], sender: str, ids: list[str], p: dict[str, Any], rule_id: str
) -> None:
    """Note the rule's sentence for the request's one reply, unless a sentence about it is already kept from these
    emails. Never raises: the rule is kept, and a reply that does not say so says nothing untrue."""
    db, subject = str(broker.audit_db_path or ""), p["subject"]
    try:
        if any(r["rule_id"] == rule_id for r in rule_said.stated_in(db, sender, ids)):
            return
        email = {"internet_message_id": row["request_ref"], "graph_message_id": p["email"]["graph_message_id"]}
        say = rule_said.set_sentence(p["text"], subject, subject["attorney"])
        rule_said.note(db, email, sender, {"id": rule_id, "text": p["text"], **subject}, rule_said.SET, say)
    except sqlite3.Error:
        logger.warning("preference_record: a kept rule's sentence was not noted", exc_info=True)


def record(broker: BrokerContext, request: dict[str, Any]) -> dict[str, Any]:
    """Keep the sentence, or say why not. Raises ``RecordRefused`` (``NotTheirRule``: not theirs to keep)."""
    owed, which, signer, prop = _checked(request)
    row = _row(str(broker.audit_db_path or ""), owed)
    sender, ids = _theirs(broker, row)
    attorney = attorney_by_email(sender)
    if attorney is None:
        raise NotTheirRule("the requester is not an attorney on the firm's roster")
    if fold(attorney) != fold(signer):
        raise NotTheirRule("the requester is not the attorney who signs this document")
    subject = {"output_class": OUTPUT_CLASS, "property": prop, **which, "attorney": attorney}
    p = _preview(broker, sender, ids, request.get("quote"), subject)
    if len(p["text"]) > MAX_CHARS:
        raise NotTheirRule(f"the rule is longer than {MAX_CHARS} characters")
    again = _already(broker, sender, p["text"], subject)
    if again is not None:
        _told(broker, row, sender, ids, p, str(again["proposal_id"]))
        return again
    again = _the_seats(broker, sender, ids, p["text"])
    if again is not None:
        return again
    if len(held(broker, attorney, which["doc_kinds"][0], which.get("scope"))) >= PER_ATTORNEY_KIND:
        raise NotTheirRule(f"{PER_ATTORNEY_KIND} rules are already kept this way for this attorney and these documents")
    if p["replacing"]:
        raise NotTheirRule("the sentence would replace a rule")
    if rule_record_verbs._ceiling(broker, p, folds=False)["after"] > PROPERTY_CAP:
        raise NotTheirRule(f"the firm's rules for this property are at {PROPERTY_CAP}; none are added this way")
    out = rule_record_verbs._record(broker, p, stated_in_revision=True)
    _told(broker, row, sender, ids, p, str(out["proposal_id"]))
    return {k: out.get(k) for k in ("ok", "accepted", "already_recorded", "proposal_id", "run_id")}


def record_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``accepted`` says whether it was kept; a refusal's ``technical`` says whether the write failed."""
    if broker.ledger is None or broker.establishment is None:
        raise ValueError("preference_record needs the audit ledger and the establishment spool")
    try:
        return record(broker, request)
    except NotTheirRule as exc:
        return _refused(str(exc))
    except (RecordRefused, EstablishmentValidationError) as exc:
        return _refused(str(exc), technical=True)
    except (OSError, ValueError) as exc:  # the mailbox or a store could not be read: nothing was decided
        return _refused(f"could not be checked now ({type(exc).__name__})", technical=True)


__all__ = [
    "ABOUT",
    "MAX_CHARS",
    "PER_ATTORNEY_KIND",
    "PROPERTY_CAP",
    "VERB",
    "attorney_by_email",
    "attorney_by_name",
    "failed",
    "held",
    "record_verb",
    "waiting",
]
