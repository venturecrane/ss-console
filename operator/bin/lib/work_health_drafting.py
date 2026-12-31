"""The hourly triage's next step for a drafting task that ended held or failed,
by the leading code of its reason (``runners/tasks/tasks/drafting/outcome.py``
REASON_CODES; who owns each and how it ends is ``drafting/endings.py``).

Every drafting reason code has a row here: ``runners/tasks/tests/
test_drafting_endings.py`` fails when one is missing or its class disagrees
with the code's ending. A code with no row falls back to the generic line in
``work_health.py``. Pure data; no import of the runner, which work-health
does not ship with.
"""

from __future__ import annotations

import re
from typing import Optional

WORK_KIND = "drafting"

#: Triage class -> the line the triage email prints as the next step.
STEPS: dict[str, str] = {
    "smd_resume": (
        "SMD resolves what the task names (smd-needs.json or its reason), then resumes it; "
        "nothing reaches the requester until then."
    ),
    "smd_fix": "Our machinery failed and does not resume: find the cause, fix it in code, then run the task again.",
    "smd_hand": "Outside what the Operator drafts today: SMD drafts it by hand, or tells the requester.",
    "smd_check": (
        "It held or failed on our side: read the reason on the seat, fix the cause, then rerun or tell the requester."
    ),
    "firm_told": "Held, and the requester was told why: confirm the reply went, then close it.",
    "smd_noted": "Delivered with a part left for SMD and named in the notes: finish that part.",
    # The requester is never asked (no client loops, 2026-11-23): SMD settles it.
    "smd_request": (
        "Held: code could not tell what to draft from the request. Read the request and the reason on the seat, "
        "then queue it again with what it needs, or draft it by hand; the firm hears only the delivery."
    ),
    # The seat's finish step (removed 2026-12-12; a past row may still carry these): its accepted rows were not
    # filed and nothing was sent; the requester was told nothing.
    "finisher_unfiled": "Nothing was filed. Finish it by hand.",
    # A new version is on the matter and the delivery is not recorded: running anything again files twice.
    "finisher_partial": (
        "A new version IS on the matter; the delivery is not recorded. Do not run the kind of work again. "
        "Read the matter and record the delivery by hand."
    ),
    # A firm rule the Operator could not confirm, named in the attorney notes (rule keeper R1): nothing for
    # SMD, so ``noted`` returns None for it and it never pages.
    "notes_only": "Delivered: what a firm rule could not confirm is named in the attorney notes. Nothing to do.",
}

#: A code whose class line would not be true of it: its own line. WHY (review
#: r32 re-read, 2026-12-02): a held exhibit set is named in no note, so the
#: ``smd_noted`` line ("named in the notes") sent SMD looking for a line that
#: is not there.
CODE_STEPS: dict[str, str] = {
    # Not the request's fault (the class line says code could not read it): our installed rules store.
    "rule_store_unusable": (
        "Held before anything was paid: the firm's installed wording rules cannot be trusted. Read the "
        "rule_store_unusable alert for the cause, repair the installed rules on the seat, then queue the request "
        "again."
    ),
    # Not a fault to fix in code: a filing whose state only the matter's folder can tell (stages/upload.EXITS).
    "filing_send_unknown": (
        "A file's send failed and whether it reached the matter is unknown; running the task again sends nothing. "
        "Read the task's folder on the matter, then finish the filing by hand and record it."
    ),
    "internal_mark_in_file": (
        "A Word file the task made carries a mark of ours (our name, domain, tools or an internal id) in a part "
        "code cannot clean, and nothing was filed. The task's log names the file and where the mark sits: fix the "
        "code that wrote it, then run the task again."
    ),
    "filing_record_predates": (
        "The task's filing record is older than the sent flag, so what was sent cannot be told from it; running the "
        "task again sends nothing. Read the task's folder on the matter, then finish the filing by hand and record it."
    ),
    # Not "outside what the Operator drafts": a firm rule code could not meet on this document, and
    # running it again stops the same way (endings.py: not resumable).
    "rule_unmet": (
        "A firm rule could not be met by code on this document, and running it again stops the same way. Read "
        "the problem list saved beside the task (rulebook/refused-<document>-conflict.json or -recheck.json), then "
        "finish the document by hand."
    ),
    "exhibit_hold": (
        "Delivered: the responses were filed with no exhibits and no Index of Exhibits, and the firm was told "
        "nothing of them. Read the hold's reason on the seat, then build and file the exhibits and the index."
    ),
    # A fault of ours left a firm rule unconfirmed (rule keeper R1): delivered and named in the notes, and
    # named here every time, because the same fault repeats until it is fixed. The fix is in code or in the
    # stored rules; the delivered document is never finished by hand (no person in the loop, 2026-12-04).
    "rule_unmet_conflict": (
        "Delivered: a firm rule would contradict a response or another firm rule, so it was left there and the "
        "notes name it. Read rulebook/refused-<document>-conflict.json beside the task; settle the conflict in the "
        "stored rules."
    ),
    "rule_unmet_recheck": (
        "Delivered with the document as given: a change a firm rule asked could not be found again after it was "
        "made. Read rulebook/refused-<document>-recheck.json beside the task; fix the cause in code."
    ),
    "rule_unchecked_read": (
        "Delivered with the firm's rules not checked: the rule read was refused. Read "
        "rulebook/refused-rules.json beside the task; fix the cause in code."
    ),
    "rule_unchecked_grid": (
        "Delivered with a firm rule not checked: the rule grid was refused. Read rulebook/refused-<document>.json "
        "beside the task; fix the cause in code."
    ),
}

#: Reason code -> triage class.
TRIAGE: dict[str, str] = {
    "request_incomplete": "smd_request",
    "gate_refused": "smd_check",
    "format_check": "smd_resume",
    "record_unreadable": "smd_resume",
    "audit_unsettled": "smd_resume",
    "audit_unrepaired": "smd_resume",
    "notes_unclean": "smd_resume",
    "destination_mismatch": "firm_told",
    "destination_unauthored": "firm_told",
    "no_readable_documents": "firm_told",
    "filing_refused": "smd_check",
    "stage_unfinished": "smd_resume",
    "limit": "smd_resume",
    "no_verdict": "smd_fix",
    "unexpected": "smd_resume",
    "config_missing": "smd_resume",
    "caption_restore_incomplete": "smd_fix",
    "review_held": "smd_resume",
    "readback_mismatch": "smd_fix",
    "held_for_smd": "smd_resume",
    "markup_lint": "smd_resume",
    "check_invalid": "smd_resume",
    "length_limit": "smd_resume",
    "revise_base_unproven": "smd_resume",
    "revise_unchecked": "smd_resume",
    "revise_layout_lost": "smd_resume",
    "revise_unchanged": "firm_told",
    "revise_scope_unclear": "smd_request",
    "revise_declaration": "smd_request",
    "revise_set_unsupported": "smd_request",
    "firm_base_unfit": "smd_resume",
    "firm_base_lost": "smd_resume",
    "no_firm_exemplar": "smd_resume",
    "party_unknown": "smd_resume",
    "party_mismatch": "smd_resume",
    "attorney_not_rostered": "firm_told",
    "roster_unreadable": "smd_resume",
    "served_unknown": "smd_resume",
    "served_other_set": "smd_resume",
    "served_invalid": "smd_resume",
    "served_none": "smd_resume",
    "served_scan": "smd_resume",
    "served_ambiguous": "smd_resume",
    "served_unnumbered": "smd_resume",
    "served_many": "smd_resume",
    "served_prior_draft": "smd_hand",
    "served_amended": "smd_hand",
    "form_incomplete": "smd_resume",
    "form_unconfirmed": "smd_resume",
    "policy_missing": "smd_resume",
    "rule_unplaced": "smd_resume",
    "rule_uncoded": "smd_hand",
    "request_too_large": "smd_resume",
    "request_door_unopenable": "smd_resume",
    "rule_unchecked": "smd_resume",
    "rule_unmet": "smd_hand",
    "rule_changed": "smd_resume",
    "phrase_missing": "smd_noted",
    "exhibit_unresolved": "smd_noted",
    "rule_left": "notes_only",
    "rule_unmet_conflict": "smd_noted",
    "rule_unmet_recheck": "smd_noted",
    "rule_unchecked_read": "smd_noted",
    "rule_unchecked_grid": "smd_noted",
    "exhibit_missing": "smd_hand",
    "exhibit_hold": "smd_noted",
    "revise_item_left": "smd_noted",
    "index_unpaired": "smd_resume",
    "challenge_unread": "smd_resume",
    "prior_draft_routed": "firm_told",
    "finisher_unfiled": "finisher_unfiled",
    "finisher_partial": "finisher_partial",
    "rule_store_unusable": "smd_request",
    "filing_send_unknown": "smd_fix",
    "filing_record_predates": "smd_fix",
    "internal_mark_in_file": "smd_fix",
}


def noted(work_kind: str, reason: Optional[str]) -> Optional[str]:
    """The triage line for a DELIVERED drafting task that left a part for SMD
    (a code its reason carries is ``smd_noted``): each such code's line; None
    for every other delivery."""
    if work_kind != WORK_KIND:
        return None
    # Every SMD code the reason carries, not only its first: a firm-rule defect
    # follows the kind's own reason (an exhibit hold), and both are named
    # (rule keeper R1, review R1-3). ``reason`` is the codes ``carried`` kept, or
    # the reason as written.
    text = str(reason or "").strip()
    codes = text.split() if re.fullmatch(r"[a-z_]+( [a-z_]+)*", text) else _CODE.findall(text)
    steps = [CODE_STEPS.get(c, STEPS["smd_noted"]) for c in dict.fromkeys(codes) if TRIAGE.get(c) == "smd_noted"]
    return " Also: ".join(dict.fromkeys(steps)) or None


#: A code where a delivered reason's part starts: "code: ..." first or after "; ".
_CODE = re.compile(r"(?:^|; )([a-z_]+):")


def carried(work_kind: str, reason: object) -> Optional[str]:
    """The drafting codes a delivered reason carries, space-separated, in order:
    only words this table knows, never the free text around them. None for
    another kind of work or a reason with no code (the caller keeps its leading word)."""
    if work_kind != WORK_KIND or not isinstance(reason, str):
        return None
    codes = [c for c in dict.fromkeys(_CODE.findall(reason.strip().lower())) if c in TRIAGE]
    return " ".join(codes)[:200] or None


def next_step(work_kind: str, code: Optional[str]) -> Optional[str]:
    """The triage line for a drafting task's reason code; None for another kind of work
    or a code with no row (the caller prints its generic line)."""
    if work_kind != WORK_KIND or not code:
        return None
    cls = TRIAGE.get(code)
    return CODE_STEPS.get(code, STEPS[cls]) if cls else None
