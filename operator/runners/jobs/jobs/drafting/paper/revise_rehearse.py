"""$0 rehearsal of a propounded-set revision on the paper model (slice 3).

    python -m jobs.drafting.paper.revise_rehearse --doc <docx> --ops <json> [--profile <json>] \\
        --out <docx> [--expect <docx>]

Reads the filed set (with the firm's detectors when a profile is given, held
to the set's own layout, never the firm's), runs the ops
in order (``ops.run``), writes them into the filed file in place
(``write.write``) and saves it to ``--out``. The ops file is a list:

    [{"op": "define", "term": "VEHICLE(S)", "text": "means ..."},
     {"op": "add", "items": ["..."]}, {"op": "cut", "numbers": [7, 9]},
     {"op": "follow_up", "n": 3, "text": "..."}, {"op": "reword", "n": 4, "text": "..."}]

With ``--expect`` (the firm's own hand-revised version) both papers are read
and compared region by region: each region prints ``same`` or ``differ``, and
for a difference the block where it starts and only the words that differ
(at most a few on each side), which is what tells a layout miss ("No." for
"Nos.", a comma outside the quote) from a content one.

Exit 0 when the write proves and every region matches (or there is no
``--expect``), 1 when a region differs or the write proof fails, 2 when the
set does not read or an op holds. No model call, no network, no seat.
"""

from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path

from . import blocks as blocks_mod, ops, write
from .model import Paper, Unread
from .profile import StyleProfile

#: Words shown on each side of a difference.
_SHOWN = 6


def regions(p: Paper) -> list[tuple[str, list[str]]]:
    """(region, its block texts) in paper order; one entry per item."""
    by = {b.id: b.text for b in p.blocks}

    def t(ids: list[str]) -> list[str]:
        return [by[i] for i in ids]

    out = [(r.name, t(r.ids)) for r in (p.caption, p.title, p.ident, p.front, p.definitions_region, p.instructions)]
    out += [(f"item {it.number}", t(it.ids)) for it in p.items]
    out.append(("closing", t(p.closing.ids)))
    out.append(("declaration", t(p.declaration.ids) if p.declaration else []))
    out += [(r.name, t(r.ids)) for r in (p.verification, p.index, p.service, p.notes)]
    return out


def _words_differ(a: str, b: str) -> str:
    x, y = a.split(), b.split()
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=x, b=y, autojunk=False).get_opcodes():
        if op != "equal":
            return f"word {i1 + 1}: {' '.join(x[i1:i2][:_SHOWN])!r} for {' '.join(y[j1:j2][:_SHOWN])!r}"
    return "the same words, spaced differently"


def _region_diff(got: list[str], want: list[str]) -> str | None:
    if got == want:
        return None
    for k, (a, b) in enumerate(zip(got, want)):
        if a != b:
            return f"block {k + 1}, {_words_differ(a, b)} (ours, then the firm's)"
    return f"{len(got)} blocks for the firm's {len(want)}"


def compare(got: Paper, want: Paper) -> list[str]:
    """One line per region: same, or where and how it differs. Items print as
    one line, ``items``, with the first item that differs."""
    lines: list[str] = []
    ours, theirs = dict(regions(got)), dict(regions(want))
    names = [n for n, _ in regions(want)]
    names += [n for n, _ in regions(got) if n not in theirs]
    item_miss: str | None = None
    if len(got.items) != len(want.items):
        item_miss = f"{len(got.items)} items for the firm's {len(want.items)}"
    for name in names:
        diff = _region_diff(ours.get(name, []), theirs.get(name, []))
        if name.startswith("item "):
            item_miss = item_miss or (f"{name}: {diff}" if diff else None)
            continue
        lines.append(f"{name}: same" if diff is None else f"{name}: differ, {diff}")
    lines.insert(6, "items: same" if item_miss is None else f"items: differ, {item_miss}")
    return lines


def _read(path: Path, profile: StyleProfile | None) -> Paper:
    got = ops.read_filed(blocks_mod.read_docx(path), profile)
    if isinstance(got, Unread):
        raise ops.Refused("layout_unread", f"{path.name}: {got.region} {got.block_id}: {got.why}")
    return got


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="$0 rehearsal of a propounded-set revision on the paper model")
    ap.add_argument("--doc", type=Path, required=True)
    ap.add_argument("--ops", type=Path, required=True)
    ap.add_argument("--profile", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--expect", type=Path)
    a = ap.parse_args(argv)
    profile = StyleProfile.load(a.profile) if a.profile else None
    try:
        paper = _read(a.doc, profile)
        rev = ops.run(paper, json.loads(a.ops.read_text(encoding="utf-8")), profile)
        written = write.write(paper, rev.edits, a.doc)
    except (ops.Refused, write.WriteRefused) as e:
        print(f"HELD: {e}")
        return 2
    written.save(a.out)
    for line in rev.said:
        print(f"said: {line}")
    for p in written.problems:
        print(f"proof: {p}")
    print(f"wrote {a.out} ({len(rev.edits)} edits)")
    ok = not written.problems
    if a.expect:
        try:
            lines = compare(_read(a.out, None), _read(a.expect, None))
        except ops.Refused as e:
            print(f"HELD: {e}")
            return 2
        print("\n".join(lines))
        ok = ok and all(ln.endswith(": same") for ln in lines)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
