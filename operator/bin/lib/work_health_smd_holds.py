"""Holds SMD asked for: waiting on SMD, never a failure (``work_health``).

A chronology redo held before it files (``runners/jobs/jobs/medchron/redo_hold.py``,
``redo_form --hold-before-file``) is work SMD finishes, not a job that broke.
"""

from __future__ import annotations

from typing import Optional

#: (lane, reason code) -> (what the line says after the job's name, the next step).
WAITING_ON_SMD: dict[tuple[str, str], tuple[str, str]] = {
    ("medchron", "redo_held_for_smd"): (
        "is rendered and reviewed and waiting on SMD to add to it before it files; the firm was told nothing",
        "Add what SMD adds to the redo's document, then release it: python -m jobs.medchron.redo_release "
        "<job id> --docx <the merged document> --by <who> --why <why> (no --docx files the job's own).",
    ),
}


def said(lane: str, state: str, reason: Optional[str]) -> Optional[tuple[str, str]]:
    """The waiting line and next step for a held job SMD asked for, else None."""
    return WAITING_ON_SMD.get((lane, reason or "")) if state == "HELD" else None
