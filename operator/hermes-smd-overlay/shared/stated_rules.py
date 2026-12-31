"""A standing rule one of the client's staff wrote, recorded and in the wording store in the same turn, and one of
them taken back.

People never learn how to write to the Operator (Captain, 2026-12-27): they say how they want documents or the
Operator's emails to everyone there written, or that they want it back the way it was, in their own words. The Operator
Agent reads what they mean and declares it: their exact words, what it is about, which kinds of document and whose.
Code never reads a meaning. It does the rest:

* THE WORDS ARE READ ALONE before they are recorded (``shared.rule_reading``): only when they say what the person asked
  by themselves are they sent. Words left out go back to the agent once, with the lines to add. After that,
  or when the read fails, or the rule is not allowed, or its write fails, the rule goes to SMD and the reply says it
  was not set up. SMD's item opens when a rule first goes back, so one the agent drops is not lost, and closes when
  that rule installs. What is no rule goes to SMD too, and the reply says nothing about rules;
* WHAT IS ALLOWED is the broker's to check (``rule_record_stated``, ``rule_reach_said``, ``rule_undo``): the staff
  list, the mailbox's own copy of the email, the roster, the thread's work. This module sends what was declared;
* THE SENTENCE is the broker's, returned as ``say`` only once it is true: after the install run has landed
  (:data:`POLL_DELAYS`), or once the store no longer holds the rule;
* A FAILURE claims nothing (``forbid``) and pages SMD once (``rule_stated_unrecorded``).

Never raises.
"""

from __future__ import annotations

import hashlib
import json
import logging
import textwrap
import time
from collections.abc import Callable
from typing import Any

from shared import (
    layout_rules,
    provenance,
    rule_reading,
    rules_by_hand,
    smd_owed,
    spec_manifest,
    wording_rules_store,
)
from shared.customer_config import peer_memory_enabled

logger = logging.getLogger(__name__)

#: The broker verbs: record a stated rule, read an install run, list what a person may take back, take one back.
VERB = "rule_record_stated"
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

_AGAIN = (
    " If they did state a standing rule for the documents or emails made here, call "
    "establish_propose again with `quote` set to their exact words for it."
)
_REST = (
    "Not recorded yet: read alone, `quote` does not say what they asked, or doc_kinds, whose or reader "
    "do not match it. Call establish_propose again now: add to `quote` each of these lines it does not "
    "have, copied as it stands, in the order of the email, and set those fields to what they say:\n{}\n"
    "Say nothing about this rule in your reply unless you do not call again; the reply then carries "
    "exactly this about it: {}"
)
_WHY = {
    rule_reading.MISSING: "its words do not say it by themselves",
    rule_reading.NOT_A_RULE: "it does not read as a standing rule",
    rule_reading.UNREAD: "its words could not be read back",
}
#: What the person is told of a rule that was not recorded.
NOT_SET_UP = 'I haven\'t set this up as a standing rule: "{}".'
_QUOTED_MAX = 300
_UNDO_AGAIN = (
    " If they do want a standing rule gone, call establish_undo again with `quote` set to their "
    "exact words for that, from this email."
)


#: ``about`` for what is no rule but how the Operator works with this one person.
ABOUT_PERSON = "working_with_them"
#: ``about`` for how the Operator writes its emails: to this person alone, the same; to everyone here, a rule.
ABOUT_EMAILS = wording_rules_store.ABOUT_EMAILS
_TO_PREFERENCE = (
    "Not a standing rule for everyone: it is how this person wants you to work with them. Call "
    "record_peer_preference now, with `quote` set to the same words, and `replaces` when it changes or "
    "ends a preference listed for them. Say nothing about standing rules in your reply."
)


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
    if answer.get("accepted") is True:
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


def _sent_back(entry: dict[str, Any], quote: Any) -> list[str]:
    """This rule's pieces as they were when it went back to the agent on this turn: the quote still holds each."""
    pieces = quote if isinstance(quote, list) else [quote]
    text = layout_rules.normalize(" ".join(str(p or "") for p in pieces))
    before = entry.get("rules_sent_back") or []
    return next((b for b in before if all(layout_rules.normalize(p) in text for p in b)), [])


def _owe(session_id: Any, why: str, first: list[str]) -> None:
    """SMD's item for a rule not recorded. One sent back keeps the item opened then (the same words write no other)."""
    why = f"{_WHY[rule_reading.MISSING]} ({_key(first)})" if first else why
    rules_by_hand.record(session_id, f"rule stated; not the seat's to record: {why}")


def _not_set_up(
    session_id: Any, why: str, text: str, first: list[str], failed: bool = False
) -> dict[str, Any]:
    """The end of every rule that was read and not recorded: SMD has it, and the reply says it was not set up."""
    if failed:
        _page(session_id, f"rule stated; not recorded as stated: {why}")
    if first or not failed:
        _owe(session_id, why, first)
    return {"say": _said(text), "forbid": NO_PROMISE}


def _said(text: str) -> str:
    words = textwrap.shorten(text.replace('"', "'"), _QUOTED_MAX, placeholder=" ...")
    return NOT_SET_UP.format(words.removesuffix("."))


def propose(
    session_id: Any,
    args: dict[str, Any],
    entry: dict[str, Any],
    known: dict[str, Any],
    broker: Callable[..., Any],
    sleep: Callable[[float], Any] = time.sleep,
) -> dict[str, Any]:
    """The tool's whole result for one stated rule."""
    # Nothing was recorded, so nothing is said and SMD is owed nothing. A seat that keeps no preferences has no
    # such tool: there it goes on, and is SMD's like anything else that is no rule.
    about = args.get("about")
    theirs = about == ABOUT_PERSON or about == ABOUT_EMAILS and args.get("whose") == "sender"
    if theirs and peer_memory_enabled():
        return {"instruction": _TO_PREFERENCE}
    if not known:
        return _nothing("Not recorded: this turn has no verified sender and email.", NO_PROMISE)
    first = _sent_back(entry, args.get("quote"))
    pieces = own_words(args.get("quote"), entry.get("own_text"))
    if not pieces:
        why = "the quote is not their exact words from this email, in order"
        if first:
            return _not_set_up(session_id, why, " ".join(first), first)
        return _nothing(f"Not recorded: {why}.", NO_PROMISE, _AGAIN)
    text = " ".join(pieces)
    declared = {k: args.get(k) for k in ("about", "doc_kinds", "whose", "reader")}
    if about == ABOUT_EMAILS and not declared["doc_kinds"]:
        declared["doc_kinds"] = [wording_rules_store.OPERATOR_EMAILS]
    read, lines = rule_reading.read(entry["own_text"], text, declared)
    if read == rule_reading.MISSING and not first:
        entry.setdefault("rules_sent_back", []).append(pieces)
        _owe(session_id, "", pieces)
        rest = _REST.format("\n".join(lines), _said(text))
        return {"say": "none", "instruction": rest, "forbid": NO_PROMISE}
    if read == rule_reading.NOT_A_RULE:
        _owe(session_id, _WHY[read], first)
        why = "Not a standing rule: handle what they asked as the request it is."
        return _nothing(why, NO_PROMISE)
    if read != rule_reading.SAME:
        unread = read == rule_reading.UNREAD
        return _not_set_up(session_id, _WHY[read], text, first, failed=unread)
    request = {"action": VERB, **known, "text": pieces, **declared}
    if first:
        request["sent_back"] = _key(first)
    try:
        answer = ask(broker, request)
        run_id = str(answer.get("run_id") or "")
        # Already in the store, whoever said it first: there is no run to wait for.
        if not answer.get("installed_at") and (run_id or not answer.get("already_recorded")):
            _installed(broker, run_id, sleep)
        return _sentence(answer)
    except (Refused, Failed) as exc:
        return _not_set_up(session_id, str(exc), text, first, failed=isinstance(exc, Failed))


def undo(
    session_id: Any,
    args: dict[str, Any],
    known: dict[str, Any],
    broker: Callable[..., Any],
    sleep: Callable[[float], Any] = time.sleep,
) -> dict[str, Any]:
    """The tool's whole result for one rule taken back: the broker is asked until the store no longer holds it."""
    if not known:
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
    session_id, _entry, known = _turn(kwargs, stash)
    return json.dumps(undo(session_id, args, known, broker), ensure_ascii=False)


_WHOSE = {
    "yours": "theirs to undo",
    "someone_else": "set by someone else",
    "already_undone": "already undone",
}


def undo_note(sender: Any, broker: Callable[..., Any]) -> str:
    """The turn's offer of ``establish_undo``: the standing rules this person may want gone, or '' when there are
    none (or they cannot be read), and then the tool is not offered."""
    try:
        answer = broker({"action": VERB_LIST, "sender": str(sender or "").strip().lower()})
        rules = answer.get("rules") if isinstance(answer, dict) else None
        lines = [
            f'- {r["id"]}: "{r["text"]}" ({r["for"]}; {_WHOSE[r["whose"]]})'
            if r.get("for")
            else f'- {r["id"]}: "{r["text"]}" ({_WHOSE[r["whose"]]})'
            for r in rules or []
        ]
    except Exception:  # noqa: BLE001 - an unread list offers nothing; the turn goes on
        logger.warning("stated_rules: the rules a person may undo were not read", exc_info=True)
        return ""
    if not lines:
        return ""
    return (
        "Standing rules people here have stated. When this email, in any words, says the person "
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
    "VERB_LIST",
    "VERB_STATUS",
    "VERB_UNDO",
    "emails_note",
    "own_words",
    "propose",
    "propose_tool",
    "undo",
    "undo_note",
    "undo_tool",
]
