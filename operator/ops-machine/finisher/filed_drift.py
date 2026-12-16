"""What the attorneys changed in what we filed: each document this workspace filed since the weekly notes pass last
ran, laid out beside the copy live on its matter now, for that pass's agent to compare (finisher/notes-brief.md
"Weekly upkeep"). Reads only. The firm editing our document and never writing is the strongest signal of what the
next one should be, and nothing else sees it.

    python filed_drift.py <out dir> --since <epoch seconds> --seat-app hermes-<slug> --repo <checkout>
        [--home ~/workrunner]

A filed document is a receipt in ``~/workrunner/<row>/finish/finish-filed.json`` (the finish's, finish_from.py)
written since ``--since``, its matter from ``staged/dry-manifest.json`` and our bytes the file in ``staged/filed/``
with the receipt's sha256. Each is read on the matter by id (``read_sha``); one whose sha256 differs is fetched
(``pull_files``). ``<out dir>/drift.txt`` has one line per document: ``<row> <file id> same|changed|unreadable
<our copy> <live copy>``; paths and codes only. The out dir holds client documents: notes-learn removes it when the
pass ends.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

Seat = Callable[[str, dict[str, Any]], dict[str, Any]]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def filed_since(home: Path, since: float) -> Iterator[tuple[str, str, str, str, Path | None]]:
    """(row, matter id, file id, name, our copy) for each document filed since ``since``."""
    for receipts in sorted(home.glob("*/finish/finish-filed.json")):
        if receipts.stat().st_mtime < since:
            continue
        row = receipts.parent.parent
        try:
            matter = str(json.loads((row / "staged" / "dry-manifest.json").read_text("utf-8"))["matter_id"])
            got = json.loads(receipts.read_text("utf-8"))
        except (OSError, ValueError, KeyError):
            continue
        ours = {_sha(f): f for f in (row / "staged" / "filed").glob("*") if f.is_file()}
        for r in got.values() if isinstance(got, dict) else []:
            if isinstance(r, dict) and r.get("file_id") and r.get("sha256") and not r.get("in_flight"):
                yield row.name, matter, str(r["file_id"]), str(r.get("name") or r["file_id"]), ours.get(str(r["sha256"]))


def lay(seat: Seat, home: Path, out: Path, since: float) -> list[str]:
    lines = []
    for row, matter, fid, name, ours in filed_since(home, since):
        where = out / row / fid
        back = seat("read_sha", {"matter_id": matter, "file_id": fid})
        state = "unreadable" if not back.get("ok") else ("same" if ours and back.get("sha256") == _sha(ours) else "changed")
        live = ""
        if state == "changed":
            (where / "live").mkdir(parents=True, exist_ok=True)
            got = seat("pull_files", {"matter_id": matter, "files": {fid: Path(name).name}, "dest": str(where / "live")})
            live = str(where / "live" / Path(name).name) if got.get("ok") else ""
            state = state if live else "unreadable"
        mine = ""
        if ours is not None and state == "changed":
            (where / "filed").mkdir(parents=True, exist_ok=True)
            mine = str(shutil.copy2(ours, where / "filed" / Path(name).name))
        lines.append(f"{row} {fid} {state} {mine or '-'} {live or '-'}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "drift.txt").write_text("".join(f"{x}\n" for x in lines), encoding="utf-8")
    return lines


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--since", type=float, default=0.0)
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", default=str(Path.home() / "workrunner"))
    a = ap.parse_args(argv)
    from workrunner_adapters.seat_calls import RealSeat  # pyright: ignore[reportMissingImports] - the jobs venv

    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr))
    lines = lay(seat, Path(a.home), Path(a.out), a.since)
    print(f"DRIFT {len(lines)} changed={sum(' changed ' in x for x in lines)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
