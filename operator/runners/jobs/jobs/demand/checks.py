"""Two checks the demand run makes outside its paid stages (split from
``run.py`` to keep it under the module-size ceiling, 2026-12-02): the
matter read and filed to is the one asked for, and the gap audit's list of
every document the wall held out."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import facts as facts_mod
from . import firm_text
from . import outcome as oc
from .outcome import DemandHold


def destination(seat: Any, job: Any, firm: Any) -> None:
    """The matter read is the matter asked for, and the matter filed to is
    either it or an authored rehearsal matter, each by number read by id."""
    if facts_mod.matter_number(seat, job.matter_id) != job.matter_number:
        raise DemandHold(
            oc.coded(
                oc.MATTER_MISMATCH,
                f"the matter id does not carry matter number {job.matter_number}; nothing was read or filed",
            )
        )
    if job.file_to_id == job.matter_id:
        return
    if job.file_to_number not in set(firm.get("delivery", "rehearsal_matters")):
        raise DemandHold(
            oc.coded(
                oc.FILE_TO_UNAUTHORED,
                f"the job files to matter {job.file_to_number}, which is neither the matter it reads "
                "nor an authored rehearsal matter; refused",
            )
        )
    if facts_mod.matter_number(seat, job.file_to_id) != job.file_to_number:
        raise DemandHold(
            oc.coded(
                oc.DESTINATION_MISMATCH,
                f"the filing destination's id does not carry matter number {job.file_to_number}; refused",
            )
        )


def walled(data: Path) -> list[dict[str, Any]]:
    p = data / "walled.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []


def wall_section(data: Path) -> str:
    """Code-authored, so over-walling is visible: every document the wall
    held out, by name and reason. The attorney can clear any of them."""
    rows = walled(data)
    head = "\n\n" + firm_text.WALL_HEAD.format(count=len(rows)) + "\n\n"
    if not rows:
        return head + firm_text.WALL_NONE + "\n"
    lines = [firm_text.WALL_TABLE_HEAD, "|---|---|"]
    lines += [f"| {str(w['name']).replace('|', '/')} | {w['reason']} |" for w in rows]
    return head + firm_text.WALL_LEAD + "\n\n" + "\n".join(lines) + "\n"
