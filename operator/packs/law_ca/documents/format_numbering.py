"""A list paragraph's numbering, read by its definition rather than by the number one file gives it.

WHY (2026-12-10, the proof of #4523). A list paragraph names its list by ``w:numId``, a number each Word file
assigns its own lists in word/numbering.xml: the same list in two files has two numbers, and one number in
two files may be two different lists. Compared as written (strict.py's rule) every list paragraph of a memo
differs from every other memo's; copied as written (the writer, format_strict.write), a draft's list paragraph
points at a number its own numbering.xml does not define, or defines as another list, and its list breaks.

So a numId is read as its definition: the abstractNum it points at, level by level (start, format, level
text, alignment, indents, the level's own run properties), with the num's level overrides applied and every
file-local value left out (rsid, nsid, tmpl, tplc, the abstractNum's own id). Two files whose lists look the
same carry the same key. The writer maps a copied paragraph's number to the draft's own number for that
definition, and adds the definition to the draft's numbering.xml when the draft has none like it.

The standard library only, as format_check.py; every part is read through format_check.part().
"""

from __future__ import annotations

import copy
import hashlib
import zipfile
from dataclasses import dataclass, field

# stdlib ElementTree for the reason format_check.py gives; every part is read through format_check.part().
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_check as fc

_W = fc.W
PART = "word/numbering.xml"
#: File-local attributes and children a definition is read without.
_LOCAL_ATTRS = ("tplc", "tentative")
_LOCAL_CHILDREN = ("nsid", "tmpl", "name")
NONE = "0"  # numId 0: no list


@dataclass
class Definition:
    """One list as a file defines it: its key, and its own abstractNum and num to copy into another file."""

    key: str
    abstract: ElementTree.Element
    num: ElementTree.Element


def _w(tag: str) -> str:
    return f"{_W}{tag}"


def _local(el: ElementTree.Element) -> ElementTree.Element:
    el = copy.deepcopy(el)
    for x in el.iter():
        for a in [a for a in x.attrib if "rsid" in a or a.rsplit("}", 1)[-1] in _LOCAL_ATTRS]:
            del x.attrib[a]
    for parent in list(el.iter()):
        for child in [c for c in parent if c.tag in {_w(t) for t in _LOCAL_CHILDREN}]:
            parent.remove(child)
    return el


def _levels(abstract: ElementTree.Element, num: ElementTree.Element) -> list[ElementTree.Element]:
    """The abstractNum's levels with the num's overrides applied (a whole level, or its start)."""
    levels = {lvl.get(_w("ilvl")): _local(lvl) for lvl in abstract.findall(_w("lvl"))}
    for over in num.findall(_w("lvlOverride")):
        at = over.get(_w("ilvl"))
        whole = over.find(_w("lvl"))
        if whole is not None:
            levels[at] = _local(whole)
        start = over.find(_w("startOverride"))
        if start is not None and at in levels:
            lvl = levels[at]
            old = lvl.find(_w("start"))
            if old is None:
                old = ElementTree.SubElement(lvl, _w("start"))
            old.set(_w("val"), start.get(_w("val")) or "0")
    return [levels[k] for k in sorted(levels, key=lambda k: int(k or 0))]


def _key(abstract: ElementTree.Element, num: ElementTree.Element) -> str:
    link = abstract.find(_w("numStyleLink"))
    if link is not None:  # a list defined by a numbering style: the style names it
        return "style:" + (link.get(_w("val")) or "")
    canon = "".join(ElementTree.tostring(lvl, encoding="unicode") for lvl in _levels(abstract, num))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


@dataclass
class Numbering:
    """A file's numbering part: each numId's definition, and the part itself for a draft code adds to."""

    root: ElementTree.Element | None = None
    raw: bytes | None = None
    by_id: dict[str, Definition] = field(default_factory=dict)
    changed: bool = False

    @classmethod
    def of(cls, parts: zipfile.ZipFile) -> Numbering:
        raw = fc.part(parts, PART) if PART in parts.namelist() else None
        root = fc.parse(raw)
        found = cls(root, raw if root is not None else None)
        found._index()
        return found

    def _index(self) -> None:
        self.by_id = {}
        if self.root is None:
            return
        abstracts = {a.get(_w("abstractNumId")): a for a in self.root.findall(_w("abstractNum"))}
        for num in self.root.findall(_w("num")):
            ref = num.find(_w("abstractNumId"))
            abstract = abstracts.get(ref.get(_w("val")) if ref is not None else None)
            if abstract is not None:
                self.by_id[num.get(_w("numId")) or ""] = Definition(_key(abstract, num), abstract, num)

    def keys(self) -> dict[str, str]:
        """Each numId this file defines, as its definition's key."""
        return {n: d.key for n, d in self.by_id.items()}

    def id_for(self, wanted: Definition) -> str:
        """This file's numId for ``wanted``'s list: one it defines alike, or a new one added for it."""
        same = sorted((n for n, d in self.by_id.items() if d.key == wanted.key), key=lambda n: int(n or 0))
        if same:
            return same[0]
        if self.root is None:
            self.root = ElementTree.Element(_w("numbering"))
        abstract_id = str(1 + max((int(a.get(_w("abstractNumId")) or 0) for a in self._all("abstractNum")), default=-1))
        num_id = str(1 + max((int(n.get(_w("numId")) or 0) for n in self._all("num")), default=0))
        abstract = _local(wanted.abstract)  # its own nsid dropped: Word gives the copy its own list
        abstract.set(_w("abstractNumId"), abstract_id)
        num = ElementTree.Element(_w("num"), {_w("numId"): num_id})
        ElementTree.SubElement(num, _w("abstractNumId"), {_w("val"): abstract_id})
        for over in wanted.num.findall(_w("lvlOverride")):
            num.append(copy.deepcopy(over))
        # Word's order: every abstractNum before every num.
        at = next((i for i, c in enumerate(self.root) if c.tag == _w("num")), len(self.root))
        self.root.insert(at, abstract)
        self.root.append(num)
        self.by_id[num_id] = Definition(wanted.key, abstract, num)
        self.changed = True
        return num_id

    def _all(self, tag: str) -> list[ElementTree.Element]:
        return self.root.findall(_w(tag)) if self.root is not None else []
