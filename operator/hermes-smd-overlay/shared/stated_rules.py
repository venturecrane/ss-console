"""A standing rule one of the client's staff wrote, recorded and in the wording store in the same turn, and one of
them taken back.

People never learn how to write to the Operator (Captain, 2026-12-27): they say how they want documents written, or
that they want it back the way it was, in their own words. The Operator Agent reads what they mean and declares it:
the exact sentence, what it is about, which kinds of document and whose. Code never reads a meaning. It does the rest:

* WHAT IS ALLOWED is the broker's to check (``rule_record_stated``, ``rule_reach_said``, ``rule_undo``): the staff
  list, the mailbox's own copy of the email, the roster, the thread's work. This module sends what was declared, with
  the kinds the email itself names beside it. A rule that is not about documents, or not allowed, goes to SMD
  (``rule_stated``) with nothing promised;
* THE SENTENCE is the broker's, returned as ``say`` only once it is true: after the install run has landed
  (:data:`POLL_DELAYS`), or once the store no longer holds the rule;
* A FAILURE claims nothing (``forbid``) and pages SMD once (``rule_stated_unrecorded``). The person is never told
  SMD will look at it.

Never raises.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Any

from shared import provenance, rule_confirm, rule_reach, rules_by_hand, smd_owed

logger = logging.getLogger(__name__)

#: The broker verbs: record a stated rule, read an install run, list what a person may take back, take one back.
VERB = "rule_record_stated"
VERB_STATUS = "establish_status"
VERB_LIST = "rule_undo_list"
VERB_UNDO = "rule_stated_undo"
#: The fewest characters a rule's quote may have: a rule, not a word of one. The words taking one back have no
#: minimum ("undo that"): the broker finds them in the email.
MIN_QUOTE = 12
#: How long the turn waits out the intake's converge window: front-loaded, about 100 s in all
#: (the plugin's ``_INSTALL_POLL_DELAYS``; a pilot install took 20 s).
POLL_DELAYS: tuple[float, ...] = (0.0, 2.0, 3.0, 5.0, 8.0, 12.0, 15.0, 18.0, 18.0, 18.0)
#: What the reply may not claim on a turn whose rule was not recorded, and on one whose rule was not taken back.
NO_PROMISE = {"promise": True}
NOT_UNDONE = {"promise": True, "undone": True}

_AGAIN = (
    " If they did state a standing rule for the documents made here, call establish_propose again "
    "with `quote` set to their exact words for it."
)
_UNDO_AGAIN = (
    " If they do want a standing rule gone, call establish_undo again with `quote` set to their "
    "exact words for that, from this email."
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


def _own_words(quote: Any, entry: dict[str, Any]) -> str:
    """The quote, when it is a verbatim run of what this turn's sender wrote; else ''."""
    own = entry.get("own_text")
    if not isinstance(quote, str) or not isinstance(own, str) or len(quote.strip()) < MIN_QUOTE:
        return ""
    return " ".join(quote.split()) if rule_confirm.quote_is_in(quote, own) else ""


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


def propose(
    session_id: Any,
    args: dict[str, Any],
    entry: dict[str, Any],
    known: dict[str, Any],
    broker: Callable[..., Any],
    sleep: Callable[[float], Any] = time.sleep,
) -> dict[str, Any]:
    """The tool's whole result for one stated rule."""
    words = _own_words(args.get("quote"), entry)
    if not known:
        return _nothing("Not recorded: this turn has no verified sender and email.", NO_PROMISE)
    if not words:
        why = "Not recorded: the quote is not their exact words from this email."
        return _nothing(why, NO_PROMISE, _AGAIN)
    declared = {k: args.get(k) for k in ("about", "doc_kinds", "whose", "reader")}
    named = list(rule_reach.kinds_named(str(entry.get("own_text") or "")))
    try:
        answer = ask(broker, {"action": VERB, **known, "text": words, **declared, "named": named})
        run_id = str(answer.get("run_id") or "")
        # Already in the store, whoever said it first: there is no run to wait for.
        if not answer.get("installed_at") and (run_id or not answer.get("already_recorded")):
            _installed(broker, run_id, sleep)
        return _sentence(answer)
    except Refused as exc:
        if exc.to_smd:
            rules_by_hand.record(session_id, f"rule stated; not the seat's to record: {exc}")
        return _nothing(f"Not recorded: {exc}.", NO_PROMISE)
    except Failed as exc:
        _page(session_id, f"rule stated; not recorded as stated: {exc}")
        return _nothing("Not recorded: it could not be recorded just now.", NO_PROMISE)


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


__all__ = [
    "MIN_QUOTE",
    "NOT_UNDONE",
    "NO_PROMISE",
    "POLL_DELAYS",
    "VERB",
    "VERB_LIST",
    "VERB_STATUS",
    "VERB_UNDO",
    "propose",
    "propose_tool",
    "undo",
    "undo_note",
    "undo_tool",
]
