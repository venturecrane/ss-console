"""Counts only: how the trial-kind rule (2026-12-03) re-reads saved calendars.

``courtdates.kind`` once read any entry containing "trial" as the trial, and
"Pretrial Conference", "PTC", "TRC" and "FSC" as no court date. Given a
directory holding saved ``calendar.json`` files (``{matter id: [entries]}``,
searched recursively), this prints, for every entry whose subject names trial
or one of those spellings, how many read as each old kind against each new
kind. It prints no subject, matter id or date: it is safe to run in a client
workspace and paste the output anywhere.

    python -m jobs.litigation.trial_kind_census <directory>
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

from . import courtdates as cd

#: The subjects the change can touch.
_NAMES = re.compile(r"trial|\b(PTC|TRC|FSC)\b|final\s+status|readiness\s+conf", re.I)
#: The rules as they were: no trial-not-event hearing rule.
_OLD_RULES: cd.Rules = tuple(r for r in cd._RULES if r[1].pattern != cd._TRIAL_NOT_EVENT)  # pyright: ignore[reportPrivateUsage]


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
                    counts[(cd.kind(e, _OLD_RULES) or "none", cd.kind(e) or "none")] += 1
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
