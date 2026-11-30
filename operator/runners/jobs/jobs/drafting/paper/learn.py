"""Learn a firm's style profile for one document type from its filed papers.

    python -m jobs.drafting.paper.learn <dir-of-docx> --type <type> --out profile.json [--firm <name>]

Reads every .docx in the folder with the paper reader (no profile) and records,
per field of ``profile.FIELDS``, every value the papers show. A field whose
value differs between papers keeps every value as a variant (two templates of
one type), never one picked. A paper the reader cannot read, or of another
type, stops the learn: the fix is the reader, not a profile that skips it.
Pure code, $0, no model call. Prints field values only, never document text.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from pathlib import Path

from . import blocks as blocks_mod, read as read_mod
from .model import Paper, Unread
from .profile import FIELDS, StyleProfile, merge


class LearnError(Exception):
    """A corpus paper could not be learned from."""


def learn_papers(doc_type: str, papers: Iterable[tuple[str, Paper | Unread]], firm: str = "") -> StyleProfile:
    """The profile of ``papers`` (name, read result), all of ``doc_type``."""
    prof = StyleProfile(type=doc_type, firm=firm)
    for name, got in papers:
        if isinstance(got, Unread):
            raise LearnError(f"{name}: unread region={got.region} block={got.block_id} why={got.why}")
        if got.type != doc_type:
            raise LearnError(f"{name}: reads as {got.type}, not {doc_type}")
        merge(prof, got)
    if prof.documents == 0:
        raise LearnError("no papers to learn from")
    return prof


def learn(doc_type: str, paths: Iterable[Path], firm: str = "") -> StyleProfile:
    """The profile of the Word files at ``paths``, all of ``doc_type``."""
    return learn_papers(doc_type, ((p.name, read_mod.read(blocks_mod.read_docx(p))) for p in paths), firm)


def describe(prof: StyleProfile) -> list[str]:
    """One line per detector and field; a field with variants says so."""
    out = [f"{prof.type}: {prof.documents} papers"]
    for kind, names in prof.detectors.items():
        out.append(f"  detector {kind}: {', '.join(names)}")
    for name in FIELDS:
        vals = prof.variants(name)
        if vals:
            shown = ", ".join(str(v) for v in vals)
            out.append(f"  {name}: {'VARIANTS ' if len(vals) > 1 else ''}{shown}")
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
