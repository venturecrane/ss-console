#!/usr/bin/env python3
"""Generate the kinds-list modules from operator/contracts/document-kinds.yaml.

The outputs are COMMITTED (the overlay's ``shared`` package and the jobs runner
each import their own copy, and the seat image copies the overlay's into the
workspace broker) and CI asserts they are in sync
(operator/bin/tests/test_kinds_list_generation.py).

Usage:
    python3 operator/bin/gen-kinds-list.py            # write every output
    python3 operator/bin/gen-kinds-list.py --check    # exit 1 naming each stale output
"""

from __future__ import annotations

import sys
from pathlib import Path

# Run from anywhere: put operator/ on the path, as gen-job-lanes.py does.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bin.lib import kinds_list_gen as gen


def main(argv: list[str]) -> int:
    check = "--check" in argv[1:]
    root = gen.repo_root()
    stale = []
    for path, text in gen.outputs(root).items():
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
        print(f"OUT OF SYNC with {gen.CONTRACT_REL}:\n  {names}\nRun: python3 {gen.GENERATOR}", file=sys.stderr)
        return 1
    if check:
        print("kinds list in sync")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
