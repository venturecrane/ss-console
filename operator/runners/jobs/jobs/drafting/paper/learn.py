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

    def got(p: Path) -> Paper | Unread:
        bl = blocks_mod.read_docx(p)
        return read_mod.unfinished(bl) or read_mod.read(bl)

    return learn_papers(doc_type, ((p.name, got(p)) for p in paths), firm)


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
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--firm", default="")
    a = ap.parse_args(argv)
    files = sorted(a.folder.glob("*.docx"))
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
