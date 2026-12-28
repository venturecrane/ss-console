"""The letters that say how a held act or an SMD request ended (ss-console#2546).

Each goes to the person who asked, when they are not in front of the seat:

1. an act (an order, a filing, a send the Operator held for an administrator's
   go-ahead) that nobody answered in time lapsed, and nothing was done;
2. a change only SMD makes (a routine, a schedule, a channel, an on/off) was
   made, or will not be. Before this SMD's answer stopped at SMD's own mailbox,
   and a granted request and an ignored one looked the same to the person.

A RULE GETS NO LETTER. It applies the moment it is stated and the reply to that
email says so (``shared.stated_rules``).

WHY TEMPLATES AND NOT PROSE. Every one of these is a message about a decision,
sent to a named person, with no human between the decision and the send. A
composed body would put the model in the position of describing a decision it did
not make. The bodies interpolate only authored or broker-minted values: the
request read back verbatim, its tag, and SMD's own quoted words. Nothing here
states a timeline, a promise, or a commitment nobody has made.

WHY IT IS INJECTED. ``send`` is an argument, not an import. The send has to run
through the trust plugin's gate (see :mod:`shared.send_dispatch` for the layout
reason), and every branch here has to be provable in a test without a broker or a
mailbox. This module decides WHAT to say and to WHOM, and never whether a send is
allowed. Every function returns a :class:`Notification` saying whether it went.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Notification:
    """What one notification attempt did, and what the Operator may now say.

    ``note`` is written to be injected into the model's context verbatim. On the
    failure path it is an INSTRUCTION to be honest rather than a description of
    the failure, because the failure the loop has to survive is the model
    smoothing over a send that did not happen.
    """

    sent: bool
    note: str
    recipients: tuple[str, ...] = field(default_factory=tuple)
    reason: str = ""
    #: The send's answer was lost, so the message may be out
    #: (``DispatchResult.outcome_unknown``). Not sent as far as anyone can
    #: prove, and never to be sent again on that basis.
    outcome_unknown: bool = False


#: ``(to, subject, text, session_id, cc) -> object with .sent/.reason``
SendFn = Callable[..., Any]


def _clean(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _passes_scan(body: str) -> bool:
    """Would the seat's own outbound scan let this body out?

    WHY AN OUTCOME LETTER CHECKS ITSELF (2026-10-16). Every outcome letter
    quotes the request back verbatim, and a request is whatever the firm typed or
    the Operator built: on A&P act 7fbf43bb was a records order whose readback
    carried the vendor's "$100.00" custodian fee. The out-of-turn send runs with
    an empty session, so no figure is provenance-verified, the scan refused the
    letter, and the sweeper retried it every thirty seconds for 21 hours while
    the person it was for heard nothing. A letter that can never pass is not a
    transient failure. So the letter is composed to pass: the full quotation
    when it is clean, the bare tag when it is not. The tag is enough, because the
    letter is anchored to the email the request was made in.

    Most-restrictive scan (no cohort, no vertical, no provenance), the same
    posture the out-of-turn send gets. A scan that cannot run reads as a hit.
    """
    try:
        from shared.outbound_gate import evaluate

        return bool(evaluate(body, None, None).allowed)
    except Exception:  # noqa: BLE001 -- unknown means quote less, never more
        logger.warning("rule_dispatch: outcome letter scan could not run; sending the tag only")
        return False


def _compose(template: str, tagged: str, tag: str, **values: Any) -> str:
    """``template`` with the full quotation, or with ``tag`` alone if the
    quotation would be refused by the outbound scan (see :func:`_passes_scan`)."""
    body = template.format(readback=tagged, **values)
    return body if _passes_scan(body) else template.format(readback=tag, **values)


#: An ACT (a ``tool_call`` row: an order, a filing, a send the Operator built
#: and held for a yes) is not a rule, and "your rule lapsed" about a records
#: order tells the person something they never asked for. Same news, its own
#: noun, and no claim about who was meant to answer: the readback itself said.
_ACT_LAPSED_SUBJECT = "Your request lapsed unconfirmed [act {proposal_id}]"

_ACT_LAPSED_BODY = """Nobody confirmed this request in time, so it lapsed and nothing was done:

{readback}

Say it again if you still want it.
"""


def _ops_readback(proposal_id: str, text: str) -> str:
    """The operations readback, rendered the way the broker renders it.

    The tag WORD is the whole difference between "an act an administrator
    releases" and "a change SMD made".
    """
    return f"[ops {proposal_id}] {text}"


#: The two answers, in the Operator's own voice (2026-12-12): the firm is told
#: what was decided, never who decided it or where else to write. SMD's words
#: are still quoted as given, never paraphrased.
_OPS_DONE_SUBJECT = "This is set up [ops {proposal_id}]"

_OPS_DONE_BODY = """The change you asked for is made:

{readback}
{note}
Nothing else is needed from you. If it is not working the way you expected, tell
us.
"""

_OPS_DECLINED_SUBJECT = "This change will not be made [ops {proposal_id}]"

_OPS_DECLINED_BODY = """The change you asked for will not be made:

{readback}
{note}
Nothing changed. If we misread the request, tell us what you meant.
"""

#: How SMD's own words are quoted, and they ARE quoted rather than paraphrased.
#: An Operator composing its own account of somebody else's business decision
#: would be inventing client-facing content; a quotation is a report.
_OPS_REASON_LINE = '\nThe reason: "{reason}"\n'
_OPS_DONE_NOTE_LINE = '\nA note on it: "{reason}"\n'


def notify_act_lapsed(
    *,
    proposal_id: str,
    text: str,
    requester: str,
    send: SendFn,
    session_id: str = "",
    anchor: dict[str, str] | None = None,
) -> Notification:
    """Tell the person who asked for an act that nobody answered it in time.

    The one ending an act has a letter for: one that ran is answered by the run
    itself, and one that was refused is answered in the reply to the refusal.

    ``anchor`` is the act's row: the broker resolves it to the email the act was
    asked for in, recorded when the row was made. The caller marks the broker
    AFTER this returns sent, never before: a mark written first would trade a
    duplicate note for a silence.
    """
    proposal_id = _clean(proposal_id)
    requester = _clean(requester)
    if not requester:
        return Notification(sent=False, note="", reason="no requester to tell")
    tag = f"[act {proposal_id}]"
    result = send(
        to=[requester],
        cc=[],
        subject=_ACT_LAPSED_SUBJECT.format(proposal_id=proposal_id),
        text=_compose(_ACT_LAPSED_BODY, f"{tag} {_clean(text)}", tag),
        session_id=session_id,
        anchor=anchor,
        lane=None,
    )
    sent = bool(getattr(result, "sent", False))
    reason = _clean(getattr(result, "reason", ""))
    if not sent:
        logger.info("rule_dispatch: lapse of act %s NOT delivered (%s)", proposal_id, reason)
    return Notification(
        sent=sent,
        note="",
        recipients=(requester,),
        reason=reason,
        outcome_unknown=bool(getattr(result, "outcome_unknown", False)),
    )


def notify_ops_outcome(
    *,
    kind: str,
    proposal_id: str,
    text: str,
    requester: str,
    send: SendFn,
    by: str = "",
    reason: str = "",
    session_id: str = "",
    anchor: dict[str, str] | None = None,
) -> Notification:
    """Tell the person who asked how SMD answered their operations request.

    THE HALF ss-console#2546 WAS MISSING. Before this the Operator told somebody
    their request had been passed on, which was true, and that was the last they
    heard of it: SMD's answer reached the desk's own mailbox and stopped there.
    From where the person sat, a request that was granted and a request that was
    ignored produced exactly the same silence.

    TWO SENTENCES, NOT ONE PARAMETERISED SENTENCE: they are different news and
    the reader must know which happened without parsing a clause.

    ``by`` IS NOT RENDERED, and its absence is the point rather than an omission.
    Who at SMD answered is on the broker row and in the ledger; putting a named
    individual in front of the firm would make the answer read as one person's
    opinion instead of the firm's, and it is a person's address, which the
    requester has no reason to hold.

    ``reason`` is SMD's OWN WORDS, quoted. It is optional on a ``done`` (where it
    reads as a note) and usual on a ``declined`` (where it is the answer). Its
    absence renders as nothing at all rather than as an empty quotation.
    """
    proposal_id = _clean(proposal_id)
    requester = _clean(requester)
    if not requester:
        return Notification(sent=False, note="", reason="no requester to tell")
    readback = _ops_readback(proposal_id, _clean(text))
    tag = f"[ops {proposal_id}]"
    quoted = _clean(reason)
    if kind == "done":
        subject = _OPS_DONE_SUBJECT.format(proposal_id=proposal_id)
        body = _compose(
            _OPS_DONE_BODY,
            readback,
            tag,
            note=_OPS_DONE_NOTE_LINE.format(reason=quoted) if quoted else "",
        )
    elif kind == "declined":
        subject = _OPS_DECLINED_SUBJECT.format(proposal_id=proposal_id)
        body = _compose(
            _OPS_DECLINED_BODY,
            readback,
            tag,
            note=_OPS_REASON_LINE.format(reason=quoted) if quoted else "",
        )
    elif kind == "lapsed":
        # An operations request has no lapse letter (2026-12-12): it never
        # lapses on the clock (the broker's ``pending_rule_store.sweep``), so
        # this is only an older row; it ends with no letter, never "nobody at
        # SMD answered" (that letter went to a firm about work it already had).
        return Notification(sent=False, note="", reason="an operations request has no lapse letter")
    else:  # pragma: no cover - a caller bug, not a runtime state
        raise ValueError(f"unknown operations outcome kind: {kind!r}")
    result = send(
        to=[requester],
        cc=[],
        subject=subject,
        text=body,
        session_id=session_id,
        anchor=anchor,
        lane=None,
    )
    sent = bool(getattr(result, "sent", False))
    send_reason = _clean(getattr(result, "reason", ""))
    if not sent:
        logger.info(
            "rule_dispatch: %s outcome for operations request %s NOT delivered (%s)",
            kind,
            proposal_id,
            send_reason,
        )
    return Notification(
        sent=sent,
        note="",
        recipients=(requester,),
        reason=send_reason,
        outcome_unknown=bool(getattr(result, "outcome_unknown", False)),
    )


__all__ = [
    "Notification",
    "SendFn",
    "notify_act_lapsed",
    "notify_ops_outcome",
]
