#!/usr/bin/env python3
"""Score the negotiation watch's hold-and-check runs against the two-reader answer key (bin/lib/negotiation_proof.py).

    python3 operator/bin/negotiation-proof.py <key folder> <run folder> <run folder> <run folder> [--json OUT]

Each run folder holds the ``outcomes.json`` and ``slots.json`` a negotiation dry sitting leaves
(seat_job --dry --negotiation --held --out <run folder>); a slot that did not reach delivered fails the proof.
Prints the verdict and one line per problem, codes and file ids only. Exit 0 passed, 1 failed, 2 a key or
run file in a shape the scorer does not read (nothing scored).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

OPERATOR = Path(__file__).resolve().parents[1]
if str(OPERATOR) not in sys.path:
    sys.path.insert(0, str(OPERATOR))

from bin.lib import negotiation_proof as proof  # noqa: E402 - imported after the sys.path entry above


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("key", type=Path)
    ap.add_argument("runs", type=Path, nargs="+")
    ap.add_argument("--json", type=Path, default=None, help="also write the report here")
    a = ap.parse_args(argv)
    try:
        key = proof.load_key(a.key)
        runs = [(r.name, proof.load_run(r)) for r in a.runs]
        stopped = {r.name: proof.load_slots(r) for r in a.runs}
    except proof.KeyShapeError as exc:
        print(f"NOT SCORED: {exc}")
        return 2
    report = proof.score(key, runs, stopped)
    print("\n".join(report.lines()))
    if a.json is not None:
        doc = {
            "passed": report.passed,
            "problems": report.problems,
            "runs": [{"name": r.name, "entered": [list(e) for e in sorted(r.entered, key=str)]} for r in report.runs],
        }
        a.json.write_text(json.dumps(doc, indent=1, default=str), encoding="utf-8")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
