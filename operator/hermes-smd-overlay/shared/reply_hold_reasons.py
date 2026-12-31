"""The reply relay's closed vocabulary of hold reasons, which the heartbeat
rides on the wire as ``reply_held:<reason>`` (``shared/heartbeat.py``). Its own
module so the list grows without growing the heartbeat (2026-11-19)."""

from __future__ import annotations

#: The REPLY_HELD reason the reply plugin writes when SMD rejects a records
#: reply in review (``hermes-smd-reply._review_one``).
MATTER_FILES_REVIEW_REJECTED = "matter_files_review_rejected"
#: A held records reply whose review ran out after its request had already been
#: answered another way (``shared.review_answered``, 2026-12-10).
MATTER_FILES_REVIEW_ANSWERED = "matter_files_review_answered"

#: The reply relay's own reasons for holding a reply (``hermes-smd-reply``:
#: ``_held`` call sites, ``relay.gate_body``, ``relay.RateLimiter``,
#: ``spec_gate.REASON_OUTPUT_CHECKLIST``). A CLOSED vocabulary: a reason not
#: listed rides as ``reply_held:other`` rather than as whatever string the row
#: carries, so nothing a row was given can reach the wire.
REPLY_HOLD_REASONS = frozenset(
    {
        "sender_not_on_roster",
        "recipient_mismatch",
        "no_inbox_id",
        "device_redirect_unsupported",
        "empty_body",
        "matter_mismatch",
        "output_checklist",
        "advertising_gate",
        "content_sensitive",
        "content_floor_error",
        "outbound_gate_error",
        "fabrication:tier1_marker",
        "fabrication:tier2_citation",
        "fabrication:load_error",
        "fabrication:blocked",
        "rate_limited",
        "rate_limited_per_sender",
        "rate_limited_global",
        "rate_limited_backstop",
        "queued_behind_held",
        # SMD's review of a records reply (``shared.matter_file_review``): the
        # reply is waiting for SMD, the wait ran out with no decision, or the
        # reply could not be held for review on this path at all.
        "matter_files_review",
        "matter_files_review_expired",
        "matter_files_review_unsupported",
        MATTER_FILES_REVIEW_ANSWERED,
        # A reply in words other than the fixed sentence its job or a tool's
        # whole-reply say wrote (the broker's fixed_wording refusal and the
        # relay's say check, 2026-11-19): held for the redraft that sends it.
        "fixed_wording",
        # A reply to a firm address that names the Operator's machinery ("this
        # turn", "drafting job"; ``shared.turn_says.TIER1_PHRASES``), held on
        # every turn and counted apart from fixed_wording (review 2026-11-19).
        "mechanics_named",
        # A reply to firm staff that asks them a question or offers choices
        # (``shared.firm_question``, 2026-11-23): held for the redraft that
        # states what will be done; past its cap it stays held.
        "firm_question",
    }
)

#: Holds that are NOT a person going unanswered (the heartbeat's shortfall
#: rule). ``duplicate_reply``: a reply to that message already went out, and
#: this second draft was the extra one, or the email was handed over and
#: its one reply is someone else's to send. ``matter_files_review_rejected``: SMD
#: itself rejected the reply in review (only ``python -m
#: shared.matter_file_review reject``, run as root, writes it). Paging SMD about
#: its own decision told the Captain "a check held it, reason other, no request
#: linked" (A&P 2026-11-03 21:11 MST): the second and third pages for one
#: deliberate act, after the limit page that asked for it.
#: ``matter_files_review_answered``: the review ran out after the request was
#: already answered by a later reply in its thread or by SMD's stop with a hand
#: answer (2026-12-10: paged 23 hours after SMD's note answered the person).
QUIET_HOLDS = frozenset(
    {"duplicate_reply", MATTER_FILES_REVIEW_REJECTED, MATTER_FILES_REVIEW_ANSWERED}
)

__all__ = [
    "MATTER_FILES_REVIEW_ANSWERED",
    "MATTER_FILES_REVIEW_REJECTED",
    "QUIET_HOLDS",
    "REPLY_HOLD_REASONS",
]
