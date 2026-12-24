"""``python -m bench prune --out ~/bench --rows ~/workrunner [--rows ~/workrunner/control/homes] [--dry]``: a saved case
does not outlive the row it was saved from.

A case goes when the row home it was saved from (``source_home`` in its case.json) is gone from a folder of rows given
here. Nothing else is touched. One that cannot be told is kept and said, and the command ends 1, so that it is seen:
its folder of rows was not given or is not there now (a volume not mounted would otherwise read as every row gone),
its case.json cannot be read, or it says no source.

    PRUNED <case>            or, with --dry, WOULD_PRUNE <case>
    KEPT <case> <why>

It prints case ids and codes only.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

from bench.case import CASE_ID, HOME
from bench.save import Quiet, row_code
from bench.saved_row import CONTROL, read

GONE = ""


def _told(folder: Path) -> str:
    return folder.name if CASE_ID.fullmatch(folder.name) else row_code(f"/{folder.name}")


def _why_kept(folder: Path, roots: Sequence[Path]) -> str | None:
    """None: its row is there still. :data:`GONE`: it is not. Else why that cannot be told."""
    raw = read(folder / "case.json")
    if not isinstance(raw, dict):
        return "unreadable"
    source = raw.get("source_home")
    if source is None and raw.get("row") and Path(str(raw["row"])).name == raw["row"]:
        return _by_its_row(raw["row"], str(raw.get("route")), roots)
    if not isinstance(source, str) or not Path(source).is_absolute():
        return "names_no_source"
    home = Path(source)
    if home.exists() or home.is_symlink():
        return None
    if home.parent not in roots:
        return "its_rows_were_not_given"
    return GONE if home.parent.is_dir() else "its_rows_are_not_there"


def _by_its_row(row: str, route: str, roots: Sequence[Path]) -> str | None:
    """As :func:`_why_kept`, for a case saved before 2026-12-23, which names its row and not where that was."""
    of_route = [r for r in roots if (r.name == "homes") == (route == CONTROL)]
    if not of_route:
        return "its_rows_were_not_given"
    if any((r / row).exists() or (r / row).is_symlink() for r in of_route):
        return None
    return GONE if all(r.is_dir() for r in of_route) else "its_rows_are_not_there"


def prune(out: Path, rows: Sequence[Path], dry: bool = False) -> tuple[list[str], bool]:
    """What it says, and whether every case could be told."""
    roots, lines, sure = [r.resolve() for r in rows], [], True
    for folder in sorted(out.iterdir()) if out.is_dir() else []:
        if folder.is_symlink() or not (folder / "case.json").is_file() or not (folder / HOME).is_dir():
            continue  # no case saved from a row
        why = _why_kept(folder, roots)
        if why == GONE and not dry:
            try:
                shutil.rmtree(folder)
            except OSError:
                why = "not_deleted"
        if why == GONE:
            lines.append(f"{'WOULD_PRUNE' if dry else 'PRUNED'} {_told(folder)}")
        elif why:
            sure = False
            lines.append(f"KEPT {_told(folder)} {why}")
    return lines, sure


def main(argv: Sequence[str] | None = None) -> int:
    parser: argparse.ArgumentParser = Quiet(prog="bench prune")
    parser.add_argument("verb", choices=["prune"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rows", type=Path, action="append", required=True)
    parser.add_argument("--dry", action="store_true")
    args = parser.parse_args(argv)
    lines, sure = prune(args.out, args.rows, args.dry)
    for line in lines:
        print(line)
    return 0 if sure else 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["main", "prune"]
