"""Whether a lead that ended with no OUTCOME left its rows as the run before it left them (bin/ops-monitor
``no_change``). A lead resumed with nothing new ends the same way again: one such repeat and the rows are SMD's,
never resumed every five minutes at the firm's cost (2026-12: four runs with no OUTCOME, three of them two turns
each, resumed unchanged).

``mark <dir>...`` prints one digest of every file under the row homes and the lead's hand-over folders, by content,
or ``busy`` while the lead may yet be waiting on something legitimately: a side run that holds a row (side_run.py,
a prepare or a recipe, any kind) or an independent read inside its retry window (verify_wait.py). Busy is never
"unchanged": the lead is resumed as always.
"""

from __future__ import annotations

import hashlib
import sys
import time
from pathlib import Path

from workrunner_adapters import side_run, verify_wait

BUSY = "busy"
#: A file larger than this is marked by its size and time, not read: a records folder is read once, not every tick.
READ_UP_TO = 4 * 1024 * 1024
#: Files that say who holds a row, not what it holds.
SKIP = (side_run.CLAIM, side_run.LOCK, verify_wait.MARK)


def busy(dirs: list[Path]) -> bool:
    """A side run holds one of them, or a read that could not be had is still inside its wait."""
    for d in dirs:
        if side_run.holder(d):
            return True
        try:
            if time.time() - (d / verify_wait.MARK).stat().st_mtime <= verify_wait.WAIT_S:
                return True
        except OSError:
            pass
    return False


def mark(dirs: list[Path]) -> str:
    """One digest of every file under ``dirs``: its path, its size and its bytes (its time, past ``READ_UP_TO``)."""
    out = hashlib.sha256()
    for d in dirs:
        for f in sorted(p for p in d.rglob("*") if p.is_file() and p.name not in SKIP) if d.is_dir() else []:
            try:
                st = f.stat()
                body = f.read_bytes() if st.st_size <= READ_UP_TO else str(st.st_mtime_ns).encode()
            except OSError:
                continue
            out.update(f"{f}\0{st.st_size}\0".encode() + hashlib.sha256(body).digest())
    return out.hexdigest()


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] != "mark":
        print("usage: lead_stuck mark <dir>...", file=sys.stderr)
        return 2
    dirs = [Path(a) for a in argv[1:]]
    print(BUSY if busy(dirs) else mark(dirs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
