"""What a drafting job ends with: the coded reason, the two exceptions that
carry it (a hold for the file or the request, a failure for our machinery),
the verdict the lane reads, and the markers the reply lists."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

WALL_SENTENCE = (
    "some documents in the file are held back from drafting by the privilege wall and reached the draft; "
    "the attorney should check them before this is drafted again"
)
#: The lane's markers, left for a person on purpose and listed in the reply.
MARKER_WORDS = ("ATTORNEY", "NOT IN RECORD", "CLIENT")
MARKERS = re.compile(r"\{\{\s*(" + "|".join(MARKER_WORDS) + r")\s*(?::\s*([^{}]*))?\}\}")
#: Every marker a delivered draft carries on purpose: the lane's, and the
#: renderer's ``{{FILL: what | source}}`` (smokeball_connector.docgrammar). A
#: ``{{...}}`` that is none of these is a template field never filled in.
DRAFT_MARKER_WORDS = (*MARKER_WORDS, "FILL")


#: Every reason the runner records starts with a short code and ": " (SMD's
#: request card shows the leading code; DELIVER relays the sentence after it
#: for a held job). Never an exception's own text first: it can start with a
#: document name.
REASON_CODES = (
    "request_incomplete",
    "gate_refused",
    "format_check",
    "record_unreadable",
    "audit_unsettled",
    # A served paper's audit finding survived its repairs (compose.STRICT_CLASSES) and is of a kind that
    # changes what a request asks or states (repair_budget.HOLD_KINDS): failed, nothing filed, SMD alerted.
    "audit_unrepaired",
    # The attorney notes still carry the system's words, a hedge or an empty line after one rewrite (wording.py).
    "notes_unclean",
    "destination_mismatch",
    "destination_unauthored",
    "no_readable_documents",
    "filing_refused",
    "stage_unfinished",
    "limit",
    "no_verdict",
    "unexpected",
    "config_missing",
    "caption_restore_incomplete",
    # The pre-delivery review found a MUST-FIX (review.py): failed, nothing filed, SMD alerted.
    "review_held",
    # The read-back downloaded a filed file and its bytes are not ours (2026-10-13).
    "readback_mismatch",
    # A ledger-path brief stopped before it filed, for SMD to read first (evidence.review_first):
    # nothing filed, no reply; SMD releases it (the held bytes, unchanged) or discards it.
    "held_for_smd",
    # The ledger path (evidence_lane.py): the drafter's markup still hand-types a cite, quote,
    # figure or date after its one scoped repair, or names a fact render cannot fill.
    "markup_lint",
    # The source check's planted controls said the checker did not discriminate (verify/controls_adapter.py).
    "check_invalid",
    # A section over the firm's page limit after its one shortening pass, or pages not measurable (page_limits.py).
    "length_limit",
    # Revise mode (revise/prior.py): no markdown the seat's renderer prints back as the filed brief.
    "revise_base_unproven",
    # Revise mode (revise/core.py): a checklist, an item or an invariant code refused after its one retry.
    "revise_unchecked",
    # Revise mode (revise/layout.py): the revision does not carry the filed brief's layout: failed, nothing filed.
    "revise_layout_lost",
    # Revise mode (revise/run.py): nothing in the brief would change: held, no version filed, the attorney told why.
    "revise_unchanged",
    # A propounded set's revision (revise/propounded_run.py), each held for SMD, nothing filed and the
    # attorney asked nothing (no client loops): the sets or party the email names match no filed set, or a
    # number code cannot read; the count crosses 35 or the declaration's count is not there exactly once;
    # the email asks what is none of define, add or cut (a question, a rewording).
    "revise_scope_unclear",
    "revise_declaration",
    "revise_set_unsupported",
    # A brief in the firm's own file (brief_base.py): the draft has what the base cannot place.
    "firm_base_unfit",
    # A brief in the firm's own file (firmbase): more than its slots differ: failed, nothing filed.
    "firm_base_lost",
    # The class has no Word file of the firm's, pinned or accepted (or, when exemplar_gate lists it,
    # no finished document of the firm's): failed before anything is paid, SMD's, the firm told
    # nothing; never SMD's starter in its place (exemplar_gate.py).
    "no_firm_exemplar",
    # The request serves a set on a name that is none of the matter's parties, or two of them (parties.py):
    # failed before any compose, SMD alerted; never a guess.
    "party_unknown",
    # A set served on one party still defines YOU as another after code bound it (parties.bind): failed.
    "party_mismatch",
    # The matter's responsible attorney is not an attorney on the firm's installed roster
    # (operator_connector_sdk.library.caller.matter_attorney): held, the firm told; never signed for.
    "attorney_not_rostered",
    # The firm's attorney roster is installed and cannot be read: failed, SMD alerted.
    "roster_unreadable",
    # A response job's served sets (served.py), each before anything is paid, failed and
    # resumable, SMD paged with smd-needs.json: no served.json yet, a set type outside the
    # closed list, or a file outside the closed shape.
    "served_unknown",
    "served_other_set",
    "served_invalid",
    # The finder (served_find.py), each failed and resumable before any large spend, SMD paged with
    # smd-needs.json and found-report.json: no served set in the file; only no-text discovery files in a
    # discovery folder; two sets code cannot tell apart, a read value not on the page, or a response it
    # cannot pair; requests that do not number one unbroken run of the count (1 to N, or a later set
    # continuing an earlier one's numbering, 26 to 50); more than the finder reads or its cap;
    # a prior Operator draft of a set still owed (a revision); a request for amended, further or
    # supplemental responses (always SMD's).
    "served_none",
    "served_scan",
    "served_ambiguous",
    "served_unnumbered",
    "served_many",
    "served_prior_draft",
    "served_amended",
    # A served form interrogatory set (forms/), each before anything is paid, failed and resumable,
    # SMD paged with smd-needs.json, the firm told nothing new: the served form lacks one of its
    # eight pages; its boxes are not confirmed (the reads disagree, an addition, an unknown revision);
    # the firm authored no form-response policy; a frozen wording rule the policy places nowhere.
    "form_incomplete",
    "form_unconfirmed",
    "policy_missing",
    "rule_unplaced",
    # A served set carrying a firm rule no code applies yet (rules_uncoded.py, the firm file's
    # rules_without_code): before anything is paid, the WHOLE job failed, SMD finishes it by hand,
    # smd-needs.json with the frozen rules, the firm told nothing new.
    "rule_uncoded",
    # A model request too large for its model, never sent and never billed (request_size.py):
    # failed, resumable, SMD alerted with the stage, size and limit, the firm told nothing.
    "request_too_large",
    # The request's door lock (request_additions.close_door) cannot be opened by the child, e.g. a
    # lock the root daemon made under its umask: failed, resumable, every paid stage kept, SMD alerted.
    "request_door_unopenable",
    # The discovery work (2026-11-23 plan), raised only by code a firm setting switches on: what each
    # one means, who owns it and whether it resumes is in endings.py, the one table of them.
    "rule_unchecked",
    "rule_unmet",
    "rule_changed",
    "phrase_missing",
    "exhibit_unresolved",
    # The firm-rules stage never halts a request over a firm rule (rule keeper R1, 2026-12-04,
    # rulebook/left_notes.py): delivered, what a rule could not confirm named in the attorney notes.
    # ``rule_left``: a rule left and nothing worse, never paging SMD. The other four lead the reason
    # when one of our own faults left the rule: a clause in conflict, a recheck miss (the whole
    # document as given), the rules unread, the grid refused; the hourly triage names each.
    "rule_left",
    "rule_unmet_conflict",
    "rule_unmet_recheck",
    "rule_unchecked_read",
    "rule_unchecked_grid",
    # A first draft still names an exhibit that will not be delivered (no document left in it, or
    # not in the firm's table) after its repairs: nothing is filed; SMD finishes the set by hand.
    "exhibit_missing",
    # The exhibit PDFs could not be completed (exhibit_stage.py): the responses are filed
    # without exhibits and without an index claiming them; SMD finishes the exhibits.
    "exhibit_hold",
    # A change request some of whose changes no standard change writes (revise/book_run.py): the
    # rest filed, delivered, each left change named for SMD by response number and why.
    "revise_item_left",
    "index_unpaired",
    "challenge_unread",
    "prior_draft_routed",
    # The finisher (drafting/finisher/flight.py). ``finisher_unfiled``: its accepted rows were not
    # filed and NOTHING was sent (the file moved, or the filing stopped before a send); run it again
    # or finish by hand. ``finisher_partial``: a new version IS on the matter and the delivery is not
    # recorded; only drafting_job_finish_resume finishes it, never the finisher or the lane again.
    "finisher_unfiled",
    "finisher_partial",
    # The firm's installed wording rules cannot be trusted (``firm_wording.hold_reason``): held before
    # anything is paid, SMD's. Before 2026-12-04 it was not listed, so the run wrote ``unexpected: ...``.
    "rule_store_unusable",
    # The upload stage's own exits other than filed, refused and short (``stages/upload.EXITS``): a send
    # whose outcome is unknown, and a filing record older than the ``sent`` flag. Failed, SMD alerted, a
    # person reads the folder on the matter; a re-run resolves neither. Before 2026-12-04 both read
    # "the read-back is short".
    "filing_send_unknown",
    "filing_record_predates",
    # A Word file about to be filed still carries a mark of ours code cannot scrub (``jobs/filing.py``
    # EXIT_MARKED, ``records_contract.file_marks``): nothing was filed; failed, SMD alerted, a defect in the
    # code that made the file.
    "internal_mark_in_file",
)
REASON = re.compile(r"^(" + "|".join(REASON_CODES) + r"): ")


class DraftingHold(RuntimeError):
    """The file or the request needs a person: held, final, the firm is told."""


class DraftingError(RuntimeError):
    """Our machinery could not finish a stage: ``failed``, resumable."""


class DraftingFailed(RuntimeError):
    """Our machinery: failed, resumable, no client message, SMD alerted."""


_WHERE = re.compile(
    r"(?im)^\W*((?:FORM INTERROGATORY|SPECIAL INTERROGATORY|REQUEST FOR ADMISSION|REQUEST FOR PRODUCTION"
    r"(?: OF DOCUMENTS)?)\s+NO\.?\s*\d+(?:\.\d+)?"
    r"|#{1,6}\s+[^\n]+)"
)


def markers_located(md: str) -> list[dict[str, str]]:
    """``markers`` with where each sits: the request label or the heading
    above it (2026-10-14: notes lines like "signature" or "compound under
    section 2030.060(f)?" named no document or request)."""
    seen, out = set(), []
    for m in MARKERS.finditer(md):
        prev = [w for w in _WHERE.finditer(md, 0, m.start())]
        where = " ".join(prev[-1].group(1).lstrip("#").split()).strip("*`: ") if prev else ""
        item = (m.group(1), " ".join((m.group(2) or "").split()), where)
        if item not in seen:
            seen.add(item)
            out.append({"kind": item[0], "text": item[1], "where": where})
    return out


_FILL = re.compile(r"\{\{\s*FILL\s*:\s*([^{}]*?)\s*\}\}")


def fills_located(md: str) -> list[dict[str, str]]:
    """The FILL slots a served paper's own body still carries (an at-service
    slot the person serving completes, the production date), with where each
    sits: listed for the attorney, since the paper cannot be served without
    them (2026-10-14: a production date was missing from the list)."""
    out, seen = [], set()
    for m in _FILL.finditer(md):
        what = re.sub(r"\s*\|\s*at service\s*$", "", m.group(1)).strip()
        prev = list(_WHERE.finditer(md, 0, m.start()))
        where = " ".join(prev[-1].group(1).lstrip("#").split()).strip("*`: ") if prev else ""
        if (what, where) not in seen:
            seen.add((what, where))
            out.append({"kind": "FILL", "text": what, "where": where})
    return out


def markers(md: str) -> list[dict[str, str]]:
    seen, out = set(), []
    for m in MARKERS.finditer(md):
        item = (m.group(1), " ".join((m.group(2) or "").split()))
        if item not in seen:
            seen.add(item)
            out.append({"kind": item[0], "text": item[1]})
    return out


@dataclass
class Verdict:
    outcome: str
    stage: str | None = None
    reason: str | None = None
    dollars: float = 0.0
    documents: int = 0
    pages: int = 0
    document_class: str | None = None
    folder_id: str | None = None
    files: list[dict[str, Any]] = field(default_factory=list)
    caption_discrepancies: list[dict[str, str]] = field(default_factory=list)
    #: Matter-record fields the job corrected from the court's own paper.
    caption_corrections: list[dict[str, str]] = field(default_factory=list)
    #: A correction that could not be fully put back: SMD's alarm.
    caption_restore_incomplete: list[str] = field(default_factory=list)
    markers: list[dict[str, str]] = field(default_factory=list)
    #: The daemon's proof block (``proof.gate``), on a delivered verdict only.
    proof: dict[str, Any] | None = None
    #: This filing is a held ledger brief SMD released (``evidence_lane``):
    #: the lane counts it toward ``evidence.review_first``.
    smd_released: bool = False
    #: The class the release counts toward: "" for a ledger brief, else the set type (``forms/lane_hook``).
    smd_released_class: str = ""
    #: A response job's served sets, each filed (with its document's name) or
    #: being prepared by us (``served.outcomes``); on a delivered verdict only.
    served_sets: list[dict[str, Any]] = field(default_factory=list)

    def to_list(self) -> list[dict[str, Any]]:
        d = {
            k: v
            for k, v in self.__dict__.items()
            if not (k == "proof" and v is None) and not (k == "served_sets" and not v)
        }
        return [{**d, "unit": "drafting", "kind": "drafting"}]
