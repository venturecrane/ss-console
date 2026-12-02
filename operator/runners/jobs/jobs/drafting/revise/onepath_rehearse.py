"""The $0 rehearsal of one path, step 2, over past change requests in the
client's workspace: for each, what the step would do with the filed file and
SMD's hand-finished answer key, by part, never a word of either.

    python -m jobs.drafting.revise.onepath_rehearse <cases dir>

Each case is a folder holding ``base.docx`` (the file as filed before the
change) and ``key.docx`` (the version SMD filed by hand). Per case it prints
the case's position (never its folder name), whether the paper reader reads
both files, the parts the key changed, and what the step would end as:

* ``carry``: the key changes responses only; every other part is the filed
  file's byte for byte, so the step can make it and carry the rest;
* ``region_change``: the key changes a fixed part (caption, closing, proof of
  service): held for SMD;
* ``unread``: a file does not read, or a changed response carries Word's
  tracked changes: held for SMD;
* ``structure_change``: the key numbers its responses other than the filed file.

Then the counts of each. It reads files only: no model, no seat, nothing sent.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from ..paper import carry, fingerprint


def case(d: Path) -> tuple[str, list[str]]:
    """(the ending, the parts the key changed) for one case folder."""
    base, key = carry.read_filed(d / "base.docx"), carry.read_filed(d / "key.docx")
    if base.numbers is None or key.numbers is None:
        return "unread", []
    if base.numbers != key.numbers:
        return "structure_change", []
    a, b = fingerprint.of_file(d / "base.docx"), fingerprint.of_file(d / "key.docx")
    if a is None or b is None:
        return "unread", []
    parts = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    items = set(base.numbers)
    if any(p not in items for p in parts):
        return "region_change", parts
    if set(parts) & set(base.revised):
        return "unread", parts
    return "carry", parts


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not Path(argv[0]).is_dir():
        print("usage: python -m jobs.drafting.revise.onepath_rehearse <cases dir>")
        return 2
    cases = sorted(d for d in Path(argv[0]).iterdir() if (d / "base.docx").is_file() and (d / "key.docx").is_file())
    tally: Counter[str] = Counter()
    for i, d in enumerate(cases, 1):
        ending, parts = case(d)
        tally[ending] += 1
        print(f"case {i}: {ending}; parts changed: {', '.join(parts) or 'none'}")
    print(f"{len(cases)} case(s): " + ", ".join(f"{k} {n}" for k, n in sorted(tally.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
