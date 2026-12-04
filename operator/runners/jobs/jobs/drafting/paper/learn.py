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

``--type letter`` reads every .docx with the letter reader (``letter.py``)
and learns a ``letter_profile.LetterProfile`` the same way, grouped on
``letter_profile.CORE``; a letter it does not read is left out and counted
by its reason code, and fewer than half read refuses the learn. No output
names a file: an unread letter is its position and code. ``--report`` (letters only) writes nothing and prints
counts only, never words or file names: letters read and unread, unread
letters by reason code, and per template its letter count and per field the
number of values its letters showed::

    python -m jobs.drafting.paper.learn <dir-of-docx> --type letter --report
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from . import blocks as blocks_mod, letter as letter_mod, letter_forms, letter_profile, read as read_mod
from .model import Paper, Unread
from .profile import StyleProfile, Template, add, core_key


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
        for name in t.fields:
            vals = t.variants(name)
            if vals:
                shown = ", ".join(str(v) for v in vals)
                out.append(f"    {name}: {'VARIANTS ' if len(vals) > 1 else ''}{shown}")
    return out


def file_id(path: Path) -> str:
    """A letter's id in a profile's ``sources`` when the caller names none:
    the first 16 hex of the sha256 of its file name, never the name."""
    return hashlib.sha256(path.name.encode()).hexdigest()[:16]


Measured = tuple[dict[str, str], dict[str, Any]]


def _read_letters(
    paths: Iterable[Path], identity: Any = None, ids: dict[Path, str] | None = None
) -> tuple[list[Measured], list[tuple[int, str]]]:
    """Each read letter's source and measures, and each unread letter as its
    position in ``paths`` (from 1) and reason code, never its name.

    Every letter is read against what the firm's letters agree on
    (``letter.agree``), so a line is decided by the firm's own repetition
    before its shape. A letter whose measures would keep a person's name the
    firm's letters carry is left out as ``name_in_form``: a template learned
    from fewer letters, never one holding a name."""
    from smokeball_connector import letterhead as ours

    identity = ours.load_firm_identity() if identity is None else identity
    unread: list[tuple[int, str]] = []
    opened: list[tuple[int, Path, list[Any]]] = []
    for n, p in enumerate(paths, 1):
        doc, made = letter_mod.open_letter(p, identity)
        if made:
            unread.append((n, "starter_derived"))
        else:
            opened.append((n, p, letter_mod.blocks_of(doc)))
    agreed = letter_mod.agree([b for _, _, b in opened])
    names: set[str] = set()
    kept: list[tuple[int, dict[str, str], dict[str, Any]]] = []
    for n, p, blocks in opened:
        got = letter_mod.read(blocks, agreed)
        if isinstance(got, letter_mod.Unread):
            unread.append((n, got.code))
            continue
        names |= letter_forms.persons(got)
        source = {"file_id": (ids or {}).get(p) or file_id(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        kept.append((n, source, letter_profile.measure(letter_mod.document(p), got, agreed)))
    seen: list[Measured] = []
    for n, source, measured in kept:
        values = [str(v) for obs in measured.values() for v, _ in obs]
        if letter_forms.holds_name(values, names):
            unread.append((n, "name_in_form"))
        else:
            seen.append((source, measured))
    return seen, sorted(unread)


def _unread_line(unread: list[tuple[int, str]]) -> str:
    return ", ".join(f"#{n} {code}" for n, code in unread)


def _letter_profile(seen: list[Measured], unread: list[tuple[int, str]], firm: str) -> letter_profile.LetterProfile:
    by_key: dict[tuple[tuple[str, ...] | None, ...], list[Measured]] = {}
    for src, s in seen:
        by_key.setdefault(letter_profile.core_key(s), []).append((src, s))
    prof = letter_profile.LetterProfile(type=letter_profile.TYPE, firm=firm, documents=len(seen))
    prof.unread = dict(Counter(code for _, code in unread).most_common())
    for group in sorted(by_key.values(), key=len, reverse=True):
        t = letter_profile.LetterTemplate(f"t{len(prof.templates) + 1}")
        for src, s in group:
            letter_profile.add(t, s)
            prof.sources.append({**src, "template": t.name})
        letter_profile.settle(t)
        prof.templates.append(t)
    return prof


def learn_letters(
    paths: Iterable[Path], firm: str = "", identity: Any = None, ids: dict[Path, str] | None = None
) -> letter_profile.LetterProfile:
    """The letter profile of the Word files at ``paths``. A letter the letter
    reader does not read (a file we made among them: ``starter_derived``,
    against ``identity``) is left out and counted by its reason code in the
    profile's ``unread``; fewer than half read refuses the learn, the unread
    named by position and code only. ``ids`` names each file's id in
    ``sources`` (else ``file_id``)."""
    seen, unread = _read_letters(paths, identity, ids)
    total = len(seen) + len(unread)
    if not seen or 2 * len(seen) < total:
        raise LearnError(f"{len(seen)} of {total} letters read, fewer than half; unread {_unread_line(unread)}")
    return _letter_profile(seen, unread, firm)


def _counted(t: letter_profile.LetterTemplate, name: str) -> str:
    n = list(t.counts.get(name, {}).values())
    return f"    {name}: {len(t.variants(name))} values, letters per value {n}"


def report_letters(paths: Iterable[Path], identity: Any = None) -> list[str]:
    """Counts only, never words or file names: letters read and unread, unread
    by reason code and each unread letter by its position and code, and per
    template its letter count, per field how many values its letters showed
    and how many letters showed each, and how many signers. Writes no profile."""
    seen, unread = _read_letters(paths, identity)
    out = [f"letter: {len(seen)} read, {len(unread)} unread"]
    out += [f"  unread {code}: {n}" for code, n in sorted(Counter(c for _, c in unread).items())]
    out += [f"  unread letter #{n}: {code}" for n, code in unread]
    if not seen:
        return out
    for t in _letter_profile(seen, unread, "").templates:
        assert isinstance(t, letter_profile.LetterTemplate)
        out.append(f"  template {t.name}: {t.documents} letters, {len(t.signatures)} signers")
        out += [_counted(t, name) for name in letter_profile.FIELDS if t.variants(name)]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.drafting.paper.learn")
    ap.add_argument("folder", type=Path)
    ap.add_argument("--type", required=True, dest="doc_type")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--firm", default="")
    ap.add_argument("--report", action="store_true", help="letters only: print counts, write nothing")
    a = ap.parse_args(argv)
    files = sorted(a.folder.glob("*.docx"))
    is_letter = a.doc_type == letter_profile.TYPE
    if a.report:
        if not is_letter:
            ap.error("--report reads letters only (--type letter)")
        print("\n".join(report_letters(files)))
        return 0
    if a.out is None:
        ap.error("--out is required")
    try:
        prof = learn_letters(files, a.firm) if is_letter else learn(a.doc_type, files, a.firm)
    except LearnError as e:
        print(f"not learned: {e}")
        return 1
    prof.save(a.out)
    print("\n".join(describe(prof)))
    if isinstance(prof, letter_profile.LetterProfile):
        print("\n".join(f"  unread {code}: {n}" for code, n in prof.unread.items()))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
