"""Counts only: how the 2026-12-03 trial-kind change re-reads saved calendars.

Before it, ``courtdates.kind`` read any entry with "trial" anywhere in it as
the trial, and "Pretrial Conference", "PTC", "TRC" and "FSC" as no court date;
now the pretrial conference is its own kind, "pretrial".
Given a directory holding saved ``calendar.json`` files (``{matter id:
[entries]}``, searched recursively), this prints, for every entry whose
subject names trial or one of those spellings, how many read as each old kind
against each new kind. The old kind is a frozen copy of the rules as they were
(``OLD_RULES``; the gates before them did not change). It prints no subject,
matter id or date, so its output is safe to paste anywhere.

    cd operator/runners/jobs && PYTHONPATH=. python tests/tools/trial_kind_census.py <directory>
"""

# pyright: reportPrivateUsage=false

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from jobs.litigation import courtdates as cd

#: The subjects the change can touch.
_NAMES = re.compile(r"trial|\b(PTC|TRC|FSC)\b|final\s+status|readiness\s+conf", re.I)

#: ``courtdates._RULES`` as it stood on main before the change, word for word.
OLD_RULES = (
    ("hearing", re.compile(r"trial\s+setting|\bTSC\b|issue\s+conf", re.I)),
    ("msc", re.compile(r"\bMSC\b|mandatory\s+settlement|settlement\s+conf", re.I)),
    ("cmc", re.compile(r"\bCMC\b|case\s+management", re.I)),
    ("hearing", re.compile(cd._HEARING_WORD.pattern + cd._HEARD + r"|arbitration", re.I)),
    ("trial", re.compile(r"\btrial\b", re.I)),
    ("mediation", re.compile(r"mediat", re.I)),
)
#: The reminder rule as it stood (the change added "trial continued" to it).
OLD_SKIP = re.compile(cd._SKIP.pattern.split(r"|\btrial\s+(is")[0], re.I)


def old_kind(e: dict[str, Any]) -> str | None:
    """``courtdates.kind`` as it stood on main before the change."""
    subj = str(e.get("subject") or "").strip()
    if e.get("isDeleted") or not subj or OLD_SKIP.search(subj) or cd._instruction(subj, cd._BEFORE):
        return None
    if cd._CUTOFF.search(subj):
        return "discovery_cutoff"
    if cd._EXPERT.search(subj) and not cd._EXPERT_NOT.search(subj):
        return "expert_exchange"
    if cd._instruction(subj):
        return None
    if e.get("allDay") and cd._ltb(e) and not cd._LTB_EVENT.search(subj):
        return None
    return next((k for k, rx in OLD_RULES if rx.search(subj)), None)


def census(root: Path) -> tuple[Counter[tuple[str, str]], int, int]:
    """``(counts by (old kind, new kind), files read, matters read)``."""
    counts: Counter[tuple[str, str]] = Counter()
    files = matters = 0
    for path in sorted(root.rglob(cd.CALENDAR_NAME)):
        try:
            cal = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(cal, dict):
            continue
        files += 1
        for rows in cal.values():
            matters += 1
            for e in rows if isinstance(rows, list) else []:
                if isinstance(e, dict) and _NAMES.search(str(e.get("subject") or "")):
                    counts[(old_kind(e) or "none", cd.kind(e) or "none")] += 1
    return counts, files, matters


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not Path(argv[0]).is_dir():
        print((__doc__ or "").strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    counts, files, matters = census(Path(argv[0]))
    print(f"calendar files {files}, matters {matters}, entries naming trial {sum(counts.values())}")
    print(f"{'old kind':<18}{'new kind':<18}{'entries':>8}  changed")
    for (old, new), n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"{old:<18}{new:<18}{n:>8}  {'yes' if old != new else ''}")
    print(f"changed {sum(n for (o, w), n in counts.items() if o != w)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
