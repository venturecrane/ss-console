#!/usr/bin/env python3
"""Generate every kind output from operator/contracts/work-kinds.yaml, and the copies of what still
takes a task queued on a seat (operator/bin/lib/work_kind_takers_gen.py).

The outputs are COMMITTED (each tree on a seat imports its own copy) and CI
asserts they are in sync (operator/bin/tests/test_task_work_kinds_generation.py).

Usage (from operator/):
    python3 bin/gen-work-kinds.py            # write every output
    python3 bin/gen-work-kinds.py --check    # exit 1 naming each stale output
"""

from __future__ import annotations

import sys
from pathlib import Path

# Run from anywhere: `python3 operator/bin/gen-work-kinds.py` is the command the
# generated headers and the out-of-sync message print, so put operator/ on the path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bin.lib import work_kinds_gen as gen, work_kind_takers_gen


def main(argv: list[str]) -> int:
    check = "--check" in argv[1:]
    root = gen.repo_root()
    stale = []
    for path, text in {**gen.outputs(root), **work_kind_takers_gen.outputs(root)}.items():
        current = path.read_text(encoding="utf-8") if path.is_file() else None
        if current == text:
            continue
        if check:
            stale.append(path.relative_to(root))
        else:
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path.relative_to(root)}")
    if stale:
        names = "\n  ".join(str(p) for p in stale)
        print(
            f"OUT OF SYNC with {gen.CONTRACT_REL} or {work_kind_takers_gen.SOURCES}:\n  {names}\nRun: python3 operator/bin/gen-work-kinds.py",
            file=sys.stderr,
        )
        return 1
    if check:
        print("kind of work outputs in sync")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
