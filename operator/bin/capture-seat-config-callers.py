#!/usr/bin/env python3
"""Capture the seat-config caller table (wave 2, Phase A, item A2).

Every customer.yaml parser, broker socket client and seat-slug environment read in the
tree is EXECUTED over a fixed input set and what it returned or raised is written to
operator/contracts/seat-config-callers.json, each row under its file and function. The
table is the instrument the Phase B readers migration is checked against: a migrated
site must reproduce its row, or the difference is a reviewed change.

    python3 operator/bin/capture-seat-config-callers.py            # print the summary
    python3 operator/bin/capture-seat-config-callers.py --write    # regenerate the table
    python3 operator/bin/capture-seat-config-callers.py --check    # exit 1 if the table is stale

Runs in the environment of the operator-substrate pytest step (pytest, pyyaml,
httpx, lxml, pydantic and mcp at the seat's pins, the operator tree and the
overlay installed): a site whose import needs a module that is absent is
recorded not-executable rather than run. The package doing the work is
operator/bin/lib/seat_callers/.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "operator"))

from bin.lib import golden_diff as gd  # noqa: E402 - imported only once sys.path holds the operator tree
from bin.lib.seat_callers.capture import capture, document, summary, unproven  # noqa: E402 - imported only once sys.path holds the operator tree

TABLE = REPO / "operator" / "contracts" / "seat-config-callers.json"


def render(doc: dict) -> str:
    return json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="write the table")
    ap.add_argument("--check", action="store_true", help="exit 1 when the committed table differs")
    ap.add_argument("--out", type=Path, default=None, help="write the table here instead")
    ap.add_argument("--only", default="", help="only sites whose file path contains this text")
    ap.add_argument("--jobs", type=int, default=0)
    ap.add_argument("--python", default=sys.executable, help="the interpreter each site runs in (default: this one)")
    ap.add_argument("--with-real-digests", action="store_true", help="also digest real customer.yaml results")
    args = ap.parse_args(argv)
    doc = document(capture(REPO, args.python, jobs=args.jobs, only=args.only, real_digests=args.with_real_digests))
    text = render(doc)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    empty = unproven(doc["concepts"])
    if empty:
        print("Rows that show nothing their reader found, so they would pass whatever it did. Say how to call each in")
        print("operator/bin/lib/seat_callers/sites.py, or author what it reads in inputs.py:")
        for line in empty:
            print(f"  {line}")
        return 1
    if args.write:
        TABLE.write_text(text, encoding="utf-8")
    if args.check:
        found = gd.diffs(json.loads(TABLE.read_text(encoding="utf-8")), doc)
        for line in found:
            print(line)
        if found:
            print(
                f"\n{len(found)} difference(s). Regenerate: python3 operator/bin/capture-seat-config-callers.py --write"
            )
            return 1
    print(json.dumps(summary(doc["concepts"]), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
