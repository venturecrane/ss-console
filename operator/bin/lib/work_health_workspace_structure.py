"""Each client ops workspace's rows held by the check on the firm's own structure, read by the hourly triage in the
same listing as its hand-work tasks (work_health_workspace_tasks.py, work-health.py --machines; 2026-12-21).

The check holds a drafted paper's sections and tables to the firm's base and finished examples of its kind
(operator/document_deliverables/support/result_structure.py, packs/law_ca/documents/structure.py). A row whose last check
refused it by one of those codes is not filed. The workspace's own checkout prints, with no seat call:

* ``STRUCTURE <row> <code>``: one line for each structure code an open row's last check refused it by;
* ``STRUCTURE <row> passed_over``: a row filed in the last two days although its check before filing found a structure
  difference: refused twice unchanged, it passed the third time (result_structure.passed_over), so a person looks at
  the filed paper once; an item at once, kind :data:`PASSED_KIND`, NEW once and "still open" while listed;
* ``STOCKGAP <row> <slot>``: a row, open or filed in the last two days, whose last check compared a drafted paper
  with nothing because its own slot of the firm's Document Library holds no form and no finished example
  (``no_firm_example_of_this_kind``, document_deliverables/support/paper_slot.py, 2026-12-22): an item at once, kind
  :data:`GAP_KIND`, NEW once and "still open" while listed, so the library is stocked with that kind;
* ``STRUCTURELISTED`` last, only when it ran.

Ids and codes only; no paper's words are printed. Each row is an item once it has been seen held past
:data:`HELD_AFTER` (a lead fixing its paper clears it inside that time), with a stable key per row, NEW once and
"still open" after, until its check passes or it is delivered. The first hour a row was seen held is kept in the
triage's cache beside the listing, so a stopped Machine's last listing keeps it flagged.

A listing without ``STRUCTURELISTED`` (an older checkout, no jobs venv, a cut-off call) is the gap "rows held on
the firm's structure not checked", never clean.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Optional

from bin.lib import work_health as wh

KIND = "draft_held_on_firm_structure"
PASSED_KIND = "draft_filed_past_firm_structure"
#: The code ``held`` prints for a row filed past a structure refusal (result_structure_replay.PASSED_WORD).
PASSED = "passed_over"
GAP_KIND = "firm_library_has_no_example_of_kind"
RANK = 23
HELD_AFTER = timedelta(hours=2)
GAP = "rows held on the firm's structure not checked: the listing did not run."
#: The listing, from the workspace's checkout and jobs venv, as the voice listing runs. ``held`` prints its own
#: ``STRUCTURELISTED`` last: a run that stops early prints none.
COMMAND = (
    'r="$HOME/dev/ss-console/operator"; py="$r/runners/tasks/.venv/bin/python"; [ -x "$py" ] && '
    '(cd "$r" && PYTHONPATH="$r:$r/runners/jobs" "$py" -m document_deliverables.support.result_structure held '
    '"$HOME/workrunner" 2>/dev/null); '
)
_LINE = re.compile(r"^STRUCTURE ([0-9A-Za-z_.-]{1,80}) ([a-z0-9_]{1,80})$")
_GAP = re.compile(r"^STOCKGAP ([0-9A-Za-z_.-]{1,80}) ([0-9A-Za-z_.-]{1,80})$")


def parse(text: str) -> Optional[dict[str, list[str]]]:
    """{row: [codes]} from the listing, or None when it did not run (no ``STRUCTURELISTED``)."""
    lines = [ln.strip() for ln in text.strip().splitlines()]
    if "STRUCTURELISTED" not in lines:
        return None
    out: dict[str, list[str]] = {}
    for line in lines:
        m = _LINE.match(line)
        if m:
            out.setdefault(m.group(1), []).append(m.group(2))
    return {row: sorted(set(codes)) for row, codes in out.items()}


def stock_gaps(text: str) -> dict[str, list[str]]:
    """{row: [slots]} of the ``STOCKGAP`` lines, {} when the listing did not run."""
    lines = [ln.strip() for ln in text.strip().splitlines()]
    out: dict[str, list[str]] = {}
    for m in (_GAP.match(line) for line in lines if "STRUCTURELISTED" in lines):
        if m:
            out.setdefault(m.group(1), []).append(m.group(2))
    return {row: sorted(set(slots)) for row, slots in out.items()}


def seen(last: Optional[dict[str, Any]], held: Optional[dict[str, list[str]]], now: datetime) -> dict[str, str]:
    """When each row now held was first seen held: kept from the last reading, this hour for a new one."""
    before = (last or {}).get("structure_seen") or {}
    return {row: str(before.get(row) or now.isoformat()) for row in held or {}}


def _when(value: Any, default: datetime) -> datetime:
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return default


def items(ws: dict[str, str], reading: dict[str, Any], now: datetime) -> list[wh.Item]:
    """An item for each row of the listing held on the firm's structure past :data:`HELD_AFTER`."""
    out = [_gap(ws, row, slot, now) for row, slots in sorted((reading.get("stock_gaps") or {}).items())
           for slot in slots]  # fmt: skip
    first = reading.get("structure_seen") or {}
    for row, codes in sorted((reading.get("structure") or {}).items()):
        since = _when(first.get(row), now)
        if PASSED in codes:
            out.append(_passed(ws, row, since))
            continue
        if now - since < HELD_AFTER:
            continue
        hours = int((now - since).total_seconds() // 3600)
        what = (
            f"MISS: row {row} on the ops workspace {ws['app']} has been held {hours} hours by the check: its draft "
            f"departs from the sections or tables of the firm's own papers of its kind ({', '.join(codes)}), so "
            "nothing is filed."
        )
        todo = (
            f"Open that row (ops {ws['slug']}): fix the paper to match the firm's base and examples, or declare a "
            "departure the firm asked for in its own words (finisher.md, \"Sections and tables held to the firm's "
            'form"), then run the check again.'
        )
        held = wh.item(ws["seat"], KIND, f"{ws['app']}:{row}", since, what, todo)
        held.rank = RANK  # beside a held job: a document nobody has filed
        out.append(held)
    return out


def _gap(ws: dict[str, str], row: str, slot: str, now: datetime) -> wh.Item:
    what = (
        f"MISS: row {row} on the ops workspace {ws['app']} drafted a paper of the kind {slot}, and the firm's Document "
        "Library holds no form and no finished example of that kind, so it was compared with nothing."
    )
    todo = (
        f"Stock the library's {slot} slot from the firm's own filed papers of that kind (ops {ws['slug']}), then "
        "compare that row's paper with them."
    )
    gap = wh.item(ws["seat"], GAP_KIND, f"{ws['app']}:{row}:{slot}", now, what, todo)
    gap.rank = RANK
    return gap


def _passed(ws: dict[str, str], row: str, since: datetime) -> wh.Item:
    what = (
        f"MISS: row {row} on the ops workspace {ws['app']} was filed although its draft departs from the sections or "
        "tables of the firm's own papers of its kind: refused twice unchanged, the check passed it the third time."
    )
    todo = (
        f"Open that row's filed paper (ops {ws['slug']}) and compare it with the firm's base and examples of its kind: "
        "if it is wrong, fix the paper and file a new version; if it is right, the comparison is the fault."
    )
    filed = wh.item(ws["seat"], PASSED_KIND, f"{ws['app']}:{row}:{PASSED}", since, what, todo)
    filed.rank = RANK
    return filed


__all__ = [
    "COMMAND",
    "GAP",
    "GAP_KIND",
    "HELD_AFTER",
    "KIND",
    "PASSED",
    "PASSED_KIND",
    "items",
    "parse",
    "seen",
    "stock_gaps",
]
