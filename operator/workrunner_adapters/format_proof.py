"""The $0 proof that a held kind's format checks hold what is off and pass what is the firm's: planted controls.

WHY (2026-12-10, proof 3 of #4523). Scoring each firm final against its siblings proved nothing: each
attorney keeps one file per kind of set, so a final had no sibling of its own tier, and a check that never ran
cannot fail. The falsifier is planted instead. For each final, against the tier a job of its attorney and kind
of set would take (library.pick.chosen, the final itself included, as a drafter's reference would hold it):

- the final as it is must pass strict.py's rule (format_strict) and the format check (format_check);
- each plant, one known off-format property put into a copy of it, must be flagged: a body paragraph made
  justified (strict), a body paragraph's word runs a size the firm never uses (strict), a heading's underline
  turned the other way (strict and the format check), every body paragraph's line spacing changed (strict and
  the format check). The format check reads spacing and underline only, so it is asked to flag those two.

With drafts, each saved draft is also written by the format writer against its own tier and scored, words
compared before and after.

    python -m workrunner_adapters.format_proof <examples folder> [--drafts <folder>] [--attorney <key>]

The examples folder is one kind's library as the seat names it ("example - <set type> - <attorney or firm> -
<n>.docx", seat_calls.library_name). Prints one line per final, plant and draft, and exits nonzero when any
control fails. Reads files only; writes nothing.
"""

from __future__ import annotations

import argparse
import io
import re
import sys
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# stdlib ElementTree for the reason format_check.py gives; every part is read through format_check.part().
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_apply as fa
from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents import format_strict as fs
from packs.law_ca.documents import subkinds

_W = fc.W
_NAME = re.compile(r"example - (.+?) - (.+?) - \d+\.docx$")
BODY_ROLES = (fc.BODY, fc.REQUEST_TEXT, fc.RESPONSE_TEXT)
HEADING_ROLES = (fc.REQUEST_HEADING, fc.RESPONSE_HEADING, fc.CAPS_HEADING)


@dataclass
class Final:
    name: str
    data: bytes
    set_type: str | None
    attorney: str | None


def finals(folder: Path) -> list[Final]:
    out = []
    for p in sorted(folder.glob("*.docx")):
        m = _NAME.match(p.name)
        whose = None if not m or m.group(2) == "firm" else m.group(2).casefold()
        data = p.read_bytes()
        out.append(Final(p.name, data, fs.subkind(data), whose))
    return out


def tier_of(files: list[Final], set_type: str | None, attorney: str | None) -> tuple[str | None, list[bytes]]:
    from operator_connector_sdk.library import pick  # pyright: ignore[reportMissingImports] - the jobs venv's

    tier, found = pick.chosen(files, set_type, attorney, lambda f: (f.set_type, f.attorney))
    return tier, [f.data for f in found]


def scores(data: bytes, reference: list[bytes]) -> tuple[int, int]:
    """(strict.py's offenders, the format check's findings) of one file against a tier's files."""
    bad, _first = fs.offenders(data, fs.reference(reference))
    found = fc.findings("proof.docx", data, fc.firm_uses(subkinds.same_kind(data, reference)))
    return sum(bad.values()), len(found)


# -- the plants -------------------------------------------------------------------------------------------------


def _edit(data: bytes, change: Callable[[ElementTree.Element, fc.Styles], bool]) -> bytes | None:
    """``data`` with ``change`` made to its document part, or None when it found nothing to change."""
    parts = zipfile.ZipFile(io.BytesIO(data))
    raw = fc.part(parts, fa.DOC)
    root = fc.parse(raw)
    if raw is None or root is None:
        return None
    styles = fc.styles_of(fc.parse(fc.part(parts, "word/styles.xml")))
    if not change(root, styles):
        return None
    xml = fa._serialized(raw, root, {})
    return None if xml is None else fa._zipped(parts, {fa.DOC: xml})


def _first(root: ElementTree.Element, styles: fc.Styles, roles: tuple[str, ...]) -> list[ElementTree.Element]:
    return [p for p, para in fc.roles(root, styles) if para.role in roles]


def plant_justified(root: ElementTree.Element, styles: fc.Styles) -> bool:
    body = _first(root, styles, BODY_ROLES)
    if not body:
        return False
    fa._child(fa._props(body[0], "pPr"), "jc", fa.P_ORDER).set(f"{_W}val", "both")
    return True


def plant_size(root: ElementTree.Element, styles: fc.Styles) -> bool:
    body = [p for p in _first(root, styles, BODY_ROLES) if fs.word_runs(p)]
    if not body:
        return False
    for r in fs.word_runs(body[0]):
        fa._child(fa._props(r, "rPr"), "sz", fa.R_ORDER).set(f"{_W}val", "17")
    return True


def plant_underline(root: ElementTree.Element, styles: fc.Styles) -> bool:
    walked = [(p, para) for p, para in fc.roles(root, styles) if para.role in HEADING_ROLES]
    if not walked:
        return False
    for p, para in walked:  # every heading of the role, so the check's own reading of it turns
        if para.role != walked[0][1].role:
            continue
        for r in fs.word_runs(p):
            u = fa._child(fa._props(r, "rPr"), "u", fa.R_ORDER)
            u.set(f"{_W}val", "none" if para.underline else "single")
    return True


def plant_spacing(root: ElementTree.Element, styles: fc.Styles) -> bool:
    walked = [(p, para) for p, para in fc.roles(root, styles) if para.role in BODY_ROLES]
    if not walked:
        return False
    role = walked[0][1].role
    for p, para in walked:
        if para.role == role:
            spacing = fa._child(fa._props(p, "pPr"), "spacing", fa.P_ORDER)
            spacing.set(f"{_W}line", "360" if para.spacing != 1.5 else "240")
            spacing.set(f"{_W}lineRule", "auto")
    return True


#: Each plant, and which checks must flag it.
PLANTS: dict[str, tuple[Callable[[ElementTree.Element, fc.Styles], bool], bool, bool]] = {
    "justified body paragraph": (plant_justified, True, False),
    "run size the firm never uses": (plant_size, True, False),
    "heading underline turned": (plant_underline, True, True),
    "body line spacing changed": (plant_spacing, True, True),
}


def _words(data: bytes) -> list[str]:
    """Every word of a file's document part, read through the format check's part reader (format_check.part
    refuses a DOCTYPE or an entity and caps the part's size before expat reads it)."""
    root = fc.parse(fc.part(zipfile.ZipFile(io.BytesIO(data)), fa.DOC))
    return [] if root is None else [t.text or "" for t in root.iter(f"{_W}t")]


def run(examples: Path, drafts: Path | None, attorney: str | None, say: Callable[[str], None] = print) -> int:
    """The proof; the number of controls that failed."""
    files = finals(examples)
    failed = 0
    for f in files:
        tier, ref = tier_of(files, f.set_type, f.attorney)
        strict_n, check_n = scores(f.data, ref)
        ok = strict_n == 0 and check_n == 0
        failed += not ok
        say(
            f"final {f.name} ({f.set_type}, {tier}): strict {strict_n}, format check {check_n} -> {'pass' if ok else 'FAIL'}"
        )
        for plant, (change, by_strict, by_check) in PLANTS.items():
            planted = _edit(f.data, change)
            if planted is None:
                say(f"  plant {plant}: nothing of that kind in this final")
                continue
            s, c = scores(planted, ref)
            caught = (s > 0 or not by_strict) and (c > 0 or not by_check)
            failed += not caught
            say(f"  plant {plant}: strict {s}, format check {c} -> {'flagged' if caught else 'MISSED'}")
    for d in sorted(drafts.glob("*.docx")) if drafts is not None else []:
        data = d.read_bytes()
        tier, ref = tier_of(files, fs.subkind(data), attorney)
        if not ref:
            say(f"draft {d.name}: no example of its kind for this attorney (format check alone)")
            continue
        lib, firm = fs.library(ref), fc.firm_uses(subkinds.same_kind(data, ref))
        out = fa.apply(data, firm, lib)
        s, c = scores(out, ref)
        same = _words(out) == _words(data)
        failed += bool(s or c or not same)
        say(
            f"draft {d.name} ({tier}): after the writer strict {s}, format check {c}, words {'same' if same else 'CHANGED'}"
        )
    say(f"controls failed: {failed}")
    return failed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("examples", type=Path)
    ap.add_argument("--drafts", type=Path, default=None)
    ap.add_argument("--attorney", default=None, help="the drafts' attorney key (the matter's), else the firm's")
    a = ap.parse_args(argv)
    return 1 if run(a.examples, a.drafts, a.attorney) else 0


if __name__ == "__main__":
    sys.exit(main())
