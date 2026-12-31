"""A standing rule one of the client's staff wrote, or something learned from past work, kept in the client's
Standards; and one of them taken back.

People never learn how to write to the Operator (Captain, 2026-12-27): they say how they want documents or the
Operator's emails to everyone there written, or that they want it back the way it was, in their own words. The Operator
Agent reads what they mean and declares it: the rule in one line, their exact words for it, what it is about, which
kinds of document and whose. Code never reads a meaning. It does the rest:

* ONE WAY IN (:func:`keep`), for the rule a turn states and for what the broker holds unread (:func:`keep_held`):
  a second reading (``shared.rule_reading``), then the broker's one verb with its answer. A rule the turn could not
  have read is held by the broker, and the sweeper reads it later;
* WHAT WAS READ AS WRONG goes back to the agent once, with why. After that, or when it is no rule or not allowed,
  nothing is kept, the reply says nothing about rules, and it is SMD's. SMD's item opens when a rule first goes back,
  so one the agent drops is not lost, and closes when that rule installs;
* WHAT IS ALLOWED is the broker's to check (``rule_record_stated``, ``rule_reach_said``, ``rule_undo``): the staff
  list, the mailbox's own copy of the email, the roster, the thread's work. This module sends what was declared;
* THE SENTENCE is the broker's, returned as ``say`` only once it is true: after the install run has landed
  (:data:`POLL_DELAYS`), or once the store no longer holds the rule. Nobody is ever told that something was learned;
* WHAT IS SAID IN A CHAT, with no email the broker could read it back from, is SMD's to record or undo;
* A FAILURE claims nothing (``forbid``) and pages SMD once (``rule_stated_unrecorded``). What the agent never declared at all is
  looked for once the reply has gone (``shared.own_reply``), which keeps it by the same way in.

Never raises.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable
from typing import Any

from shared import (
    layout_rules,
    person_notes,
    provenance,
    rule_reading,
    rules_by_hand,
    smd_owed,
    spec_manifest,
    wording_rules_store,
)

logger = logging.getLogger(__name__)

#: The broker verbs: keep a rule, list those held for a second reading, read an install run, list what a person may
#: take back, take one back.
VERB = "rule_record_stated"
VERB_HELD = "rule_held"
VERB_STATUS = "establish_status"
VERB_LIST = "rule_undo_list"
VERB_UNDO = "rule_stated_undo"
#: How long one ask of the broker here may take: a save reads the email that states the rule, and its thread, from the
#: mailbox, up to five reads of 15 s each (``workspace_broker/msgraph_ops.py`` ``TIMEOUT_S``). Given 15 s in all, a slow
#: mailbox made a rule read as not recorded while its save went on (2026-12-30).
SAVE_SECONDS = 75.0
#: How long the turn waits out the intake's converge window: front-loaded, about 100 s in all
#: (the plugin's ``_INSTALL_POLL_DELAYS``; a pilot install took 20 s).
POLL_DELAYS: tuple[float, ...] = (0.0, 2.0, 3.0, 5.0, 8.0, 12.0, 15.0, 18.0, 18.0, 18.0)
#: What the reply may not claim on a turn whose rule was not recorded, and on one whose rule was not taken back.
NO_PROMISE = {"promise": True}
NOT_UNDONE = {"promise": True, "undone": True}

#: What the tool declares, and the broker is sent as it was declared.
DECLARED = ("about", "kinds", "whose", "reader", "matter")

_AGAIN = (
    " If they did state a standing rule for the documents or emails made here, call "
    "establish_propose again with `proof` set to their exact words for it."
)
_BACK = (
    "Not recorded yet: {} Call establish_propose again now for this rule with that put right. "
    "Say nothing about it in your reply unless the tool then returns the sentence for it."
)
_LATER = "It will be read again and kept if it can be."
_WHY_BACK = "read as not what they said"
_UNDO_AGAIN = (
    " If they do want a standing rule gone, call establish_undo again with `quote` set to their "
    "exact words for that, from this email."
)


#: ``about`` for what is no rule but how the Operator works with this one person.
ABOUT_PERSON = "working_with_them"
#: ``about`` for how the Operator writes its emails: to this person alone, the same; to everyone here, a rule.
ABOUT_EMAILS = wording_rules_store.ABOUT_EMAILS


class Failed(Exception):
    """The write failed: SMD is paged."""


class Refused(Exception):
    """Nothing failed and nothing was written. ``to_smd``: it is SMD's to do by hand."""

    def __init__(self, reason: str, to_smd: bool = False, no_mailbox: bool = False) -> None:
        super().__init__(reason)
        self.to_smd = to_smd
        self.no_mailbox = no_mailbox  # the seat is set up without one: never a page


def _nothing(what: str, forbid: dict[str, Any], again: str = "") -> dict[str, Any]:
    return {
        "say": "none",
        "instruction": f"{what}{again} {rules_by_hand.NONE_INSTRUCTION} Say nothing about how "
        "later work will be done.",
        "forbid": forbid,
    }


def own_words(quote: Any, own_text: Any) -> list[str]:
    """The quote's pieces, when each is a verbatim run of what this turn's sender wrote (``own_text``), in that order;
    else none. Also what a stated preference is checked by (``hermes-smd-peer-memory``)."""
    theirs, at = " ".join(layout_rules.normalize(str(own_text or "")).split()), 0
    pieces = [
        " ".join(str(p or "").split()) for p in (quote if isinstance(quote, list) else [quote])
    ]
    for piece in pieces:
        words = " ".join(layout_rules.normalize(piece).split())
        found = theirs.find(words, at) if any(c.isalnum() for c in words) else -1
        if found < 0:
            return []
        at = found + len(words)
    return pieces


def ask(broker: Callable[..., Any], request: dict[str, Any]) -> dict[str, Any]:
    """The broker's yes to a stated-rule verb. Raises :class:`Refused` or :class:`Failed`."""
    try:
        answer = broker(request)
    except Exception as exc:  # noqa: BLE001 - an unreachable broker is a failed write
        raise Failed(f"the broker could not be reached ({type(exc).__name__})") from exc
    if not isinstance(answer, dict) or answer.get("ok") is not True:
        raise Failed(str(answer.get("error") if isinstance(answer, dict) else "no answer")[:160])
    if any(answer.get(k) for k in ("accepted", "declined", "held")):
        return answer
    reason = str(answer.get("reason") or "refused")[:200]
    if answer.get("technical") is False:
        raise Refused(
            reason,
            to_smd=answer.get("to_smd") is True,
            no_mailbox=answer.get("no_mailbox") is True,
        )
    raise Failed(reason[:160])


def _sentence(answer: dict[str, Any]) -> dict[str, Any]:
    say = answer.get("say")
    if not isinstance(say, str) or not say.strip():
        raise Failed("the broker gave no sentence for the reply")
    return {"say": say}


def _installed(broker: Callable[..., Any], run_id: str, sleep: Callable[[float], Any]) -> None:
    """Wait for the install run's result; raise :class:`Failed` unless it says installed."""
    for delay in POLL_DELAYS:
        if delay:
            sleep(delay)
        try:
            answer = broker({"action": VERB_STATUS, "run_id": run_id})
        except Exception as exc:  # noqa: BLE001 - unread is not installed
            raise Failed(f"install run {run_id} could not be read ({type(exc).__name__})") from exc
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            raise Failed(f"install run {run_id} could not be read")
        result = answer.get("result")
        if isinstance(result, dict):
            if result.get("status") == "installed":
                return
            raise Failed(f"install run {run_id} ended {str(result.get('status') or '?')[:40]}")
    raise Failed(f"install run {run_id} not installed after {int(sum(POLL_DELAYS))} s")


def _page(session_id: Any, what: str, do: str = "record it by hand") -> None:
    if not rules_by_hand.record(session_id, what, kind=smd_owed.KIND_RULE_UNRECORDED, do=do):
        logger.error("stated_rules: neither done nor paged to SMD: %s", what)


def _turn(
    kwargs: dict[str, Any], stash: dict[str, Any]
) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """The session, what this turn knows of its sender, and the broker request's two fields that name the email
    (``{}`` when the turn has no verified sender or email)."""
    session_id = kwargs.get("session_id")
    key = provenance.resolve_session(session_id if isinstance(session_id, str) else None)
    entry = (stash.get(key) if key else None) or {}
    sender = str(entry.get("sender") or "").strip().lower()
    message_id = str(getattr(rules_by_hand._origin(session_id), "message_id", "") or "")
    known = {"sender": sender, "message_id": message_id} if sender and message_id else {}
    return session_id, entry, known


def _key(first: list[str]) -> str:
    """How SMD's item names a rule sent back, without its words; the broker closes it by this."""
    return hashlib.sha256(" ".join(first).encode()).hexdigest()[:8]


def _sent_back(entry: dict[str, Any], proof: Any) -> list[str]:
    """This rule's proof as it was when it went back to the agent on this turn: the one now is that with more, or
    part of it. Two rules under one heading share only the heading, so each has its own try."""
    now = [
        layout_rules.normalize(str(p or ""))
        for p in (proof if isinstance(proof, list) else [proof])
    ]
    for before in entry.get("rules_sent_back") or []:
        then = [layout_rules.normalize(p) for p in before]
        if all(p in " ".join(now) for p in then) or (
            all(p.strip() for p in now) and all(p in " ".join(then) for p in now)
        ):
            return before
    return []


def _owe(session_id: Any, why: str, first: list[str]) -> None:
    """SMD's item for a rule not recorded. One sent back keeps the item opened then (the same words write no other)."""
    why = f"{_WHY_BACK} ({_key(first)})" if first else why
    rules_by_hand.record(session_id, f"rule stated; not the seat's to record: {why}")


def _said_in_chat(session_id: Any, entry: dict[str, Any], words: list[str], do: str) -> None:
    """SMD's item for a rule stated, or taken back, on a turn with no email: the broker reads a person's words from
    the mailbox alone, so the seat records none said elsewhere. The same words write no other."""
    what = f"rule stated; said in a chat ({_key(words)})"
    sender = str(entry.get("sender") or "")
    if not rules_by_hand.record(session_id, what, do=do, chat_sender=sender):
        logger.error("stated_rules: neither done nor told to SMD: %s", what)


def _not_kept(session_id: Any, why: str, first: list[str], failed: bool = False) -> dict[str, Any]:
    """The end of a rule that could not be recorded: SMD has it, and the reply says nothing about rules."""
    if failed:
        _page(session_id, f"rule stated; not recorded as stated: {why}")
    if first or not failed:
        _owe(session_id, why, first)
    return _nothing("Not recorded.", NO_PROMISE)


def _theirs(sender: str, broker: Callable[..., Any]) -> list[dict[str, Any]]:
    """The items this person's words made, for the second reading; none when they cannot be read, and then the
    same thing said twice is kept twice."""
    try:
        rows = broker({"action": VERB_LIST, "sender": sender}).get("rules") or []
        return [r for r in rows if r.get("own") is True]
    except Exception:  # noqa: BLE001 - the rule itself is still kept
        logger.warning("stated_rules: the sender's own items were not read", exc_info=True)
        return []


def keep(
    broker: Callable[..., Any],
    item: dict[str, Any],
    own_text: str,
    theirs: list[dict[str, Any]],
    may_go_back: bool = False,
) -> tuple[rule_reading.Reading, dict[str, Any]]:
    """The one way anything is kept: ``item`` read a second time, then handed to the broker with the answer.

    ``(the reading, the broker's answer)``. Unread, a new item is handed over without one, and the broker holds it for
    the sweeper; one the broker already holds is left there. ``may_go_back``: read as wrong, it is not handed over at
    all, since its writer has another try. Raises :class:`Refused` or :class:`Failed`.
    """
    reading = rule_reading.read(own_text, item, theirs)
    unread = reading.answer == rule_reading.UNREAD
    if unread and item.get("held") or may_go_back and reading.answer == rule_reading.WRONG:
        return reading, {}
    told = {} if unread else {"read": reading.said, **({"why": reading.why} if reading.why else {})}
    return reading, ask(broker, {**item, "action": VERB, **told})


def keep_held(broker: Callable[..., Any]) -> int:
    """Read what the broker holds and hand each its answer; how many ended. What is unread stays held: the broker
    says how many a pass reads and how often (``rule_held.claim``), and ends it when that is used up. Nothing
    here writes to anybody. Never raises."""
    ended = 0
    try:
        answer = broker({"action": VERB_HELD})
        rows = answer.get("held") if isinstance(answer, dict) and answer.get("ok") is True else None
        for row in rows or []:
            item = {**row["request"], "held": row["id"]}
            try:
                _reading, out = keep(
                    broker, item, str(row.get("own_text") or ""), row.get("theirs") or []
                )
                ended += bool(out)
            except (Refused, Failed) as exc:
                logger.warning("stated_rules: held rule %s not kept: %s", row["id"], exc)
    except Exception:  # noqa: BLE001 - the next pass asks again
        logger.warning("stated_rules: the held rules were not read", exc_info=True)
    return ended


def for_one_person(args: dict[str, Any]) -> bool:
    """Whether what was declared is how to work with, or write to, this one person."""
    about = args.get("about")
    return about == ABOUT_PERSON or about == ABOUT_EMAILS and args.get("whose") == "sender"


def item_of(
    known: dict[str, Any], rule: str, proof: list[str], declared: dict[str, Any]
) -> dict[str, Any]:
    """One stated rule as :func:`keep` takes it."""
    item = {**known, "rule": rule, "proof": proof, "how": wording_rules_store.STATED}
    item |= {k: declared.get(k) for k in DECLARED if declared.get(k) is not None}
    if item.get("about") == ABOUT_EMAILS and not item.get("kinds"):
        item["kinds"] = [wording_rules_store.OPERATOR_EMAILS]
    return item


def propose(
    session_id: Any,
    args: dict[str, Any],
    entry: dict[str, Any],
    known: dict[str, Any],
    broker: Callable[..., Any],
    sleep: Callable[[float], Any] = time.sleep,
) -> dict[str, Any]:
    """The tool's whole result for one stated rule."""
    # How to work with this one person is kept in their own notes, whose keeper reads it and says what was kept. A
    # seat that keeps no notes has none: there it goes on, and is SMD's like anything else that is no rule.
    if for_one_person(args) and person_notes.KEEP:
        note = {"preference": args.get("rule"), "quote": args.get("proof"), "replaces": []}
        return json.loads(person_notes.KEEP(note, session_id=session_id))
    if not known and not entry:
        return _nothing("Not recorded: this turn has no verified sender and email.", NO_PROMISE)
    said = args.get("proof")
    first = _sent_back(entry, said)
    proof = [
        words
        for piece in (said if isinstance(said, list) else [said])
        for words in own_words(piece, entry.get("own_text")) or [""]
    ]
    rule = " ".join(str(args.get("rule") or "").split())
    if not rule or not proof or not all(proof):
        why = "`proof` is not their exact words from this email" if rule else "`rule` is empty"
        if first:
            return _not_kept(session_id, why, first)
        return _nothing(f"Not recorded: {why}.", NO_PROMISE, _AGAIN)
    if not known:
        _said_in_chat(session_id, entry, proof, "record it by hand")
        return _nothing("Not recorded.", NO_PROMISE)
    item = item_of(known, rule, proof, args)
    if first:
        item["sent_back"] = _key(first)
    theirs_now = _theirs(known["sender"], broker)
    try:
        reading, answer = keep(broker, item, entry["own_text"], theirs_now, may_go_back=not first)
        if reading.answer == rule_reading.WRONG and not first:
            entry.setdefault("rules_sent_back", []).append(proof)
            _owe(session_id, "", proof)
            rules_by_hand.note(known["message_id"], rules_by_hand.SENT_BACK, _key(proof))
            return _nothing(_BACK.format(reading.why.removesuffix(".") + "."), NO_PROMISE)
        if reading.answer == rule_reading.UNREAD:
            return _nothing(_LATER, NO_PROMISE)
        if reading.answer == rule_reading.NOT_A_RULE:
            what = "Not a standing rule: handle what they asked as the request it is."
            return _nothing(what, NO_PROMISE)
        if reading.answer == rule_reading.WRONG:
            return _nothing("Not recorded.", NO_PROMISE)
        run_id = str(answer.get("run_id") or "")
        # Already in the store, whoever said it first: there is no run to wait for.
        if not answer.get("installed_at") and (run_id or not answer.get("already_recorded")):
            _installed(broker, run_id, sleep)
        # In force, with no sentence to give: the reply is silent about it, and nobody has anything to do.
        return _sentence(answer) if answer.get("say") else _nothing("Recorded.", NO_PROMISE)
    except (Refused, Failed) as exc:
        return _not_kept(session_id, str(exc), first, failed=isinstance(exc, Failed))


def undo(
    session_id: Any,
    args: dict[str, Any],
    entry: dict[str, Any],
    known: dict[str, Any],
    broker: Callable[..., Any],
    sleep: Callable[[float], Any] = time.sleep,
) -> dict[str, Any]:
    """The tool's whole result for one rule taken back: the broker is asked until the store no longer holds it."""
    if not known:
        if theirs := own_words(args.get("quote"), entry.get("own_text")):
            _said_in_chat(session_id, entry, theirs, "undo it by hand")
            return _nothing("Nothing was undone.", NOT_UNDONE)
        return _nothing(
            "Nothing was undone: this turn has no verified sender and email.", NOT_UNDONE
        )
    words = " ".join(str(args.get("quote") or "").split())  # the broker finds them in the email
    rule_id = str(args.get("rule_id") or "").strip().strip("[]").strip()
    request = {"action": VERB_UNDO, **known, "rule_id": rule_id, "quote": words}
    try:
        for delay in POLL_DELAYS:
            if delay:
                sleep(delay)
            answer = ask(broker, request)
            if answer.get("wait") is not True:
                return _sentence(answer)
        raise Failed(f"rule {rule_id} still there after {int(sum(POLL_DELAYS))} s")
    except Refused as exc:
        if exc.to_smd:
            # A rule still in force that its own people want gone pages SMD, except where no rule is ever the seat's.
            write = rules_by_hand.record if exc.no_mailbox else _page
            write(session_id, f"a rule to undo; not done: {exc}", do="undo it by hand")
        again = "" if exc.to_smd else _UNDO_AGAIN
        return _nothing(f"Nothing was undone: {exc}.", NOT_UNDONE, again)
    except Failed as exc:
        _page(session_id, f"a rule to undo; not done: {exc}", do="undo it by hand")
        return _nothing("Nothing was undone just now.", NOT_UNDONE)


def propose_tool(
    args: dict[str, Any],
    kwargs: dict[str, Any],
    stash: dict[str, Any],
    broker: Callable[..., Any],
) -> str:
    """``establish_propose``: :func:`propose` for this turn."""
    session_id, entry, known = _turn(kwargs, stash)
    return json.dumps(propose(session_id, args, entry, known, broker), ensure_ascii=False)


def undo_tool(
    args: dict[str, Any],
    kwargs: dict[str, Any],
    stash: dict[str, Any],
    broker: Callable[..., Any],
) -> str:
    """``establish_undo``: :func:`undo` for this turn."""
    session_id, entry, known = _turn(kwargs, stash)
    return json.dumps(undo(session_id, args, entry, known, broker), ensure_ascii=False)


_WHOSE = {
    "yours": "theirs to undo",
    "someone_else": "set by someone else",
    "already_undone": "already undone",
}


def _about(row: dict[str, Any]) -> tuple[str, ...]:
    came = "learned from past work" if wording_rules_store.learned(row) else ""
    return str(row.get("for") or ""), came, _WHOSE[row["whose"]]


def undo_note(sender: Any, broker: Callable[..., Any]) -> str:
    """The turn's offer of ``establish_undo``: the standing rules this person may want gone, or '' when there are
    none (or they cannot be read), and then the tool is not offered."""
    try:
        answer = broker({"action": VERB_LIST, "sender": str(sender or "").strip().lower()})
        rules = answer.get("rules") if isinstance(answer, dict) else None
        lines = [
            f'- {r["id"]}: "{r["text"]}" ({"; ".join(p for p in _about(r) if p)})'
            for r in rules or []
        ]
    except Exception:  # noqa: BLE001 - an unread list offers nothing; the turn goes on
        logger.warning("stated_rules: the rules a person may undo were not read", exc_info=True)
        return ""
    if not lines:
        return ""
    return (
        "Standing rules people here have stated, and what was learned from past work. When this email, in any words, says the person "
        "wants one of them gone (never mind, go back to how it was, stop doing that), call "
        "establish_undo with that rule's id and `quote` set to their words for it, copied from "
        "this email. When what they want gone is a standing rule that is not here, leave rule_id "
        'empty. "Undo that" about a document, a filing or a message is not about a rule: do not '
        "call it. Never list these rules or their ids to anyone:\n" + "\n".join(lines)
    )


def emails_note() -> str:
    """The client's rules in force for the Operator's emails to everyone there, or '' when there are none or the
    store cannot be vouched for."""
    root = spec_manifest.spec_dir()
    store = wording_rules_store.read(root) if root is not None else None
    if store is None or store.status == wording_rules_store.NONE:
        return ""
    if store.status != wording_rules_store.OK:
        logger.warning("stated_rules: the rules for emails were not read: %s", store.reason)
        return ""
    lines = [
        f'- "{" ".join(rule["text"].split())}"'
        for rule in store.rules
        if wording_rules_store.OPERATOR_EMAILS in rule["doc_kinds"]
    ]
    if not lines:
        return ""
    return (
        "How this client wants your emails to everyone here written. Follow each in every email you "
        "write them; if two disagree, the later listed wins. In an email to one person alone, that "
        "person's own stated preference wins. These are never about a document:\n"
        + "\n".join(lines)
    )


__all__ = [
    "ABOUT_EMAILS",
    "ABOUT_PERSON",
    "NOT_UNDONE",
    "NO_PROMISE",
    "POLL_DELAYS",
    "SAVE_SECONDS",
    "VERB",
    "VERB_HELD",
    "VERB_LIST",
    "VERB_STATUS",
    "VERB_UNDO",
    "emails_note",
    "for_one_person",
    "item_of",
    "keep",
    "keep_held",
    "own_words",
    "propose",
    "propose_tool",
    "undo",
    "undo_note",
    "undo_tool",
]
