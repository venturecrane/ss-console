"""The demand job's verdict and the exceptions that decide it.

Split from ``run.py`` at the module-size ceiling (2026-10-13, when the
verdict gained its ``proof`` block); ``run.py`` re-exports every name, so
``from jobs.demand.run import DemandHold`` keeps working.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: The code each demand reason opens with (``<code>: <sentence>``, the grammar
#: every lane's reasons share, ``run_record.code_of``). The code is for SMD's
#: ledger and the miss collector (``operator/contracts/miss-signatures.yaml``
#: lists each one, and a test there reads this tuple); the sentence after it is
#: unchanged, and no reason ever reaches the firm (``demand_lane._compose_wake``
#: carries only the stage). 2026-12-02: the plain-sentence reasons each read as
#: a new cause, so every one now leads with a code.
FACTS_UNREAD = "facts_unread"
MATTER_MISMATCH = "matter_mismatch"
FILE_TO_UNAUTHORED = "file_to_unauthored"
DESTINATION_MISMATCH = "destination_mismatch"
RE_BLOCK_MISMATCH = "re_block_mismatch"
FORMAT_REFUSED = "format_refused"
GATE_REFUSED = "gate_refused"
GATE_QUOTES_LEFT = "gate_quotes_left"
WALL_HELD = "wall_held"
DEMAND_KIND_UNCLEAR = "demand_kind_unclear"
NO_FORMAT_FOR_KIND = "no_format_for_kind"
NOT_AN_ATTORNEY = "not_an_attorney"
NO_SIGNATURE = "no_signature"
FIGURE_UNCLEAR = "figure_unclear"
ROSTER_UNREADABLE = "roster_unreadable"
LIBRARY_UNAVAILABLE = "library_unavailable"
#: The firm's Document Library holds no finished demand of this variant to take
#: the letter's format from (``library_pick.pick_example``): held before any spend.
EXAMPLE_NEEDED = "example_needed"
BATCH_PENDING = "batch_pending"
FILING_REFUSED = "filing_refused"
STAGE_UNFINISHED = "stage_unfinished"
#: The upload stage itself ended neither filed nor refused (``deliver.file_to_matter``
#: exit other than 0 or 1). Its own code, apart from the read-back that came
#: short after a filing (``stage_unfinished``): one cause, one signature.
UPLOAD_UNFINISHED = "upload_unfinished"
#: A Word file still carries a mark of ours code cannot scrub (``filing.EXIT_MARKED``): nothing was filed.
INTERNAL_MARK_IN_FILE = "internal_mark_in_file"
#: The catch-all: ``crashed: <ExceptionClass>: <message>``.
CRASHED = "crashed"
REASON_CODES = (
    FACTS_UNREAD,
    MATTER_MISMATCH,
    FILE_TO_UNAUTHORED,
    DESTINATION_MISMATCH,
    RE_BLOCK_MISMATCH,
    FORMAT_REFUSED,
    GATE_REFUSED,
    GATE_QUOTES_LEFT,
    WALL_HELD,
    DEMAND_KIND_UNCLEAR,
    NO_FORMAT_FOR_KIND,
    NOT_AN_ATTORNEY,
    NO_SIGNATURE,
    FIGURE_UNCLEAR,
    ROSTER_UNREADABLE,
    LIBRARY_UNAVAILABLE,
    EXAMPLE_NEEDED,
    BATCH_PENDING,
    FILING_REFUSED,
    STAGE_UNFINISHED,
    UPLOAD_UNFINISHED,
    INTERNAL_MARK_IN_FILE,
    CRASHED,
    # coded before 2026-12-02
    "final_pass_unsettled",
    "review_unfinished",
    "review_held",
    "readback_mismatch",
    "demand_allowance_per_cycle",
    "no_verdict",
)


def coded(code: str, sentence: str) -> str:
    """A reason: its code, then the sentence unchanged."""
    return f"{code}: {sentence}"


class GateQuotesLeft(RuntimeError):
    """Quote findings left after the deterministic repair: recorded failed, so a
    resume re-runs only repair and gate (the paid stages are on disk)."""


class DemandHold(RuntimeError):
    """Something about the FILE or the REQUEST that a person at the firm must
    decide (premise, variant, an unmapped attorney, a letter that contradicts
    the matter record, privileged text the wall caught): ``held``, final, and
    the firm is told. Nothing is filed."""


class DemandFailed(RuntimeError):
    """Something about OUR machinery (a read that did not complete, a draft
    the audit loop could not clean, a gate or format refusal of our own
    output): ``failed``, resumable, no client message, SMD
    alerted (ss#3085). A held job cannot resume, so a machinery fault must
    never hold."""


@dataclass
class Verdict:
    outcome: str
    stage: str | None = None
    reason: str | None = None
    dollars: float = 0.0
    documents: int = 0
    pages: int = 0
    folder_id: str | None = None
    files: list[dict[str, Any]] = field(default_factory=list)
    coverage_report: bool = False
    notes: list[str] = field(default_factory=list)
    #: The daemon's proof block (``proof.gate``), on a delivered verdict only.
    proof: dict[str, Any] | None = None
    #: A review hold's must-fix findings, each with its code (``review.held_findings``):
    #: the broker writes them onto the job's audit row, so the reason stays one line.
    findings: list[dict[str, str]] = field(default_factory=list)

    def to_list(self) -> list[dict[str, Any]]:
        d = dict(self.__dict__)
        if d.get("proof") is None:
            d.pop("proof", None)
        if not d.get("findings"):
            d.pop("findings", None)
        d["unit"] = "demand"
        d["kind"] = "demand"
        return [d]


__all__ = ["CRASHED", "REASON_CODES", "DemandFailed", "DemandHold", "GateQuotesLeft", "Verdict", "coded"]
