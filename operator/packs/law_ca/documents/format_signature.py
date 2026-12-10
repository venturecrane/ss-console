"""Each paragraph's own formatting, as the firm writes that kind of paragraph: code's check, and what code writes.

WHY (2026-12-10). The $0 proof of the firm-format writer (format_apply.py) on the firm's propounded sets
found all eight drafted documents delivered, yet every one failed a per-paragraph test the firm's own
hand-corrected sets pass: almost every offender in the closing block after the requests (exact line
spacing, justified, a smaller font, yellow highlight, keep with next, a deep left indent, an italic run), the
caps lines there centred and indented, caption lines missing their spacing, blank paragraphs carrying stray
run properties. The spacing-and-underline check (format_check.py) reads none of that, and stops at the
closing.

THE RULE. A paragraph's signature is its own paragraph properties (pPr) and each text run's own run
properties (rPr), direct formatting only, never what a style gives. Every body paragraph (tables left out)
is given a role by format_check's walk over the whole document (``whole``: the closing block and blank
paragraphs too). A draft's paragraph keeps the firm's formatting when its pPr signature occurs among the
firm's examples' paragraphs of the same role, and each of its text runs' (pPr, rPr) pair occurs there too. A
role the examples never show is not checked. ``same`` is the one comparison, kept small and alone so it can
be matched exactly to the proof's rule.

The standard library only, as format_check.py.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

# stdlib ElementTree for the reason format_check.py gives; every part is read through format_check.part().
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_check as fc

_W = fc.W
#: Never part of a signature: a section break and numbering are the document's structure, tracked changes
#: are history, proofing marks are invisible. Each is kept as drafted when code writes the firm's formatting.
KEEP = ("sectPr", "pPrChange", "numPr", "rPrChange", "lang", "noProof")
Sig = tuple[Any, ...]


def _node(el: ElementTree.Element) -> Sig:
    attrs = tuple(sorted((k[len(_W) :], v) for k, v in el.attrib.items() if k.startswith(_W)))
    return (el.tag[len(_W) :], attrs, signature(el))


def signature(props: ElementTree.Element | None) -> Sig:
    """A pPr's or rPr's own properties, order aside: each child of Word's namespace, its attributes and its
    own children; KEEP and other namespaces' left out. No element is the empty signature."""
    if props is None:
        return ()
    kids = [c for c in props if c.tag.startswith(_W) and c.tag[len(_W) :] not in KEEP]
    return tuple(sorted(_node(c) for c in kids))


def same(mine: Sig, firms: Iterable[Sig]) -> bool:
    """The one comparison: a signature keeps the firm's formatting when the firm writes the same."""
    return mine in set(firms)


def text_runs(p: ElementTree.Element) -> list[ElementTree.Element]:
    """The paragraph's runs that carry words (a run of spaces alone carries none)."""
    return [r for r in p.iter(f"{_W}r") if any((t.text or "").strip() for t in r.iter(f"{_W}t"))]


def nearest(mine: Sig, pool: Counter[Sig], usable: Callable[[Sig], bool]) -> Sig | None:
    """The firm's signature to write in place of ``mine``: the one the firm uses most, and among those used
    as often, the one sharing most with ``mine`` (every one of them is the firm's own); None when none can
    be written."""
    have = set(mine)

    def rank(sig: Sig) -> tuple[int, int, str]:
        return (-pool[sig], len(set(sig) - have) - len(set(sig) & have), repr(sig))

    found = sorted((sig for sig in pool if usable(sig)), key=rank)
    return found[0] if found else None


def _sig_p(p: ElementTree.Element) -> Sig:
    return signature(p.find(f"{_W}pPr"))


def _sig_r(r: ElementTree.Element) -> Sig:
    return signature(r.find(f"{_W}rPr"))


@dataclass
class Shapes:
    """The firm's examples' signatures by role, and one element of each to write from."""

    paras: dict[str, Counter[Sig]] = field(default_factory=dict)
    runs: dict[str, dict[Sig, Counter[Sig]]] = field(default_factory=dict)  # role, then pPr, then rPr
    p_made: dict[Sig, ElementTree.Element | None] = field(default_factory=dict)
    r_made: dict[Sig, ElementTree.Element | None] = field(default_factory=dict)


def walk(data: bytes) -> tuple[ElementTree.Element, fc.Styles, list[tuple[ElementTree.Element, fc.Para]]] | None:
    """A Word file's document part, styles and whole-document role walk, or None when it cannot be read."""
    read = fc.read_word(data)
    return None if read is None else (*read, fc.roles(*read, whole=True))


def shapes(examples: Iterable[bytes]) -> Shapes:
    """Every signature the firm's examples use, by role."""
    out = Shapes()
    for data in examples:
        read = walk(data)
        for p, para in read[2] if read is not None else []:
            psig = _sig_p(p)
            out.paras.setdefault(para.role, Counter())[psig] += 1
            out.p_made.setdefault(psig, p.find(f"{_W}pPr"))
            by_p = out.runs.setdefault(para.role, {}).setdefault(psig, Counter())
            for r in text_runs(p):
                rsig = _sig_r(r)
                by_p[rsig] += 1
                out.r_made.setdefault(rsig, r.find(f"{_W}rPr"))
    return out


def offenders(walked: list[tuple[ElementTree.Element, fc.Para]], firm: Shapes) -> dict[str, list[str]]:
    """Each role's paragraphs whose own formatting the firm never writes, by the item each is under."""
    off: dict[str, list[str]] = {}
    for p, para in walked:
        if para.role not in firm.paras:
            continue  # a role the examples never show: not checked
        psig = _sig_p(p)
        runs = firm.runs[para.role].get(psig, Counter())
        if not same(psig, firm.paras[para.role]) or any(not same(_sig_r(r), runs) for r in text_runs(p)):
            off.setdefault(para.role, []).append(para.item or "the opening")
    return off


SAY = (
    "The {role} at {where} carry paragraph or run formatting (spacing, indents, alignment, keep with next, "
    "font size, highlight, italics or underline set on the paragraph or its words) that the firm's finished "
    "examples never set on that kind of paragraph. Give each paragraph exactly the pPr and rPr of the same "
    "kind of paragraph in the firm's example in examples/, and nothing more."
)


def findings(file: str, data: bytes, firm: Shapes) -> list[dict[str, Any]]:
    """One finding per role of a drafted Word file whose paragraphs differ from the firm's signatures."""
    read = walk(data)
    off = offenders(read[2], firm) if read is not None else {}
    out = []
    for role, items in off.items():
        named = list(dict.fromkeys(items))
        more = f" and {len(named) - fc.NAMED} more" if len(named) > fc.NAMED else ""
        where = "; ".join(named[: fc.NAMED]) + more
        out.append(
            {"file": file, "request": None, "code": fc.CODE, "rule": None, "say": SAY.format(role=role, where=where)}
        )
    return out


def document_findings(documents: list[dict[str, Any]], read: Any, examples: list[bytes]) -> list[dict[str, Any]]:
    """Code's signature findings on every made Word file; ``read(ref)`` gives a file's bytes."""
    firm = shapes(examples)
    if not firm.paras:
        return []
    return [
        f
        for d in documents
        if str(d.get("name", "")).lower().endswith(".docx")
        for f in findings(str(d["name"]), read(d), firm)
    ]
