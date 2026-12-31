"""Every drafting reason code, and what it means for the people around the job.

One row per code in ``outcome.REASON_CODES``: who owns what happens next
(``smd`` or ``firm``), how the job ends (``held``: final, the firm is told;
``failed``: our machinery, SMD alerted; ``delivered``: filed with a part left
and named in the notes), whether SMD can resume it, and the key of what the
firm is told (``FIRM_MESSAGES``). The hourly triage's line for each code is
``operator/bin/lib/work_health_drafting.py``; ``tests/test_drafting_endings.py``
holds the three tables to one another, so a code cannot be added without all
three.

Notes lines for a delivered ending come from ``FIRM_MESSAGES`` by code, never
from model text.
"""

from __future__ import annotations

from dataclasses import dataclass

from .outcome import REASON_CODES

OWNERS = ("smd", "firm")
ENDS = ("held", "failed", "delivered")


@dataclass(frozen=True)
class Ending:
    owner: str
    ends: tuple[str, ...]
    resumable: bool
    message: str


#: What the firm is told, per message key. ``none``: nothing (our machinery,
#: SMD alerted). ``relay``: the reply relays the sentence after the reason code.
#: The rest are attorney-notes lines, with ``{item}`` filled by code.
FIRM_MESSAGES: dict[str, str] = {
    "none": "",
    "relay": "",
    "phrase_missing": (
        "{item}: left as drafted and marked for you; the firm's standard wording has no sentence for this objection"
    ),
    "exhibit_unresolved": "{item}: the exhibit it names could not be matched to a file, so it is left as drafted",
    # The notes line already used for a response left as filed (``revise/notes_book.REASONS``).
    "revise_item_left": "{item}: left as filed",
    # A statement, never a question (no client loops, 2026-11-23): a change sent in
    # reply to the delivery is made to that draft (``workspace_broker/drafting_route``).
    "prior_draft_routed": (
        "{item}: a draft of these responses is already on the matter, so no new one was made; "
        "changes sent in reply to this email are made to that draft"
    ),
}


def _f(resumable: bool = True) -> Ending:
    """Our machinery: failed, SMD alerted, the firm told nothing."""
    return Ending("smd", ("failed",), resumable, "none")


def _held() -> Ending:
    """The file or the request needs a person: held, final, the reply says why."""
    return Ending("firm", ("held",), False, "relay")


ENDINGS: dict[str, Ending] = {
    # SMD's, never a question relayed to the attorney (no client loops, 2026-11-23):
    # what code can settle it settles (``set_package.py``: "sets of discovery"
    # naming no kind is the standard package); what is left is SMD's to finish.
    "request_incomplete": Ending("smd", ("held",), False, "none"),
    "gate_refused": Ending("smd", ("held", "failed"), False, "relay"),
    "format_check": _f(),
    "record_unreadable": _f(),
    "audit_unsettled": _f(),
    "audit_unrepaired": _f(),
    "notes_unclean": _f(),
    "destination_mismatch": _held(),
    "destination_unauthored": _held(),
    "no_readable_documents": _held(),
    "filing_refused": Ending("smd", ("held", "failed"), False, "relay"),
    "stage_unfinished": _f(),
    "limit": _f(),
    "no_verdict": _f(False),
    "unexpected": _f(),
    "config_missing": _f(),
    "caption_restore_incomplete": _f(False),
    "review_held": _f(),
    "readback_mismatch": _f(False),
    "held_for_smd": _f(),
    "markup_lint": _f(),
    "check_invalid": _f(),
    "length_limit": _f(),
    "revise_base_unproven": _f(),
    "revise_unchecked": _f(),
    "revise_layout_lost": _f(),
    "revise_unchanged": _held(),
    # A propounded set's revision SMD finishes: held, the firm asked nothing (no client loops).
    "revise_scope_unclear": Ending("smd", ("held",), False, "none"),
    "revise_declaration": Ending("smd", ("held",), False, "none"),
    "revise_set_unsupported": Ending("smd", ("held",), False, "none"),
    "firm_base_unfit": _f(),
    "firm_base_lost": _f(),
    # No Word file of the firm's for the class: before any spend; SMD pins or accepts one, then resumes.
    "no_firm_exemplar": _f(),
    "party_unknown": _f(),
    "party_mismatch": _f(),
    "attorney_not_rostered": _held(),
    "roster_unreadable": _f(),
    "served_unknown": _f(),
    "served_other_set": _f(),
    "served_invalid": _f(),
    "served_none": _f(),
    "served_scan": _f(),
    "served_ambiguous": _f(),
    "served_unnumbered": _f(),
    "served_many": _f(),
    "served_prior_draft": _f(),
    "served_amended": _f(),
    "form_incomplete": _f(),
    "form_unconfirmed": _f(),
    "policy_missing": _f(),
    "rule_unplaced": _f(),
    # A served set carrying a firm rule no code applies yet (rules_uncoded.py): the whole job, by hand.
    "rule_uncoded": _f(),
    "request_too_large": _f(),
    "request_door_unopenable": _f(),
    # The firm-rules stage (rulebook/): its item grid refused after a retry; a clause
    # code can make still unmet; the rule store moved twice during the job.
    "rule_unchecked": _f(),
    # Deterministic: the same document, rule read and grid stop the same way again
    # (a removed entry's words still there, two rules at odds, a written phrase not
    # found), so it never resumes; SMD finishes the document by hand.
    "rule_unmet": _f(False),
    "rule_changed": _f(),
    # Filed with the response left as drafted and named in the notes, SMD paged.
    "phrase_missing": Ending("smd", ("delivered",), False, "phrase_missing"),
    "exhibit_unresolved": Ending("smd", ("delivered",), False, "exhibit_unresolved"),
    # Filed, what a firm rule could not confirm named in the notes (rulebook/left_notes.py). ``rule_left``
    # never pages; the four that lead the reason when a fault of ours left the rule do.
    "rule_left": Ending("smd", ("delivered",), False, "none"),
    "rule_unmet_conflict": Ending("smd", ("delivered",), False, "none"),
    "rule_unmet_recheck": Ending("smd", ("delivered",), False, "none"),
    "rule_unchecked_read": Ending("smd", ("delivered",), False, "none"),
    "rule_unchecked_grid": Ending("smd", ("delivered",), False, "none"),
    # A response naming an exhibit that is not delivered is never filed (exhibit_index.missing).
    "exhibit_missing": _f(),
    # The responses filed, the exhibits held (exhibit_stage.py): SMD finishes them, the reply names only what
    # was filed, and the firm is told nothing new without the Captain's wording (review r32, 2026-12-02).
    "exhibit_hold": Ending("smd", ("delivered",), False, "none"),
    # A change the request asks that no standard change writes: the rest filed, this one SMD's.
    "revise_item_left": Ending("smd", ("delivered",), False, "revise_item_left"),
    # The index recompute could not pair the index file with its responses.
    "index_unpaired": _f(),
    # The other side's letter names no request code can verify (meetconfer/).
    "challenge_unread": _f(),
    # A set with a hand-filed draft goes to revision; the reply names the draft.
    "prior_draft_routed": Ending("firm", ("delivered",), False, "prior_draft_routed"),
    # The finisher's rows were accepted and nothing was sent (finisher/flight.py): SMD's, run again.
    "finisher_unfiled": _f(),
    # A version IS on the matter, the delivery is not recorded: never resumed by the lane
    # (drafting_task_resume refuses it), finished only by drafting_job_finish_resume.
    "finisher_partial": _f(False),
    # SMD's, before anything is paid; the firm hears nothing of a store of ours (firm_wording.hold_reason).
    "rule_store_unusable": Ending("smd", ("held",), False, "none"),
    # A person reads the folder on the matter: the upload never sends these names again, so a resume
    # would stop the same way.
    "filing_send_unknown": _f(False),
    "filing_record_predates": _f(False),
    # Our mark in a file the code made: a re-run makes the same file, so not resumable until the code is fixed.
    "internal_mark_in_file": _f(False),
}


def ending(code: str) -> Ending:
    return ENDINGS[code]


#: Delivered endings that put no line in the attorney notes. WHY (review r32,
#: 2026-12-02): a held exhibit set is SMD's to finish, and the firm hears no new
#: sentence without the Captain's wording; every other delivered ending needs one.
#: A firm rule left is named by the firm-rules stage's own per-rule line
#: (``rulebook/left_notes``), never by a table line (rule keeper R1, review F6).
SILENT_DELIVERED = frozenset(
    {
        "exhibit_hold",
        "rule_left",
        "rule_unmet_conflict",
        "rule_unmet_recheck",
        "rule_unchecked_read",
        "rule_unchecked_grid",
    }
)


def problems() -> list[str]:
    """Why the table does not cover ``outcome.REASON_CODES`` exactly, or a row is malformed."""
    out = [f"{c}: no ending" for c in REASON_CODES if c not in ENDINGS]
    out += [f"{c}: not a reason code" for c in ENDINGS if c not in REASON_CODES]
    for c, e in ENDINGS.items():
        if e.owner not in OWNERS or not e.ends or not set(e.ends) <= set(ENDS):
            out.append(f"{c}: owner or ends outside {OWNERS} / {ENDS}")
        if e.message not in FIRM_MESSAGES:
            out.append(f"{c}: message key {e.message!r} not in FIRM_MESSAGES")
        if "delivered" in e.ends and not FIRM_MESSAGES.get(e.message) and c not in SILENT_DELIVERED:
            out.append(f"{c}: a delivered ending needs a notes line")
    return out
