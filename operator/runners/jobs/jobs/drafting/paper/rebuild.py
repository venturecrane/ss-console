"""The onboarding proof of a document type (design.md section 5), at $0.

    python -m jobs.drafting.paper.rebuild <dir> --type <type> --profile <json>

For each filed set in ``dir`` (every .docx), read under the firm's profile:
take its own requests, definitions and facts (parties, set number, first
number, the declaration's reason lists and prior-sets numbers) as recorded
values, rebuild it with ``draft.new_set`` in a DIFFERENT filed set of the same
template (the next one after it, in name order, that the profile places in the
same template), and compare the two region by region
(``revise_rehearse.compare``). A file the rebuild reproduces in every region
the draft writes proves the type's structure, the firm's wording and its
layout on that paper.

Each region prints ``same`` or ``differ`` with the first block that differs
and only the words that differ. The regions the draft keeps from the frame
(caption, front, instructions, closing, verification, index, service) are
compared and printed too, marked "kept from the frame": on a frame from
another matter they differ by that matter's facts (the caption, the date),
which the draft does not write, so they do not fail the proof.

Exit 0 when every file rebuilds the same in every region the draft writes, 1
when a region differs, 2 when a file does not read, has no other file of its
template to frame it, or its rebuild holds. No model call, no network, no
seat; nothing is written to disk.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from . import blocks as blocks_mod, catalog, draft, ops, revise_rehearse, vocab
from .model import Paper, Unread
from .profile import StyleProfile

#: Regions the draft carries from the frame unchanged.
FRAME_REGIONS = frozenset({"caption", "front", "instructions", "closing", "verification", "index", "service"})


def _item_text(ctx: ops._Ctx, paper: Paper, it: Any) -> str:
    """A request's words as written, one line per paragraph, its label off."""
    own = set(ops._own(paper, it))
    words, rest = ops._words_of(ctx, it)
    first = ctx.text(words)
    if ops._label(ctx, it).inline:
        m = vocab.LABEL.match(first)
        first = first[m.end() :].strip() if m else first
    return "\n".join([first, *(ctx.text(b) for b in rest if b in own)])


def recorded(paper: Paper) -> dict[str, Any]:
    """The values ``draft.new_set`` would need to make ``paper`` again."""
    ctx = ops._ctx(paper, None)
    lines = draft.ident_lines(paper)
    parties = {ln.role: ln.value for ln in lines if ln.role in ("propounding", "responding")}
    set_no = next((vocab.set_number(ctx.text(ln.id)) for ln in lines if ln.role == "set"), None)
    if set_no is None:
        m = draft._TITLE_SET.search(" ".join(ctx.text(b) for b in paper.title.ids))
        set_no = vocab.set_number(f"SET NO. {m.group(1)}") if m else None
    defs = [
        {
            "term": d.term,
            "plural": d.plural,
            "text": "\n".join([ops._body(ctx.text(d.ids[0])), *(ctx.text(b) for b in d.ids[1:])]),
        }
        for d in paper.definitions
    ]
    values: dict[str, Any] = {
        "parties": parties,
        "set_number": set_no,
        "first": paper.items[0].number,
        "definitions": defs,
        "items": [_item_text(ctx, paper, it) for it in paper.items],
    }
    d = paper.declaration
    if d is not None:
        prior = [c.value for c in d.prior_counts]
        values["declaration"] = {
            "reasons": [{"reason": r.reason, "numbers": r.numbers} for r in d.reason_lists],
            "prior": prior or None,
            "prior_propounded": prior[-1] if prior else 0,
        }
    return values


def _frame_for(k: int, names: list[str], templates: dict[str, str | None]) -> str | None:
    """The next file after ``names[k]`` (wrapping) in the same template."""
    mine = templates[names[k]]
    for j in range(1, len(names)):
        other = names[(k + j) % len(names)]
        if mine is not None and templates[other] == mine:
            return other
    return None


def _marked(lines: list[str]) -> tuple[list[str], bool]:
    """The comparison lines, frame regions marked; True when every drafted region is the same."""
    out, ok = [], True
    for ln in lines:
        name = ln.split(":", 1)[0]
        if name in FRAME_REGIONS and not ln.endswith(": same"):
            ln += " (kept from the frame)"
        elif not ln.endswith(": same"):
            ok = False
        out.append(ln)
    return out, ok


def rebuild_one(doc_type: str, paper: Paper, frame: Path, profile: StyleProfile) -> tuple[list[str], bool]:
    got = draft.new_set(doc_type, frame, profile, recorded(paper))
    return _marked(revise_rehearse.compare(got.paper, paper))


def _read_all(files: list[Path], profile: StyleProfile) -> dict[str, Paper | Unread]:
    return {f.name: ops.read_filed(blocks_mod.read_docx(f), profile) for f in files}


def run(folder: Path, doc_type: str, profile: StyleProfile) -> tuple[list[str], int]:
    """The report lines and the exit code (see the module docstring)."""
    files = sorted(folder.glob("*.docx"))
    papers = _read_all(files, profile)
    names = [f.name for f in files]
    templates = {
        n: (t.name if isinstance(p, Paper) and (t := ops.template(profile, p)) else None) for n, p in papers.items()
    }
    out: list[str] = []
    same = held = 0
    for k, name in enumerate(names):
        p = papers[name]
        frame = _frame_for(k, names, templates)
        if isinstance(p, Unread):
            out.append(f"{name}: UNREAD {p.region} {p.block_id}: {p.why}")
        elif frame is None:
            out.append(f"{name}: no other filed set of its template to frame it")
        else:
            try:
                lines, ok = rebuild_one(doc_type, p, folder / frame, profile)
            except ops.Refused as e:
                out.append(f"{name} (frame {frame}): HELD {e.code}: {e.why}")
            else:
                out.append(f"{name} (frame {frame}, template {templates[name]}):")
                out += [f"  {ln}" for ln in lines]
                same += ok
                continue
        held += 1
    out.append(f"{same} of {len(names)} filed sets rebuild the same in every region the draft writes")
    return out, (2 if held else 0 if same == len(names) else 1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.drafting.paper.rebuild")
    ap.add_argument("folder", type=Path)
    ap.add_argument("--type", required=True, dest="doc_type")
    ap.add_argument("--profile", required=True, type=Path)
    a = ap.parse_args(argv)
    if a.doc_type not in catalog.SET_TYPES:
        print(f"not rebuilt: {a.doc_type} is not a propounded set type ({', '.join(catalog.SET_TYPES)})")
        return 2
    lines, code = run(a.folder, a.doc_type, StyleProfile.load(a.profile))
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
