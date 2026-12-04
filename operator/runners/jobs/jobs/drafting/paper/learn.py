"""Learn a firm's style profile for one document type from its filed papers.

    python -m jobs.drafting.paper.learn <dir-of-docx> --type <type> --out profile.json [--firm <name>]

Reads every .docx in the folder with the paper reader (no profile), groups the
papers into templates by their values on ``profile.CORE`` (definitions
present or not, numbered or unnumbered, curly or straight quotes), and records
per template every value its papers show on each field of ``profile.FIELDS``:
one value where they agree, every value where they do not, never one picked.
Every paper in the corpus is the firm's own finished work, so a layout only
one paper shows is a template too: a firm variant is learned by adding its
paper and relearning. The report gives each template's paper count. A paper
the reader cannot read, or of another type, stops the learn: the fix is the
reader, not a profile that skips it. Pure code, $0, no model call. Prints
field values only, never document text.

    python -m jobs.drafting.paper.learn <dir-of-docx> --type <type> --leave-one-out

chooses which fields the firm's file may HOLD a first draft to
(``paper_profiles.<type>.hold``): for each final it learns from all the others,
checks the one left out on every field as the quality checker would
(``conform.refused``), and prints per field how many of the finals would have
been refused. A field no final is refused on is one the firm's own papers
keep. Counts only, no text; nothing is written.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from pathlib import Path

from . import blocks as blocks_mod, read as read_mod
from .model import Paper, Unread
from .profile import FIELDS, StyleProfile, Template, add, core_key


class LearnError(Exception):
    """A corpus could not be learned from."""


def _papers(doc_type: str, papers: Iterable[tuple[str, Paper | Unread]]) -> list[tuple[str, Paper]]:
    out = []
    for name, got in papers:
        if isinstance(got, Unread):
            raise LearnError(f"{name}: unread region={got.region} block={got.block_id} why={got.why}")
        if got.type != doc_type:
            raise LearnError(f"{name}: reads as {got.type}, not {doc_type}")
        out.append((name, got))
    if not out:
        raise LearnError("no papers to learn from")
    return out


def _groups(papers: list[tuple[str, Paper]]) -> list[list[tuple[str, Paper]]]:
    """Papers sharing their core values, the largest group first (first seen on a tie)."""
    by_key: dict[tuple[tuple[str, ...] | None, ...], list[tuple[str, Paper]]] = {}
    for name, p in papers:
        by_key.setdefault(core_key(p), []).append((name, p))
    return sorted(by_key.values(), key=len, reverse=True)


def learn_papers(doc_type: str, papers: Iterable[tuple[str, Paper | Unread]], firm: str = "") -> StyleProfile:
    """The profile of ``papers`` (name, read result), all of ``doc_type``."""
    read_ok = _papers(doc_type, papers)
    prof = StyleProfile(type=doc_type, firm=firm, documents=len(read_ok))
    for group in _groups(read_ok):
        t = Template(f"t{len(prof.templates) + 1}")
        for _, p in group:
            add(t, p)
            for kind, det in p.detectors.items():
                pinned = prof.detectors.setdefault(kind, [])
                if det not in pinned:
                    pinned.append(det)
        prof.templates.append(t)
    return prof


def learn(doc_type: str, paths: Iterable[Path], firm: str = "") -> StyleProfile:
    """The profile of the Word files at ``paths``, all of ``doc_type``. An
    unfinished file (``read.unfinished``: tracked changes, an empty template
    field) refuses the whole learn, like any file that does not read."""
    return learn_papers(doc_type, _read_all(paths), firm)


def leave_one_out(doc_type: str, papers: Iterable[tuple[str, Paper | Unread]]) -> tuple[int, dict[str, int]]:
    """How many finals there are, and per field (``FIELDS``) how many of them
    the quality checker would refuse when learned from all the others."""
    from .conform import refused_fields

    read_ok = _papers(doc_type, papers)
    if len(read_ok) < 2:
        raise LearnError("leave-one-out needs two papers or more")
    counts = dict.fromkeys(FIELDS, 0)
    for i, (_name, paper) in enumerate(read_ok):
        prof = learn_papers(doc_type, read_ok[:i] + read_ok[i + 1 :])
        for _t, name, _want, _got in refused_fields(paper, prof, FIELDS):
            counts[name] += 1
    return len(read_ok), counts


def _read_all(paths: Iterable[Path]) -> list[tuple[str, Paper | Unread]]:
    out: list[tuple[str, Paper | Unread]] = []
    for p in paths:
        bl = blocks_mod.read_docx(p)
        out.append((p.name, read_mod.unfinished(bl) or read_mod.read(bl)))
    return out


def describe_loo(total: int, counts: dict[str, int]) -> list[str]:
    """One line per field: how many of the ``total`` finals it would refuse."""
    return [f"leave-one-out: {total} finals"] + [f"  {name}: {n} of {total} refused" for name, n in counts.items()]


def describe(prof: StyleProfile) -> list[str]:
    """One line per detector, template (with its paper count) and template
    field; a field with variants says so."""
    out = [f"{prof.type}: {prof.documents} papers, {len(prof.templates)} templates"]
    for kind, names in prof.detectors.items():
        out.append(f"  detector {kind}: {', '.join(names)}")
    for t in prof.templates:
        out.append(f"  template {t.name}: {t.documents} papers")
        for name in FIELDS:
            vals = t.variants(name)
            if vals:
                shown = ", ".join(str(v) for v in vals)
                out.append(f"    {name}: {'VARIANTS ' if len(vals) > 1 else ''}{shown}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.drafting.paper.learn")
    ap.add_argument("folder", type=Path)
    ap.add_argument("--type", required=True, dest="doc_type")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--firm", default="")
    ap.add_argument("--leave-one-out", action="store_true", dest="loo")
    a = ap.parse_args(argv)
    files = sorted(a.folder.glob("*.docx"))
    if a.loo:
        try:
            print("\n".join(describe_loo(*leave_one_out(a.doc_type, _read_all(files)))))
        except LearnError as e:
            print(f"not checked: {e}")
            return 1
        return 0
    if a.out is None:
        ap.error("--out is required unless --leave-one-out")
    try:
        prof = learn(a.doc_type, files, a.firm)
    except LearnError as e:
        print(f"not learned: {e}")
        return 1
    prof.save(a.out)
    print("\n".join(describe(prof)))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
