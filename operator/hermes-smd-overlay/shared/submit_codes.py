"""The closed set of codes a task submit's refusal may carry into an audit row (2026-12-23).

A drafting submit that ends with no task answers with a ``code`` beside its ``reason``: the broker's refusal codes
(ss-console ``workspace_broker/drafting_verbs.py`` ``REFUSAL_CODES``), the handed request's ``handed_to_workspace``,
and the tool's own checks before the broker is asked (``hermes-smd-tasks/drafting.py``). The audit plugin records
a code only when it is one of these (``call_facts._shortfall_code``); any other value is recorded as :data:`OTHER`, so a
row never carries a filename, a matter number or a sentence that happened to look like a code.
``tests/test_drafting_tools.py`` holds this set to the broker's own.
"""

from __future__ import annotations

#: A code present but not one of :data:`SUBMIT_CODES`.
OTHER = "other"

SUBMIT_CODES = frozenset(
    {
        # the broker (drafting_verbs REFUSAL_CODES)
        "admins_unreadable", "allowance_spent", "allowance_unauthored", "already_queued", "cap_root_only",
        "class_not_enabled", "class_unlisted_unhanded", "cycle_unreadable", "envelope_invalid", "filing_target",
        "lane_not_enabled", "mailbox_unanswered", "not_admin", "prior_exhibits_by_smd", "prior_filed_by_smd",
        "prior_several_drafts", "prior_unidentified", "prior_which_delivery", "request_graph_unresolved",
        "revise_of_root_only", "revise_of_unknown", "revision_partly_filed", "revision_underway", "underway",
        # the broker's intake (task_intake)
        "handed_to_workspace",
        # the tool's own checks (hermes-smd-tasks drafting.py)
        "no_email_this_turn", "matter_number_missing", "request_ref_unavailable", "request_words_unreadable",
        "broker_unanswered", "second_matter", "attachment_unreadable", "too_many_attachments",
        "attachments_too_large", "class_unlisted", "not_accepted",
    }
)  # fmt: skip


def recorded(parsed: dict) -> str:
    """The code an audit row records for a refused submit ``parsed``: its ``code`` (or a ``reason`` that is one of
    the set) when it is one of :data:`SUBMIT_CODES`; :data:`OTHER` for a code that is not; ``not_accepted`` for an
    answer carrying none (an older broker, another kind's sentence)."""
    code, reason = parsed.get("code"), parsed.get("reason")
    if "code" not in parsed:
        return reason if isinstance(reason, str) and reason in SUBMIT_CODES else "not_accepted"
    return code if isinstance(code, str) and code in SUBMIT_CODES else OTHER
