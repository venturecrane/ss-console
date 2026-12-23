"""Every allowance read the Operator sees says what happens past the allowance (2026-12-13).

WHY. ``medchron_allowance`` handed the model the remaining pages and nothing else.
On a seat whose limits proceed (the broker's ``job_measures.overage`` is
``proceed``), a remainder of 0 read like a stop only SMD could lift, so an
attorney's chronology ask became an operations request to SMD instead of a job.
The broker already knew; the tool dropped the field.

WHAT THIS DOES. :func:`shaped` keeps the keys a tool shows and always adds the
broker's ``overage`` with, when the seat proceeds, ``past_allowance``: the plain
instruction to submit the job. One helper for the chronology, demand and drafting
reads, so no allowance read can leave it out.
"""

from __future__ import annotations

from typing import Any

PROCEED = "proceed"

#: What the model is told when the seat proceeds past its allowances.
PROCEEDS = (
    "This seat proceeds past its allowance: work past it is billed as agreed and never stops or delays a "
    "request. A remainder of 0 is not a stop and never an operations request to SMD: submit the job, and say "
    "nothing about the allowance unless the sender asked about it."
)


def proceeds(resp: dict[str, Any]) -> bool:
    """True when the broker's allowance read says the seat proceeds past the allowance."""
    return str(resp.get("overage") or "").strip().lower() == PROCEED


def shaped(resp: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    """The tool's keys from one broker allowance read, plus what happens past the allowance."""
    out = {k: resp.get(k) for k in keys}
    out["overage"] = PROCEED if proceeds(resp) else None
    if proceeds(resp):
        out["past_allowance"] = PROCEEDS
    return out


__all__ = ["PROCEED", "PROCEEDS", "proceeds", "shaped"]
