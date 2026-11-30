"""The onboarding proof of a document type (design.md section 5), at $0.

    python -m jobs.drafting.paper.rebuild <dir> --type <type> --profile <json>

For each filed set in ``dir`` (every .docx), read under the firm's profile:
take its own requests (every paragraph of each), definitions and facts
(parties and the wording its title and declaration name them by, its
caption's party block and case-number lines, set number, first number, filler
lines, each declaration reason's own sentence and numbers, the prior-sets
numbers and their sentence) as recorded values, and its own measured layout
as the style (``style.style_of``: the proof is "same values, same chosen
style"), rebuild it with ``draft.new_set`` in a DIFFERENT filed set of the
same template (the first after it, in name order, that the profile places in
the same template, that reads as a propounded set of the type, and that has
the regions the rebuild needs: a declaration, definitions), and compare the
two region by region (``revise_rehearse.compare``). A file the rebuild
reproduces in every region the draft writes proves the type's structure, the
firm's wording and its layout on that paper. A filed set whose definitions
region holds blocks and no term that reads holds (``rebuild_definitions``):
it is never rebuilt without its definitions.

Each region prints ``same`` or ``differ`` with the first block that differs
and only the words that differ. The caption and title are scored. The regions
the draft keeps from the frame (front, instructions, closing, verification,
index, service) are compared and printed too, marked "kept from the frame":
on a frame from another matter they may differ by that matter's facts (a
date), which the draft does not write, so they do not fail the proof. The
notes page is never scored: the draft writes none, by design.

Exit 0 when every file rebuilds the same in every region the draft writes, 1
when a region differs, 2 when a file does not read, has no other file to
frame it, or its rebuild holds. No model call, no network, no seat; nothing
is written to disk.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import blocks as blocks_mod, catalog, decl, draft, ops, revise_rehearse, terms as terms_mod, vocab
from .caption import caption_of
from .model import Paper, Region, Unread
from .profile import StyleProfile
from .style import TITLE_SET, style_of

#: Regions the draft carries from the frame unchanged.
FRAME_REGIONS = frozenset({"front", "instructions", "closing", "verification", "index", "service"})


def _item_text(ctx: ops._Ctx, it: Any) -> str:
    """A request's words as written, one line per paragraph (the last
    request's later paragraphs too: "The DOCUMENTS shall be produced ..."),
    its label and any filler lines off."""
    words, rest = ops._words_of(ctx, it)
    first = ctx.text(words)
    if ops._label(ctx, it).inline:
        m = vocab.LABEL.match(first)
        first = first[m.end() :].strip() if m else first
    return "\n".join([first, *(ctx.text(b) for b in rest if not draft.filler(ctx.text(b)))])


_JOIN = re.compile(r"\s*,?\s*(?:(and/or|and|or)\s+)?")


def _opening(text: str) -> tuple[list[str], str, int]:
    """The quoted terms a definition opens with, the word before the last
    ("" when none), and where its words start."""
    lead = terms_mod._LEAD.match(text)
    at = lead.end() if lead else 0
    found: list[str] = []
    join = ""
    while (got := terms_mod._quoted(text, at)) is not None:
        found.append(got[0].strip().rstrip(",.;:").strip())
        at = got[2] + (1 if text[got[2] : got[2] + 1] in (",", ".", ";", ":") and text[got[2] : got[2] + 1] else 0)
        j = _JOIN.match(text, at)
        if j is None or terms_mod._quoted(text, j.end()) is None:
            break
        join, at = j.group(1) or "", j.end()
    return found, join, at + len(text[at:]) - len(text[at:].lstrip())


def _definition(ctx: ops._Ctx, d: Any) -> dict[str, Any]:
    ids = ops._own_ids(ctx, d)
    found, join, at = _opening(ctx.text(ids[0]))
    out: dict[str, Any] = {
        "term": d.term,
        "plural": d.plural,
        "text": "\n".join([ctx.text(ids[0])[at:], *(ctx.text(b) for b in ids[1:])]),
    }
    if len(found) > 2 or (len(found) == 2 and d.plural is None):
        out.update(also=found[1:], also_join=join)
    return out


def _parties(paper: Paper) -> tuple[dict[str, str], int | None, dict[str, str]]:
    ctx = ops._ctx(paper, None)
    lines = draft.ident_lines(paper)
    parties = {str(ln.role): ln.value for ln in lines if ln.role in ("propounding", "responding")}
    set_no = next((vocab.set_number(ctx.text(ln.id)) for ln in lines if ln.role == "set"), None)
    if set_no is None:
        m = TITLE_SET.search(" ".join(ctx.text(b) for b in paper.title.ids))
        set_no = vocab.set_number(f"SET NO. {m.group(1)}") if m else None
    named = {k: ctx.text(bid)[a:b] for k, (bid, a, b) in draft.named_in(paper).items()}
    return parties, set_no, named


def _declaration(paper: Paper) -> dict[str, Any] | None:
    d = paper.declaration
    if d is None:
        return None
    by = {b.id: b.text for b in paper.blocks}
    prior = [c.value for c in d.prior_counts]
    said = [s for bid in dict.fromkeys(c.id for c in d.prior_counts) for _, s, p in decl._sentences(by[bid]) if p]
    return {
        "reasons": [{"reason": r.reason, "numbers": r.numbers, "text": by[r.id]} for r in d.reason_lists],
        "prior": prior or None,
        "prior_propounded": prior[-1] if prior else 0,
        "prior_text": " ".join(" ".join(said).split()) or None,
    }


def _terms_read(paper: Paper) -> None:
    """Holds when the filed set's definitions region holds definitions and
    none was read: a set is never rebuilt without its definitions."""
    region = paper.definitions_region.ids
    if region and not paper.definitions:
        raise ops.Refused(
            "rebuild_definitions",
            f"the definitions region holds {len(region)} blocks ({region[0]} to {region[-1]}) and no term was read",
        )


def recorded(paper: Paper, source: Path | bytes | None = None) -> dict[str, Any]:
    """The values ``draft.new_set`` would need to make ``paper`` again;
    with ``source``, the file it was read from, its caption facts too."""
    _terms_read(paper)
    ctx = ops._ctx(paper, None)
    parties, set_no, named = _parties(paper)
    values: dict[str, Any] = {
        "parties": parties,
        "set_number": set_no,
        "named": named,
        "first": paper.items[0].number,
        "definitions": [_definition(ctx, d) for d in paper.definitions],
        "items": [_item_text(ctx, it) for it in paper.items],
        "filler": [
            {"after": it.number, "text": ctx.text(b)} for it in paper.items for b in it.ids if draft.filler(ctx.text(b))
        ],
    }
    if (d := _declaration(paper)) is not None:
        values["declaration"] = d
    cap = caption_of(source, paper) if source is not None else None
    if cap is not None:
        values["caption"] = {"party": list(cap.party), "case": list(cap.case)}
    return values


def _needs(doc_type: str, values: dict[str, Any]) -> tuple[bool, bool]:
    """(the rebuild needs a frame with a declaration, with definitions)."""
    d = values.get("declaration") or {}
    rec = catalog.recipe(doc_type)
    return rec.needs_declaration(len(values["items"]), int(d.get("prior_propounded") or 0)), bool(values["definitions"])


def _frame_for(
    k: int,
    names: list[str],
    templates: dict[str, str | None],
    papers: dict[str, Paper | Unread],
    needs: tuple[bool, bool],
    doc_type: str,
) -> str | None:
    """The first file after ``names[k]`` (wrapping) in the same template that
    reads as a propounded set of ``doc_type`` (never a responses paper) with
    the regions the rebuild needs (a declaration, definitions); else None."""
    mine, want = templates[names[k]], catalog.recipe(doc_type).type
    same = [n for j in range(1, len(names)) if mine is not None and templates[n := names[(k + j) % len(names)]] == mine]
    fit = [
        n
        for n in same
        if isinstance(p := papers[n], Paper)
        and p.type == want
        and (p.declaration or not needs[0])
        and (p.definitions or not needs[1])
    ]
    return (fit or [None])[0]


def _scored(paper: Paper) -> Paper:
    """``paper`` as the proof scores it: no notes page (the draft writes none, by design)."""
    return replace(paper, notes=Region("notes", []))


def _marked(lines: list[str]) -> tuple[list[str], bool]:
    """The comparison lines, frame regions marked; True when every drafted region is the same."""
    out, ok = [], True
    for ln in lines:
        name = ln.split(":", 1)[0]
        if name == "notes":
            continue
        if name in FRAME_REGIONS and not ln.endswith(": same"):
            ln += " (kept from the frame)"
        elif not ln.endswith(": same"):
            ok = False
        out.append(ln)
    return out, ok


def rebuild_one(
    doc_type: str, paper: Paper, frame: Path, profile: StyleProfile, values: dict[str, Any] | None = None
) -> tuple[list[str], bool]:
    """``paper`` rebuilt from its own values in its own style in ``frame``, compared."""
    got = draft.new_set(doc_type, frame, profile, values or recorded(paper), style_of(paper)).paper
    return _marked(revise_rehearse.compare(_scored(got), _scored(paper)))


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
    for k in range(len(names)):
        lines, ok = _one(folder, doc_type, profile, k, names, templates, papers)
        out += lines
        held += ok is None
        same += bool(ok)
    out.append(f"{same} of {len(names)} filed sets rebuild the same in every region the draft writes")
    return out, (2 if held else 0 if same == len(names) else 1)


def _one(
    folder: Path,
    doc_type: str,
    profile: StyleProfile,
    k: int,
    names: list[str],
    templates: dict[str, str | None],
    papers: dict[str, Paper | Unread],
) -> tuple[list[str], bool | None]:
    """One file's report lines, and whether it rebuilt the same (None: held)."""
    name, p = names[k], papers[names[k]]
    if isinstance(p, Unread):
        return [f"{name}: UNREAD {p.region} {p.block_id}: {p.why}"], None
    frame = None
    try:
        values = recorded(p, folder / name)
        frame = _frame_for(k, names, templates, papers, _needs(doc_type, values), doc_type)
        if frame is None:
            return [f"{name}: no other filed {doc_type} set of its template, with its regions, to frame it"], None
        lines, ok = rebuild_one(doc_type, p, folder / frame, profile, values)
    except ops.Refused as e:
        return [f"{name} (frame {frame}): HELD {e.code}: {e.why}"], None
    return [f"{name} (frame {frame}, template {templates[name]}):", *(f"  {ln}" for ln in lines)], ok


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
