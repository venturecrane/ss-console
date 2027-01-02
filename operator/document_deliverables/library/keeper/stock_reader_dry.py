"""``stock_keeper reader-dry``: the reader's first fill counted from what the keeper holds, with no seat or model
call (stock_reader.py, stock_sample.py; 2026-12-22). One line per stage, and with ``--why`` each exclusion's count
before them and after them how often the firm starts a new kind of name."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from document_deliverables.library.keeper import library_find as F
from document_deliverables.library.keeper import stock_keeper_state as S
from document_deliverables.library.keeper import stock_reader as R
from document_deliverables.library.keeper import stock_reader_answer as V
from document_deliverables.library.keeper import stock_sample as Z


def _totals(label: str, picks: list[dict[str, Any]], extra: str, per: int) -> str:
    return (f"STOCKREADER dry {label} files {len(picks)} extract_bytes_max {len(picks) * F.EXTRACT_MAX_BYTES} "
            f"passes {-(-len(picks) // per)} per_pass {per} {extra}")  # fmt: skip


def dry(workrunner: Path, stages: bool = False, months: int = R.RECENT_MONTHS, per: int = Z.PASS_MAX) -> str:
    """The FIRST FILL as this design would read it, counted from what the keeper holds: no seat or model call.
    One line per stage (stage 2 from the kinds counted so far: none before stage 1 has run), over the files saved
    within ``months``. ``stages``: a line of counts before them, one per step (the date limit's ``too_old`` and
    ``undated`` among them), and after them stock_sample.newness, over every candidate whatever its date."""
    keeper, now = S.home(workrunner), time.time()
    st = R.state(keeper, now)
    if st is None:
        return "STOCKREADER dry state_unreadable"
    counts: dict[str, int] = {}
    rows, why = F.candidates(keeper, set(S.read_json(keeper / F.KEPT, {})), None, limit=10**6, counts=counts)
    if why:
        return f"STOCKREADER dry {why}"
    every, rows = rows, Z.recent(rows, months, now, counts)
    sample = Z.Sample(rows, st.get("judged") or {})
    count, owners, no_example = sample.count_plan(), Z.owners(keeper, rows), V.excluded(st.get("no_example") or {})
    fill = sample.fill_plan(owners, Z.held_by_attorney(keeper), no_example)
    kinds = {sample.kind_of(s) for s in sample.common} - {"", Z.MIXED, *no_example}
    groups = {(sample.kind_of(sample.sig[str(r["id"])]), str(r.get("ownerId") or "")) for r in fill}
    who = {owners.get(str(r.get("ownerId") or ""), str(r.get("ownerId") or "")) for r in rows}
    rare = sum(1 for r in count if not sample.is_common(str(r["id"])))
    lines = [_totals("count", count, f"signatures {len(sample.common)} rare {rare}", per),
             _totals("fill", fill, f"kinds {len(kinds)} owners {len(who)} groups {len(groups)} "
                     f"bound {len(kinds) * len(who) * Z.FILL_MAX}", per)]  # fmt: skip
    if not stages:
        return "\n".join(lines)
    shown = " ".join(f"{k} {v}" for k, v in counts.items())
    rare_files = sum(1 for r in rows if not sample.is_common(str(r["id"])))
    mixed = sum(1 for s in sample.common if sample.kind_of(s) == Z.MIXED)
    matters = len({str(r.get("matter_id")) for r in rows})
    head = (f"STOCKREADER stages {shown} months {months} matters {matters} signatures_common {len(sample.common)} "
            f"rare_files {rare_files} mixed {mixed}")  # fmt: skip
    return "\n".join([head, *lines, Z.newness(Z.Sample(every, {}), now)])


__all__ = ["dry"]
