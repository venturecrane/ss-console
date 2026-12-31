"""A held reply the agent is TOLD about (ss-console#2367).

WHY THIS EXISTS
---------------
The relay runs on ``post_tool_call``, whose return value the firing site
collects and ignores (``docs/hook-surface.md`` §2, "Observer only"). So every
hold this plugin makes was, until now, written to two places the agent cannot
read: a D1 audit row (``REPLY_HELD``) and a Sentry message. The model's turn
saw ``create_draft -> ok`` and nothing else.

That is the ss#2367 shape end to end: on 2026-08-13 the Operator read fifteen
documents on 2026-PI-104, filed a demand letter through the checked seam, drafted
a reply naming it, and the reply was held on a Tier-1 marker. The turn ended 23
seconds later with no redraft and no minimal note, and ``demand-letter-drafter``'s
authored recovery ("do not retry the same content, and do not drop the work.
Redraft once... If refused twice, deliver the minimal factual note") could not
have fired: the authored recovery was never delivered to the surface the model
reads. Authored is not delivered.

WHAT THIS DOES
--------------
Records each hold against its ``tool_call_id`` and renders it as text the reply
plugin appends to the draft tool's own result at ``transform_tool_result`` --
the hook that fires for the SAME ``tool_call_id`` and whose first ``str``
return replaces the tool result (``model_tools.py:847-857``). It is not
ordered after ``post_tool_call``: at the pinned Hermes it fires first, so the
relay decides in whichever hook comes first (``relay.DecidedOnce``).
So the hold lands in the model's context in the same turn, in-band, attached to
the very call that produced it. Nothing here decides anything: the hold already
happened, this is only the telling.

WHAT IT DOES NOT DO
-------------------
* It never carries the draft body, and never any inbound text. The only
  non-constant strings are the closed-vocabulary hold reason and the verified
  inbound sender's address (sanitized here anyway), with one bounded exception:
  an output-checklist hold carries ``detail``, the checklist's own short quote
  of the offending fragment ("'16:30'"), because a model told "fix the time"
  without being shown which time cannot reliably fix it. The model composed
  that fragment itself, so the quote hands it nothing it did not already hold,
  and the audit row still records rule names only.
* It says nothing when the reply is durably queued for automatic release: a
  rate-held reply that WILL go out on its own is not silence, and telling the
  agent "not delivered" there would provoke a redraft that duplicates it.
* It is not a gate. A failure to record or render a notice leaves the hold
  exactly as effective as it was.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

# Hold reasons whose recovery is "redraft once, strip only the flagged class"
# -- the content classes ``demand-letter-drafter``'s SKILL.md prescribes for.
# Everything else gets the structural wording (a redraft of the same body
# would be held identically, so asking for one would be a loop).
_CONTENT_REASON_PREFIXES = ("fabrication:", "content_sensitive")

_REDRAFT_GUIDANCE = (
    "Redraft once. Keep every captured fact (what you did, where the artifact "
    "lives, what is reserved, what the record does not establish) and strip "
    "ONLY the flagged content class. If a redraft is held again, deliver the "
    "minimal factual note so a person still learns that the work happened and "
    "what is waiting on them."
)

_SECOND_HOLD_GUIDANCE = (
    "This is hold {n} for this inbound message. Do NOT redraft the same content "
    "again. Deliver the minimal factual note now (what happened, where the work "
    "lives, what awaits a person), or escalate."
)

_REASON_HINTS: dict[str, str] = {
    "matter_mismatch": (
        "The reply cites a matter this recipient is not a party to. Do not "
        "restate it: reply about matters this person is on, or escalate."
    ),
    "duplicate_reply": (
        "A reply to this inbound message was already delivered. This second "
        "draft was not transmitted. Do not redraft; the person has been told."
    ),
    "recipient_mismatch": (
        "The draft addressed someone other than the person who wrote in. A "
        "reply can only go back to that sender, and only to that sender."
    ),
    "sender_not_on_roster": (
        "This sender is not on the organization roster, so no reply is sent "
        "autonomously. The draft stands; a person has to take it from here."
    ),
    "empty_body": "The draft carried no body to relay. A subject alone is not a reply.",
    "output_checklist": (
        "The reply carried something a paralegal would correct before sending it. "
        "Correct exactly what is listed and draft the reply again."
    ),
    "advertising_gate": (
        "The reply carried something California's attorney-advertising rules do not "
        "allow in a draft of public content. Correct exactly what is listed and draft "
        "the reply again."
    ),
    "send_failed": (
        "The transport refused or failed while sending, so delivery is not "
        "confirmed. Do not resend the same draft: a send that half-succeeded "
        "would reach the person twice. Escalate so a person confirms whether it "
        "arrived and reaches them if it did not."
    ),
    "promise_unrecorded": (
        "This reply says you will follow up, and that follow-up could not be recorded, so nothing was sent. "
        "Do not resend or reword it, and send nothing else for this email: end the turn now. The email stays "
        "unanswered and is handed to the firm's workspace, which answers it."
    ),
    "matter_files_refused": (
        "The matter files staged for this reply cannot go on it, so nothing was "
        "sent and the staging is cleared. Draft the reply again WITHOUT saying any "
        "file is attached: tell the person which records could not be sent and why, "
        "and where each one is on the matter."
    ),
    "matter_files_review": (
        "This seat has SMD review every reply that carries matter files. Your reply "
        "and its files are waiting for that review and go exactly as written once "
        "approved. Do not redraft, resend, or tell anyone the files were sent."
    ),
    "matter_files_review_unsupported": (
        "This reply must wait for SMD's review, and on this seat a reply like it "
        "cannot be released from that review, so nothing was sent and the email is "
        "closed. Do not redraft or resend. Escalate so a person answers it."
    ),
    "matter_files_rate_limited": (
        "The reply carries matter files and the reply channel is at its rate limit, "
        "so it was not queued (a queued reply would lose its files). Nothing was sent. "
        "Escalate so a person sends the files."
    ),
    "no_inbox_id": "No inbox was recorded for the original message, so there is nothing to thread into.",
    "fixed_wording": (
        "This reply is its job's fixed wording and nothing else. Nothing was sent "
        "and the one reply is still yours. Draft the reply again with exactly the "
        "text below as the whole body: no greeting, no sign-off, no other sentence."
    ),
    # A turn's required sentences (relay step 5a), not a task's whole reply: the
    # sentences go as paragraphs, in any order, beside the rest of the answer.
    "fixed_wording_paragraphs": (
        "This reply must carry the required sentence or sentences quoted below. Nothing "
        "was sent and the one reply is still yours. Draft the reply again with each "
        "required sentence word for word, exactly once, as its own paragraph, in any "
        "order. Other paragraphs that answer the email may go before, between or after them."
    ),
    "mechanics_named": (
        "The reply described how the work is done. Nothing was sent and the one "
        "reply is still yours. Draft it again without the phrase below, in the "
        "person's terms: what they asked, and what they will get."
    ),
    "firm_question": (
        "The reply asked the firm a question. Nothing was sent and the one reply "
        "is still yours. Draft it again as statements of what you did or will do, "
        "as described below."
    ),
    "limit_named": (
        "The reply told the person something you cannot do. Nothing was sent and the one "
        "reply is still yours. Draft it again as the note below says."
    ),
}

#: Holds whose guidance stands on every attempt: the redraft that clears them is
#: named exactly, so "do not redraft" on a second hold would be the wrong advice.
_EXACT_REDRAFT_REASONS = frozenset(
    {"fixed_wording", "mechanics_named", "firm_question", "limit_named"}
)
#: The detail of a fixed-wording hold past the relay's redraft cap (relay_checks
#: step 5a, every seat): the one case "draft it again" is the wrong advice.
FIXED_WORDING_STOP = (
    "fixed_wording: nothing was sent. This reply has been held too many times for words other "
    "than its fixed sentence. Do not draft it again; SMD has been told."
)
#: The same, for a reply held too often for naming the machinery (tier 1).
MECHANICS_STOP = (
    "mechanics_named: nothing was sent. This reply has been held too many times for describing "
    "how the work is done. Do not draft it again; SMD has been told."
)
#: The same, for a reply held too often for stating a limit of the Operator's own.
LIMIT_STOP = (
    "limit_named: nothing was sent. This reply has been held too many times for telling the "
    "person what cannot be done. Do not draft it again; SMD has been told."
)
_STOP_GUIDANCE = "Do not draft this reply again."
#: How the relay's step-5a refusal begins (``shared.turn_says.REFUSAL_LEAD``,
#: pinned equal by test): such a hold is told the paragraph rule, never the
#: broker's whole-body one, which would contradict its own detail.
SAY_REFUSAL_LEAD = "fixed_wording: nothing was sent and the one reply is still yours. The reply "
#: The broker's quoted wording: a held task's two or three sentences, or a
#: delivered task's whole reply (a drafted document's marker and caption lines).
_MAX_EXACT_DETAIL_LEN = 6000

#: A reply that promised a follow-up the broker could not record, so it sent nothing (``relay.PromiseUnrecorded``).
PROMISE_UNRECORDED = "promise_unrecorded"

#: A reply that went out and then faulted before its record was finished
#: (``relay_sent.trace_incomplete``). Not a hold: the one notice that says SENT.
SENT_TRACE_INCOMPLETE = "sent_trace_incomplete"
_SENT_TRACE_INCOMPLETE_TEXT = (
    "[reply-channel] YOUR REPLY WAS SENT to {recipient}, but recording it hit an "
    "error, so SMD has been told. Do not send it again and do not redraft it: a "
    "second reply would reach them twice."
)

_GENERIC_HINT = (
    "The draft was not transmitted, and no automatic release is queued for it. "
    "Do not assume the person has been told."
)

_MAX_REASON_LEN = 120
_MAX_DETAIL_LEN = 800
_MAX_RECIPIENT_LEN = 254


def _sanitize(value: str, limit: int) -> str:
    """One line, bounded. The reason is ours and the address is a verified
    inbound sender, but this text is injected into the model's context, so it
    is normalized rather than trusted."""
    if not isinstance(value, str):
        return ""
    flat = " ".join(value.split())
    return flat[:limit]


@dataclass(frozen=True)
class HoldNotice:
    """One held reply, as the agent will be told about it."""

    reason: str
    recipient: str
    message_id: str
    attempt: int = 1
    #: What to correct, fragments included (the output checklist's describe()).
    #: Model-facing only: it is rendered into this notice and never into a row.
    detail: str = ""


def render(notice: HoldNotice) -> str:
    """The model-facing text for one hold. No em dashes (house style)."""
    reason = _sanitize(notice.reason, _MAX_REASON_LEN) or "unspecified"
    recipient = _sanitize(notice.recipient, _MAX_RECIPIENT_LEN) or "the inbound sender"
    if reason == SENT_TRACE_INCOMPLETE:
        return _SENT_TRACE_INCOMPLETE_TEXT.format(recipient=recipient)
    exact = reason in _EXACT_REDRAFT_REASONS
    if exact:
        stopped = notice.detail in (FIXED_WORDING_STOP, MECHANICS_STOP, LIMIT_STOP)
        paragraphs = reason == "fixed_wording" and notice.detail.startswith(SAY_REFUSAL_LEAD)
        hint = _REASON_HINTS["fixed_wording_paragraphs" if paragraphs else reason]
        guidance = _STOP_GUIDANCE if stopped else hint
    elif notice.attempt >= 2:
        guidance = _SECOND_HOLD_GUIDANCE.format(n=notice.attempt)
    elif reason.startswith(_CONTENT_REASON_PREFIXES):
        guidance = _REDRAFT_GUIDANCE
    else:
        guidance = _REASON_HINTS.get(reason, _GENERIC_HINT)
    text = (
        "[reply-channel] YOUR REPLY WAS NOT SENT. The draft was created, but the "
        f"reply channel held it: {reason}. Nobody has been told, and {recipient} "
        f"is still waiting. {guidance}"
    )
    detail = _sanitize(notice.detail, _MAX_EXACT_DETAIL_LEN if exact else _MAX_DETAIL_LEN)
    if detail:
        said = "The broker says" if exact and reason != "firm_question" else "What to correct"
        text += f" {said}: {detail}"
    return text


def append_notice(result: str, notice: HoldNotice) -> str:
    """The draft tool's own result with the hold appended.

    Appended rather than substituted: the draft id in the result is real and
    the agent may need it to update the draft it is about to redraft.
    """
    base = result if isinstance(result, str) else ""
    text = render(notice)
    return f"{base}\n\n{text}" if base else text


class HoldNoticeStore:
    """Per-``tool_call_id`` holds, taken exactly once, with a per-message count.

    Bounded and thread-safe. ``take`` is destructive so one hold is told once:
    a second ``transform_tool_result`` for the same call (a retried dispatch,
    a second registrant) does not re-announce it. The attempt counter is keyed
    by the INBOUND message id, not the call, because "refused twice" in the
    authored recovery means twice for the same person's question.
    """

    def __init__(self, max_entries: int = 64, max_counts: int = 256) -> None:
        self._max = max(1, int(max_entries))
        self._max_counts = max(1, int(max_counts))
        self._pending: dict[str, HoldNotice] = {}
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def record(
        self,
        *,
        tool_call_id: str,
        reason: str,
        recipient: str,
        message_id: str,
        detail: str = "",
        counted: bool = True,
    ) -> None:
        """``counted=False`` for a notice that is not a hold of this email (a
        reply that WAS sent): it must not make the email's next hold read as a
        second refusal."""
        key = tool_call_id if isinstance(tool_call_id, str) else ""
        msg = message_id if isinstance(message_id, str) and counted else ""
        with self._lock:
            if len(self._counts) >= self._max_counts:
                self._counts.clear()
            attempt = self._counts.get(msg, 0) + 1 if msg else 1
            if msg:
                self._counts[msg] = attempt
            if len(self._pending) >= self._max:
                self._pending.clear()
            self._pending[key] = HoldNotice(
                reason=reason or "",
                recipient=recipient or "",
                message_id=message_id if isinstance(message_id, str) else "",
                attempt=attempt,
                detail=detail if isinstance(detail, str) else "",
            )

    def pending(self, tool_call_id: str) -> bool:
        """Whether a notice is waiting for this call (not yet taken)."""
        key = tool_call_id if isinstance(tool_call_id, str) else ""
        with self._lock:
            return key in self._pending

    def take(self, tool_call_id: str) -> HoldNotice | None:
        key = tool_call_id if isinstance(tool_call_id, str) else ""
        with self._lock:
            return self._pending.pop(key, None)

    def _reset_for_tests(self) -> None:
        with self._lock:
            self._pending.clear()
            self._counts.clear()


__all__ = [
    "HoldNotice",
    "HoldNoticeStore",
    "append_notice",
    "render",
]
