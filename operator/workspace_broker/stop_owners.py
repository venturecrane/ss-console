"""Who finishes a task that ends on a stop: the ONE RULE for handed requests, for the seat and the firm's workspace
(12-14).

Every ``[stops.<code>]`` of every kind of a pack declares its ``owner`` (``document_deliverables/runs/core/declaration.py``
``STOP_OWNERS``). A stop is ``workspace`` ONLY when the handed request's own checks cover what the stop checks (a
draft's markup, placeholders, format, its own check; a revision code could not make), so the firm's workspace may
redo the work through its general kind, the result going through that same check before filing. A stop the
handed request cannot re-check stays ``smd``: an accuracy check of the kind's own (a chronology's bar, its entries,
citations, exhibits and layout; a value or date not on its cited page), a safeguard, an ask only SMD decides, a
question for the firm (which document a revision means), or machinery. The tables below are those declarations,
gathered here because the seat's broker ships without the packs;
``document_deliverables/support/tests/test_stop_owners.py`` fails the build whenever a kind's own file declares one they lack
or hold under the other owner, and prints it. They keep the stops of the document and demand kinds removed on
2026-12-27: a task that ended on one is still a row, and who finishes it does not change.

:func:`hands_over` is the rule both sides call (``workspace_broker/handed.py`` on the seat,
``document_deliverables/support/handed_stops.py`` on the workspace): only a declared stop whose owner is ``workspace``
hands. Anything else is SMD's: a stop declared ``smd``, a code no kind declares (a seat reason such as
``held_for_smd`` or ``held_for_smd_discarded``, a runner or machinery code), and anything unreadable. Whether the
task filed something is the caller's check, and fails closed there too. Stdlib only, no I/O.
"""

from __future__ import annotations

import re

#: Every stop a kind declares, or declared before it was removed, ``owner = "workspace"``.
WORKSPACE_STOPS: frozenset[str] = frozenset(
    {
        "amount_not_admitted",
        "coverage_disputed",
        "deliverable_missing",
        "draft_check_failed",
        "format_differs",
        "gap_contradicts_bills",
        "markup_in_text",
        "no_entries",
        "order_check_failed",
        "pages_unaccounted",
        "parts_out_of_order",
        "placeholder_in_paper",
        "plan_not_followed",
        "provider_name_not_clinical",
        "provider_name_unsafe",
        "provider_name_vendor",
        "records_unaccounted",
        "records_unreadable",
        "revise_change_refused",
        "revise_check_failed",
        "revise_delivered_changed",
        "revise_exhibit_no_source",
        "revise_format_no_change",
        "revise_no_such_number",
        "revise_not_a_revision",
        "revise_not_pinned",
        "revise_renumbers",
        "revise_unproven",
        "system_word_in_paper",
        "token_left",
        "token_not_placed",
        "total_not_codes",
    }
)
#: Every stop a kind declares ``owner = "smd"``: listed so a code is known to be declared, never to admit it.
SMD_STOPS: frozenset[str] = frozenset(
    {
        "agent_unsure",
        "allowance_answer_unclear",
        "allowance_declined",
        "bar_not_met",
        "base_not_short_form",
        "brief_version_unknown",
        "chronology_unreadable",
        "citation_impossible",
        "citation_missing",
        "client_identity_unclear",
        "date_not_cited",
        "demand_kind_unclear",
        "entry_held",
        "exhibits_missing",
        "facts_unread",
        "figure_unclear",
        "fill_unreadable",
        "form_attorney_block_missing",
        "form_caption_unverified",
        "form_current_copy_missing",
        "form_definition_custom",
        "form_fill_mismatch",
        "form_not_stocked",
        "form_pattern_unsettled",
        "form_set_number_unsure",
        "form_sets_unusable",
        "format_role_ambiguous",
        "internal_id_in_text",
        "internal_mark_in_file",
        "layout_refused",
        "layout_unusable",
        "measure_void",
        "method_retired",
        "named_file_not_read",
        "no_records",
        "no_signature",
        "not_an_attorney",
        "over_cap",
        "revise_exhibit_label_taken",
        "revise_exhibit_too_large",
        "revise_form_by_hand",
        "revise_format_no_example",
        "revise_which_document",
        "roster_unreadable",
        "set_still_unclear",
        "shorter_than_held",
        "too_many_lines",
        "value_not_on_page",
        "walled_text",
        "work_failed",
    }
)
_CODE = re.compile(r"^[a-z][a-z0-9_]{1,60}$")


def owner(code: str) -> str:
    """``workspace`` or ``smd`` for a declared stop; ``smd`` for anything no kind declares."""
    return "workspace" if _CODE.match(str(code or "")) and code in WORKSPACE_STOPS else "smd"


def hands_over(code: str) -> bool:
    """THE ONE RULE: whether a task that ended on ``code`` goes to the firm's workspace (nothing filed being the
    caller's check)."""
    return owner(code) == "workspace"


__all__ = ["SMD_STOPS", "WORKSPACE_STOPS", "hands_over", "owner"]
