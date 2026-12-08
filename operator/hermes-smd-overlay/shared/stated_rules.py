"""A firm administrator's written rule, recorded and in the wording store in the same turn
(Captain, 2026-12-08), on a seat whose ``logic_in_code.rules_by_hand`` is ``enforce``.

THE FAULT. An attorney's drafting request also stated three standing rules for
special interrogatories. ``establish_propose`` wrote a ``rule_stated`` owed item,
which pages nobody by design, and returned "Got it, we'll do it that way from now
on."; the rules waited 16 minutes for SMD to record them by hand, and the request
they were stated in was drafted without them.

THE CAPTAIN'S RULE. When an attorney with the authority writes a rule, the
Operator takes it and applies it from then on, right then: no read-back, no SMD
step. So :func:`propose_tool`:

1. records the rule in the turn, through the broker's ``rule_record_stated``
   (SMD's own recorder's checks against the mailbox and its install path): the
   words are the model's ``quote``, which must be a verbatim run of what this
   sender wrote in this email; the person is the turn's verified sender; the
   document kinds are those the model names that their words name too, or, when
   it names none, the ones their words name (the request's own kind among them);
   class and reach are checked as on every seat;
2. waits for the install (the intake's converge window, :data:`POLL_DELAYS`), so
   :data:`rules_by_hand.SAY` is said only once the rule is in the wording store
   (a job already running for the request picks it up before its drafting step,
   ``runners/jobs/jobs/firm_wording.refresh``);
3. records nothing for anyone but a firm administrator (``scope.admins``, the
   people who may apply a firm rule without waiting on anyone; the broker checks
   it again): the reply then says nothing about later work;
4. pages SMD (``rule_stated_unrecorded``) only when the write itself failed: the
   broker could not be reached or answered a technical failure, or the install
   did not land in time. The firm is never told SMD will look at it; the reply
   makes no promise (``forbid``).

Never raises.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Any

from shared import (
    output_classes,
    provenance,
    rule_confirm,
    rule_reach,
    rules_by_hand,
    smd_owed,
    wording_rules,
)

logger = logging.getLogger(__name__)

#: The broker verb that records a stated rule (``workspace_broker/rule_record_stated.py``).
VERB = "rule_record_stated"
#: The broker verb that reads an install run's result.
VERB_STATUS = "establish_status"
#: The fewest characters a quote may have: a rule, not a word of one.
MIN_QUOTE = 12
#: How long the turn waits out the intake's converge window: front-loaded, about 100 s in all
#: (the plugin's ``_INSTALL_POLL_DELAYS``; a pilot install took 20 s).
POLL_DELAYS: tuple[float, ...] = (0.0, 2.0, 3.0, 5.0, 8.0, 12.0, 15.0, 18.0, 18.0, 18.0)
#: The tool's result when the rule is recorded and in force.
RECORDED = {"say": rules_by_hand.SAY}
#: What the reply may not do on a turn whose rule was not recorded.
NO_PROMISE = {"promise": True}


class _Failed(Exception):
    """The write failed: SMD is paged."""


def _not_recorded(why: str, retry: bool) -> dict[str, Any]:
    again = (
        " If they did state a standing rule for the firm's documents, call establish_propose again "
        "with `quote` set to their exact words for it."
        if retry
        else ""
    )
    return {
        "say": "none",
        "instruction": f"Not recorded: {why}.{again} "
        + rules_by_hand.NONE_INSTRUCTION
        + " Say nothing about how later work will be done.",
        "forbid": NO_PROMISE,
    }


def _own_words(quote: Any, entry: dict[str, Any]) -> str:
    """The quote, when it is a verbatim run of what this turn's sender wrote; else ''."""
    own = entry.get("own_text")
    if not isinstance(quote, str) or len(quote.strip()) < MIN_QUOTE or not isinstance(own, str):
        return ""
    return " ".join(quote.split()) if rule_confirm.quote_is_in(quote, own) else ""


def _subject(
    args: dict[str, Any], entry: dict[str, Any], cfg: Any, on_reach: bool
) -> dict[str, Any]:
    """The rule's reach as every proposal's is cut, with the kinds their own words name when the model
    named none: a rule recorded as stated needs its document kinds."""
    subject = rule_reach.subject_for_broker(args, entry, cfg, on_reach)
    subject = subject if isinstance(subject, dict) else {}
    if not subject.get("doc_kinds"):
        named = rule_reach.kinds_named(entry.get("own_text"))
        subject = {**subject, **({"doc_kinds": list(named)} if named else {})}
    return subject


def _refusal(args: dict[str, Any], entry: dict[str, Any], cfg: Any, on_reach: bool) -> str:
    """Why this rule is not the sender's to record this way, or ''."""
    if entry.get("is_admin") is not True:
        return "only the firm's administrators set standing rules on this seat"
    if args.get("scope") == "person":
        return "a standing rule here is the firm's, for its documents"
    subject = args.get("subject") if isinstance(args.get("subject"), dict) else {}
    named = subject.get("output_class")
    if named and not output_classes.is_output_class(named):
        return f"{named} is not a kind of output this seat makes"
    return rule_reach.gate(args, entry, cfg, on_reach) or ""


def _installed(broker: Callable[..., Any], run_id: str, sleep: Callable[[float], Any]) -> None:
    """Wait for the install run's result; raise :class:`_Failed` unless it says installed."""
    for delay in POLL_DELAYS:
        if delay:
            sleep(delay)
        answer = broker({"action": VERB_STATUS, "run_id": run_id})
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            raise _Failed(f"install run {run_id} could not be read")
        result = answer.get("result")
        if isinstance(result, dict):
            if result.get("status") == "installed":
                return
            raise _Failed(f"install run {run_id} ended {str(result.get('status') or '?')[:40]}")
    raise _Failed(f"install run {run_id} not installed after {int(sum(POLL_DELAYS))} s")


def _record(
    broker: Callable[..., Any], request: dict[str, Any], sleep: Callable[[float], Any]
) -> str:
    """Record and wait for the install. '' when in force; the refusal when it is not theirs; raises
    :class:`_Failed` when the write failed."""
    try:
        answer = broker(request)
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            raise _Failed(
                str((answer or {}).get("error") if isinstance(answer, dict) else "no answer")[:160]
            )
        if answer.get("accepted") is not True:
            if answer.get("technical") is False:
                return str(answer.get("reason") or "refused")[:200]
            raise _Failed(str(answer.get("reason") or "refused")[:160])
        if not answer.get("installed_at"):
            _installed(broker, str(answer.get("run_id") or ""), sleep)
    except _Failed:
        raise
    except Exception as exc:  # noqa: BLE001 - an unreachable broker is a failed write
        raise _Failed(f"the broker could not be reached ({type(exc).__name__})") from exc
    return ""


def propose_answer(
    session_id: Any,
    args: dict[str, Any],
    entry: dict[str, Any],
    request: Callable[[], dict[str, Any]],
    broker: Callable[..., Any],
    refused: str = "",
    sleep: Callable[[float], Any] = time.sleep,
) -> dict[str, Any]:
    """The tool's whole result for one stated rule. ``request`` builds the broker request once the words
    are checked; ``refused`` is why the rule is not the sender's to record ('' when it is)."""
    if refused:
        return _not_recorded(refused, retry=entry.get("is_admin") is True)
    words = _own_words(args.get("quote"), entry)
    if not words:
        return _not_recorded("the quote is not their exact words from this email", retry=True)
    try:
        why = _record(broker, {**request(), "text": words}, sleep)
    except _Failed as exc:
        what = f"rule stated; not recorded as stated: {exc}"
        if not rules_by_hand.record(session_id, what, kind=smd_owed.KIND_RULE_UNRECORDED):
            logger.error(
                "stated_rules: a stated rule was neither recorded nor paged to SMD: %s", exc
            )
        return _not_recorded("it could not be recorded just now", retry=False)
    return RECORDED if not why else _not_recorded(why, retry=False)


def propose_tool(
    args: dict[str, Any],
    kwargs: dict[str, Any],
    stash: dict[str, Any],
    broker: Callable[..., Any],
    load_config: Callable[[], Any],
) -> str:
    """``establish_propose`` on a rules-by-hand seat: :func:`propose_answer` for this turn."""
    session_id = kwargs.get("session_id")
    key = provenance.resolve_session(session_id if isinstance(session_id, str) else None)
    entry = (stash.get(key) if key else None) or {}
    cfg = load_config()
    on_reach = wording_rules.switched_on()
    origin = rules_by_hand._origin(session_id)

    def request() -> dict[str, Any]:
        return {
            "action": VERB,
            "sender": str(entry.get("sender") or "").strip().lower(),
            "message_id": str(getattr(origin, "message_id", "") or ""),
            "subject": _subject(args, entry, cfg, on_reach),
        }

    refused = _refusal(args, entry, cfg, on_reach)
    if not refused and (origin is None or not entry.get("sender")):
        refused = "this turn has no verified sender and email"
    return json.dumps(
        propose_answer(session_id, args, entry, request, broker, refused), ensure_ascii=False
    )


__all__ = [
    "MIN_QUOTE",
    "POLL_DELAYS",
    "RECORDED",
    "VERB",
    "VERB_STATUS",
    "propose_answer",
    "propose_tool",
]
