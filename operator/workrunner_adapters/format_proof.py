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
from packs.law_ca.documents import code_checks, job, propounded, reference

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

    from packs.law_ca.documents.format_tie import Example

    tier, found = pick.chosen(files, set_type, attorney, lambda f: (f.set_type, f.attorney))
    # Each marked the attorney's own as the workspace marks it (format_check.references, chosen.py's tier), so a
    # tie is settled here as the job settles it (format_tie.py).
    return tier, [Example(f.data, own=bool(attorney) and f.attorney == attorney) for f in found]


def scores(data: bytes, ref: reference.Reference) -> tuple[int, int]:
    """(strict.py's offenders, the format check's findings) of one file against its reference (reference.py,
    the one answer the job's writer and checks take)."""
    bad = fs.offenders(data, ref.lib.ref)[0] if ref.lib is not None else {}
    found = fc.findings("proof.docx", data, ref.firm) if ref.firm.settled else []
    return sum(bad.values()), len(found)


# -- the plants -------------------------------------------------------------------------------------------------


Plant = Callable[[ElementTree.Element, fc.Styles, fc.Firm], bool]


def _edit(data: bytes, change: Plant, firm: fc.Firm) -> bytes | None:
    """``data`` with ``change`` made to its document part, or None when it found nothing to change."""
    parts = zipfile.ZipFile(io.BytesIO(data))
    raw = fc.part(parts, fa.DOC)
    root = fc.parse(raw)
    if raw is None or root is None:
        return None
    styles = fc.of_file(parts, root)
    if not change(root, styles, firm):
        return None
    xml = fa._serialized(raw, root, {})
    return None if xml is None else fa._zipped(parts, {fa.DOC: xml})


def _first(root: ElementTree.Element, styles: fc.Styles, roles: tuple[str, ...]) -> list[ElementTree.Element]:
    return [p for p, para in fc.roles(root, styles) if para.role in roles]


def plant_justified(root: ElementTree.Element, styles: fc.Styles, _firm: fc.Firm) -> bool:
    body = _first(root, styles, BODY_ROLES)
    if not body:
        return False
    fa._child(fa._props(body[0], "pPr"), "jc", fa.P_ORDER).set(f"{_W}val", "both")
    return True


def plant_size(root: ElementTree.Element, styles: fc.Styles, _firm: fc.Firm) -> bool:
    body = [p for p in _first(root, styles, BODY_ROLES) if fs.word_runs(p)]
    if not body:
        return False
    for r in fs.word_runs(body[0]):
        fa._child(fa._props(r, "rPr"), "sz", fa.R_ORDER).set(f"{_W}val", "17")
    return True


def _settled_role(
    root: ElementTree.Element, styles: fc.Styles, firm: fc.Firm, roles: tuple[str, ...], prop: str
) -> tuple[str, list[tuple[ElementTree.Element, fc.Para]]] | None:
    """The first role of ``roles`` the final has whose ``prop`` the tier settles, with its paragraphs: the check
    reads only what the examples settle (format_check.firm_uses), so a plant elsewhere asks of it nothing it
    claims (proof 4 of #4523: three plants went into a role the tier left unsettled)."""
    walked = fc.roles(root, styles)
    for role in roles:
        members = [(p, para) for p, para in walked if para.role == role]
        if members and (role, prop) in firm.settled:
            return role, members
    return None


def plant_underline(root: ElementTree.Element, styles: fc.Styles, firm: fc.Firm) -> bool:
    found = _settled_role(root, styles, firm, HEADING_ROLES, fc.UNDERLINE)
    if found is None:
        return False
    role, members = found
    turned = "none" if firm.settled[(role, fc.UNDERLINE)] else "single"
    for p, _para in members:  # every heading of the role, so the check's own reading of it turns
        for r in fs.word_runs(p):
            fa._child(fa._props(r, "rPr"), "u", fa.R_ORDER).set(f"{_W}val", turned)
    return True


def plant_spacing(root: ElementTree.Element, styles: fc.Styles, firm: fc.Firm) -> bool:
    found = _settled_role(root, styles, firm, BODY_ROLES, fc.SPACING)
    if found is None:
        return False
    role, members = found
    line = "240" if firm.settled[(role, fc.SPACING)] != 1.0 else "480"  # a spacing the tier does not settle
    for p, _para in members:
        spacing = fa._child(fa._props(p, "pPr"), "spacing", fa.P_ORDER)
        spacing.set(f"{_W}line", line)
        spacing.set(f"{_W}lineRule", "auto")
    return True


#: Each plant, and which checks must flag it.
PLANTS: dict[str, tuple[Plant, bool, bool]] = {
    "justified body paragraph": (plant_justified, True, False),
    "run size the firm never uses": (plant_size, True, False),
    "heading underline turned": (plant_underline, True, True),
    "body line spacing changed": (plant_spacing, True, True),
}


def _labels(data: bytes) -> tuple[int, ...]:
    """Every request label a file shows, as the propounded check reads them (rendered labels included)."""
    made = propounded.made(code_checks.paragraphs(data) or [])
    return made.labels if made is not None else ()


def _words(data: bytes) -> list[str]:
    """Every word of a file's document part, read through the format check's part reader (format_check.part
    refuses a DOCTYPE or an entity and caps the part's size before expat reads it)."""
    root = fc.parse(fc.part(zipfile.ZipFile(io.BytesIO(data)), fa.DOC))
    return [] if root is None else [t.text or "" for t in root.iter(f"{_W}t")]


def why_left(data: bytes, lib: fs.Library, firm: fc.Firm) -> list[str]:
    """For each role and property the format check still holds after the writer: what the draft's paragraphs
    carry, what the tier settles, and what the writer had to copy from (formatting only, no words)."""
    parts = zipfile.ZipFile(io.BytesIO(data))
    root = fc.parse(fc.part(parts, fa.DOC))
    if root is None:
        return ["the draft cannot be read"]
    styles = fc.of_file(parts, root)
    walked = fc.roles(root, styles)
    out = []
    for role, prop in fc.off([para for _p, para in walked], firm):
        members = [(p, para) for p, para in walked if para.role == role]
        have = sorted({str(para.spacing if prop == fc.SPACING else para.underline) for _p, para in members})
        entries = [e for e in lib.entries if e.fc_role == role]
        settled = [
            e for e in entries if (e.spacing if prop == fc.SPACING else e.underline) == firm.settled[(role, prop)]
        ]
        usable = [e for e in settled if fs._usable(e, styles)]
        p_prs = sorted({fs.clean(p.find(f"{_W}pPr"), {})[:80] for p, _para in members})[:3]
        out.append(
            f"{role} {prop}: {len(members)} paragraphs carry {have}, the tier settles {firm.settled[(role, prop)]}; "
            f"firm paragraphs of the role {len(entries)}, with the settled value {len(settled)}, usable in the "
            f"draft {len(usable)}; the draft's paragraph formatting {p_prs}"
        )
    return out


def run(examples: Path, drafts: Path | None, attorney: str | None, say: Callable[[str], None] = print) -> int:
    """The proof; the number of controls that failed."""
    files = finals(examples)
    failed = 0
    for f in files:
        tier, ref = tier_of(files, f.set_type, f.attorney)
        mine = reference.References(ref, held=True).of(f.data)
        strict_n, check_n = scores(f.data, mine)
        ok = strict_n == 0 and check_n == 0
        failed += not ok
        say(
            f"final {f.name} ({f.set_type}, {tier}): strict {strict_n}, format check {check_n} -> {'pass' if ok else 'FAIL'}"
        )
        firm = mine.firm
        for plant, (change, by_strict, by_check) in PLANTS.items():
            planted = _edit(f.data, change, firm)
            if planted is None:
                say(f"  plant {plant}: nothing of that kind, or nothing the tier settles, in this final")
                continue
            s, c = scores(planted, mine)
            caught = (s > 0 or not by_strict) and (c > 0 or not by_check)
            failed += not caught
            say(f"  plant {plant}: strict {s}, format check {c} -> {'flagged' if caught else 'MISSED'}")
    names = sorted(p.name for p in drafts.glob("*.docx")) if drafts is not None else []
    for d in [drafts / n for n in job.filed_documents(names)] if drafts is not None else []:  # never the notes
        data = d.read_bytes()
        tier, ref = tier_of(files, fs.subkind(data), attorney)
        if not ref:  # a draft the proof cannot score proves nothing: a failed control, never a pass
            failed += 1
            say(f"draft {d.name} ({fs.subkind(data)}): no example in the falling order -> UNSCORED")
            continue
        mine = reference.References(ref, held=True).of(data)
        lib, firm = mine.lib, mine.firm
        if lib is None:
            failed += 1
            say(f"draft {d.name} ({fs.subkind(data)}): its reference holds no example strict.py can read -> UNSCORED")
            continue
        out = fa.apply(data, firm, lib)
        s, c = scores(out, mine)
        same = _words(out) == _words(data)
        # A draft whose labels are shown another way than its example's (Word's numbering against typed words)
        # is held by strict.py's rule, never converted: correct when every label is kept and nothing else is
        # off (reference.structure_differs; the job sends it back to the drafter once, with that reason).
        if s and not c and same and reference.structure_differs(out, mine) and _labels(out) == _labels(data):
            say(f"draft {d.name} ({tier}): after the writer strict {s}, labels kept -> HELD-STRUCTURE")
            continue
        failed += bool(s or c or not same)
        say(
            f"draft {d.name} ({tier}): after the writer strict {s}, format check {c}, words {'same' if same else 'CHANGED'}"
        )
        for line in why_left(out, lib, firm) if c else []:
            say(f"  left: {line}")
    say(f"controls failed: {failed}")
    return failed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("examples", type=Path)
    ap.add_argument("--drafts", type=Path, default=None)
    ap.add_argument("--attorney", default=None, help="the drafts' attorney key (the matter's), else the firm's")
    a = ap.parse_args(argv)
    # The library keys an attorney by the name folded (library.caller.attorney_key): "Lee Park" is "lee park".
    attorney = " ".join(a.attorney.split()).casefold() if a.attorney else None
    return 1 if run(a.examples, a.drafts, attorney) else 0


if __name__ == "__main__":
    sys.exit(main())
