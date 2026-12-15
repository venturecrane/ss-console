"""What Word shows at the start of a numbered paragraph: its list level's text, resolved, and its underline.

WHY (2026-12-10, proof 4 of #4523). Three of a firm's propounded sets number their requests with Word's
own list numbering: the request paragraph carries a numPr, and its level's text in word/numbering.xml is
"REQUEST FOR ADMISSION NO. %1:", underlined in the level's run properties. No label sits in the paragraph's
runs, so every reader that recognized a paragraph by its words (the set's kind, its request count, the
format check's roles) saw a request with no label. Every such reader now reads the label Word shows
(code_checks.paragraphs, format_check.roles), from this one place.

THE LABEL. For each paragraph with a list number (numId not 0), in document order: the level's counter
(its start, then one more for each paragraph of that list at that level; a paragraph at a shallower level
resets the deeper ones), and the level's text with each %n replaced by level n's counter in its format
(decimal, letters, roman). A paragraph's numbering from its style is not read here: the firm's sets put it
on the paragraph. A bullet's text is its own symbol.

The standard library only; numbering.xml is untrusted, and is read and parsed only through word_parts.py.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

# ElementTree for its types only: every part is read and parsed by word_parts.py, the one guarded reader.
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents.word_parts import parse

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PART = "word/numbering.xml"
_NUM_PR = re.compile(r"<w:numPr>(.*?)</w:numPr>", re.DOTALL)
_NUM_ID = re.compile(r'<w:numId\s+w:val="(\d+)"')
_ILVL = re.compile(r'<w:ilvl\s+w:val="(\d+)"')
_COUNTER = re.compile(r"%([1-9])")
#: Where a label ends and the paragraph's own words begin, as Word's default tab after a number shows it.
GAP = "\t"


@dataclass(frozen=True)
class Level:
    start: int
    fmt: str
    text: str
    underline: bool | None  # the level's own run properties: None when they say nothing


@dataclass(frozen=True)
class Label:
    text: str
    underline: bool | None


Key = tuple[str | None, int]


def _val(el: ElementTree.Element | None, tag: str) -> str | None:
    found = el.find(f"{_W}{tag}") if el is not None else None
    return found.get(f"{_W}val") if found is not None else None


def _level(lvl: ElementTree.Element) -> Level:
    start = _val(lvl, "start")
    r_pr = lvl.find(f"{_W}rPr")
    u = _val(r_pr, "u") if r_pr is not None and r_pr.find(f"{_W}u") is not None else None
    underline = None if u is None else u not in ("none", "0", "false", "off")
    return Level(
        int(start) if start and start.isdigit() else 1,
        _val(lvl, "numFmt") or "decimal",
        _val(lvl, "lvlText") or "",
        underline,
    )


def levels(numbering_xml: bytes | None) -> dict[str, dict[int, Level]]:
    """Each list number's levels, its num's overrides applied, from the numbering part as word_parts.part gave
    it (refused already when it declares a DOCTYPE or an entity, or is too large); {} for none."""
    root = parse(numbering_xml)
    if root is None:
        return {}
    abstracts = {
        a.get(f"{_W}abstractNumId"): {int(lvl.get(f"{_W}ilvl") or 0): _level(lvl) for lvl in a.findall(f"{_W}lvl")}
        for a in root.findall(f"{_W}abstractNum")
    }
    out: dict[str, dict[int, Level]] = {}
    for num in root.findall(f"{_W}num"):
        ref = num.find(f"{_W}abstractNumId")
        lv = dict(abstracts.get(ref.get(f"{_W}val") if ref is not None else None) or {})
        for over in num.findall(f"{_W}lvlOverride"):
            at = int(over.get(f"{_W}ilvl") or 0)
            whole = over.find(f"{_W}lvl")
            if whole is not None:
                lv[at] = _level(whole)
            start = _val(over, "startOverride")
            if start and start.isdigit() and at in lv:
                old = lv[at]
                lv[at] = Level(int(start), old.fmt, old.text, old.underline)
        out[num.get(f"{_W}numId") or ""] = lv
    return out


def _roman(n: int) -> str:
    out = ""
    for value, mark in (
        (1000, "m"),
        (900, "cm"),
        (500, "d"),
        (400, "cd"),
        (100, "c"),
        (90, "xc"),
        (50, "l"),
        (40, "xl"),
        (10, "x"),
        (9, "ix"),
        (5, "v"),
        (4, "iv"),
        (1, "i"),
    ):
        while n >= value:
            out, n = out + mark, n - value
    return out


def _letters(n: int) -> str:
    return chr(ord("a") + (n - 1) % 26) * ((n - 1) // 26 + 1)


def shown(n: int, fmt: str) -> str:
    """A counter as Word shows it in a level's format."""
    return {
        "upperLetter": _letters(n).upper(),
        "lowerLetter": _letters(n),
        "upperRoman": _roman(n).upper(),
        "lowerRoman": _roman(n),
        "decimalZero": f"{n:02d}",
    }.get(fmt, str(n))


def labels(keys: Iterable[Key], lists: dict[str, dict[int, Level]]) -> list[Label | None]:
    """Each paragraph's label, in document order, from its (numId, level): None for a paragraph with none."""
    counters: dict[str, dict[int, int]] = {}
    out: list[Label | None] = []
    for num, ilvl in keys:
        lv = lists.get(num or "")
        if not num or num == "0" or not lv or ilvl not in lv:
            out.append(None)
            continue
        mine = counters.setdefault(num, {})
        mine[ilvl] = mine.get(ilvl, lv[ilvl].start - 1) + 1
        for deeper in [k for k in mine if k > ilvl]:
            del mine[deeper]

        def sub(m: re.Match[str], mine: dict[int, int] = mine, lv: dict[int, Level] = lv) -> str:
            at = int(m.group(1)) - 1
            level = lv.get(at)
            return shown(mine.get(at, level.start if level else 1), level.fmt if level else "decimal")

        level = lv[ilvl]
        text = level.text if level.fmt == "bullet" else _COUNTER.sub(sub, level.text)
        out.append(Label(text, level.underline))
    return out


def chunk_key(paragraph_xml: str) -> Key:
    """A paragraph's (numId, level), from its XML as text (code_checks.paragraphs reads it so)."""
    found = _NUM_PR.search(paragraph_xml)
    if found is None:
        return (None, 0)
    num, lvl = _NUM_ID.search(found.group(1)), _ILVL.search(found.group(1))
    return (num.group(1) if num else None, int(lvl.group(1)) if lvl else 0)


def element_key(p: ElementTree.Element) -> Key:
    """A paragraph's (numId, level), from its own properties."""
    num_pr = p.find(f"{_W}pPr/{_W}numPr")
    if num_pr is None:
        return (None, 0)
    lvl = _val(num_pr, "ilvl")
    return (_val(num_pr, "numId"), int(lvl) if lvl and lvl.isdigit() else 0)


def of_root(root: ElementTree.Element, numbering_xml: bytes | None) -> dict[int, Label]:
    """Each numbered paragraph's label under ``root`` (a parsed document part), by the paragraph's id()."""
    lists = levels(numbering_xml)
    if not lists:
        return {}
    paras = list(root.iter(f"{_W}p"))
    return {id(p): lab for p, lab in zip(paras, labels((element_key(p) for p in paras), lists), strict=True) if lab}


__all__ = ["GAP", "Label", "Level", "chunk_key", "element_key", "labels", "levels", "of_root", "shown"]
