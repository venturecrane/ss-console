"""Which of a request's lasting rules never reached the seat, for SMD's hourly list.

The seat keeps a rule by one route (``workspace_broker/rule_record_stated.py``), which tells SMD itself of one it took
and could not keep. One it never took is known only on the workspace: the Document Deliverables System leaves
``preferences-dropped.json`` in the row's home (``document_deliverables/finish.py``), ``[{"answer", "code"}]``, a place and a code and
never a sentence. The hourly triage (``bin/lib/work_health_workspace_preferences.py``) runs, on the workspace,

    python -m document_deliverables.support.result_preferences listed ~/workrunner

which prints ``PREFERENCE <epoch> <row> <code>`` for each, ``unreadable`` for a record that cannot be read (never taken
for a clean one), and ``PREFERENCESLISTED`` last.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

DROPPED = "preferences-dropped.json"
NOT_KEPT, UNREADABLE = "not_kept", "unreadable"
_ROW = re.compile(r"^[0-9A-Za-z_.-]{1,80}$")


def _listed_row(row: Path) -> list[str]:
    path, at = row / DROPPED, int(time.time())  # a record whose time cannot be read is listed as of now, never as old
    try:
        at = int(path.stat().st_mtime)
        got = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        got = None
    if not isinstance(got, list):
        return [f"PREFERENCE {at} {row.name} {UNREADABLE}"]
    return [f"PREFERENCE {at} {row.name} {NOT_KEPT}" for e in got if isinstance(e, dict) and e.get("code") == NOT_KEPT]


def listed(workrunner: Path) -> list[str]:
    """Every row home's ``PREFERENCE`` lines, then ``PREFERENCESLISTED``."""
    rows = sorted(p for p in workrunner.iterdir() if p.is_dir() and _ROW.match(p.name)) if workrunner.is_dir() else []
    return [line for row in rows for line in _listed_row(row)] + ["PREFERENCESLISTED"]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] != "listed":
        print("usage: result_preferences listed <workrunner>", file=sys.stderr)
        return 2
    print("\n".join(listed(Path(args[1]).expanduser())))
    return 0


__all__ = ["DROPPED", "NOT_KEPT", "UNREADABLE", "listed", "main"]


if __name__ == "__main__":
    sys.exit(main())
