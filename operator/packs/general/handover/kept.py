"""What a look-only change to a Word file must leave as it was, and what a reader can see of its look (conform.py).

A request for another look may touch any of it: margins, borders, column widths, a header's styling, the style sheet.
So the proof does not list what may change. It reads, from each of the two files, what the reader is told
(:class:`Kept`), and whatever else differs is look:

* ``words``: every paragraph's words in order, in the body, its tables and text boxes, each section's headers and
  footers, the foot and end notes, with field instructions, the notes' marks, and the number a list gives it. A word
  made hidden, or a letter whose picture font is taken away, reads as another word;
* ``marks``: the tracked changes and the comments, each where it stands;
* ``links``: every link's target and where it stands, and every bookmark a link or a reference may go to;
* ``images``: every picture, chart and embedded object, by its bytes;
* ``others``: every part of the package that is none of these and no part of the look, by its content.

How words are split into runs, blank paragraphs, tabs and line breaks used as space are look. A list's number is
held by what decides it (the list's own definition down to the paragraph's level, and the paragraph's place in it),
not worked out, so a list pointed at a copy of its definition is refused when the copy numbers in another way only.

Standard library only; every part is parsed through word_parts.py's rule (no DOCTYPE, no entity).
"""

from __future__ import annotations

import hashlib
import posixpath
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

# stdlib ElementTree because the jobs venv carries no defusedxml: a part declaring a DOCTYPE or an entity is never
# parsed (word_parts.declares_nothing) and conform.py reads no part past its size limit.
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents.word_parts import declares_nothing, parse

Element = ElementTree.Element
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
DOCUMENT, STYLES, SETTINGS = "word/document.xml", "word/styles.xml", "word/settings.xml"
NUMBERING, CONTENT_TYPES = "word/numbering.xml", "[Content_Types].xml"
NOTES = ("word/footnotes.xml", "word/endnotes.xml")
COMMENTS = "word/comments.xml"
#: Parts that are look, or say nothing to a reader: everything in them may differ.
LOOK_PARTS = (STYLES, SETTINGS, NUMBERING, CONTENT_TYPES, "word/webSettings.xml", "word/fontTable.xml",
              "word/stylesWithEffects.xml")  # fmt: skip
LOOK_FOLDERS = ("docProps/", "word/theme/", "word/fonts/")
#: How the names of Word's picture fonts begin: a letter typed in one is a mark on the page, not that letter.
PICTURES = ("symbol", "wingdings", "webdings", "zapf")
OFF = ("0", "false", "off")
#: A tracked change around content, and the two whose words are no longer the document's.
TRACKED = ("ins", "del", "moveFrom", "moveTo")
GONE = ("del", "moveFrom")
PROPERTIES = ("pPr", "rPr", "tblPr", "trPr", "tcPr", "tblGrid", "sdtPr", "tblPrEx")


class Unreadable(ValueError):
    """A part code must read and cannot."""


@dataclass
class Kept:
    words: list[str] = field(default_factory=list)
    marks: list[tuple[object, ...]] = field(default_factory=list)
    links: list[tuple[object, ...]] = field(default_factory=list)
    images: list[tuple[object, ...]] = field(default_factory=list)
    others: list[tuple[object, ...]] = field(default_factory=list)


def _name(el: Element) -> str:
    """An element's name without its namespace; a Word element's alone, since other vocabularies share names."""
    return el.tag[len(W) :] if isinstance(el.tag, str) and el.tag.startswith(W) else ""


def _val(el: Element | None, tag: str) -> str | None:
    found = el.find(f"{W}{tag}") if el is not None else None
    return None if found is None else found.get(f"{W}val", "1")


def _on(value: str | None) -> bool:
    return value is not None and value.lower() not in OFF


class Package:
    """One Word file's parts, read once."""

    def __init__(self, parts: dict[str, bytes]) -> None:
        self.parts = parts
        self._trees: dict[str, Element | None] = {}
        self.styles = {str(s.get(f"{W}styleId")): s for s in self.all(STYLES, "style")}
        self.defaults = {s.get(f"{W}type"): str(s.get(f"{W}styleId")) for s in self.styles.values()
                         if _on(s.get(f"{W}default"))}  # fmt: skip
        self.reached: set[str] = set()  # the parts a link or a picture leads to

    def tree(self, name: str) -> Element | None:
        """A part's root, None for one the file does not hold; Unreadable for one that is not XML code can read."""
        if name not in self._trees:
            data = self.parts.get(name)
            root = parse(data) if data is not None and declares_nothing(data) else None
            if data is not None and root is None:
                raise Unreadable(name)
            self._trees[name] = root
        return self._trees[name]

    def all(self, name: str, tag: str) -> list[Element]:
        root = self.tree(name)
        return root.findall(f"{W}{tag}") if root is not None else []

    def relations(self, part: str) -> dict[str, tuple[str, str, bool]]:
        """A part's relationships: each id's (type, target, whether it is outside the file)."""
        folder, name = posixpath.split(part)
        root = self.tree(posixpath.join(folder, "_rels", f"{name}.rels"))
        out = {}
        for el in root if root is not None else ():
            outside, target = el.get("TargetMode") == "External", el.get("Target") or ""
            if not outside:
                target = posixpath.normpath(posixpath.join("/", folder, target)).lstrip("/")
            out[str(el.get("Id"))] = ((el.get("Type") or "").rpartition("/")[2], target, outside)
        return out

    def content(self, name: str, seen: tuple[str, ...] = ()) -> tuple[object, ...]:
        """What a part holds, however it was written out, with what it leads to in its turn."""
        self.reached.add(name)
        data = self.parts.get(name, b"")
        if name.endswith((".xml", ".rels")):
            root = self.tree(name)
            data = canonical(root).encode("utf-8") if root is not None else b""
        leads = [] if name in seen else [
            (kind, target if outside else self.content(target, (*seen, name)))
            for kind, target, outside in self.relations(name).values()
        ]  # fmt: skip
        return (hashlib.sha256(data).hexdigest(), tuple(sorted(leads, key=repr)))

    def chain(self, style: str | None) -> Iterator[Element]:
        """A style and every style it is based on, nearest first."""
        seen: set[str] = set()
        while style and style not in seen and style in self.styles:
            seen.add(style)
            yield self.styles[style]
            style = _val(self.styles[style], "basedOn")


def canonical(root: Element) -> str:
    """An element's XML in the one form every way of writing it has (C14N)."""
    return ElementTree.canonicalize(ElementTree.tostring(root, encoding="unicode"))


# -- the numbers lists give ---------------------------------------------------------------------------------------


class Lists:
    """What decides the number of each numbered paragraph, in document order."""

    def __init__(self, package: Package) -> None:
        self.package = package
        root = package.tree(NUMBERING)
        found = list(root) if root is not None else []
        self.abstracts = {a.get(f"{W}abstractNumId"): a for a in found if _name(a) == "abstractNum"}
        self.nums = {n.get(f"{W}numId"): n for n in found if _name(n) == "num"}
        self.order: dict[tuple[str, str | None], int] = {}  # each list met, as 1st, 2nd...: its id is look

    def number(self, p: Element) -> str:
        """What decides the number of ``p``, or "" for a paragraph with none."""
        num, level = self._of(p)
        held = self.nums.get(num)
        if held is None:
            return ""
        base = _val(held, "abstractNumId")
        levels = [lvl for lvl in self._levels(base) if int(lvl.get(f"{W}ilvl") or 0) <= level]
        own = [o for o in held.findall(f"{W}lvlOverride") if int(o.get(f"{W}ilvl") or 0) <= level]
        said = [self._says(x) for x in [*levels, *own]]
        places = [self.order.setdefault(key, len(self.order)) for key in (("list", base), ("num", num))]
        return f"[number {places} {level} {said}]"

    def _of(self, p: Element) -> tuple[str | None, int]:
        """A paragraph's list and level: its own, else its style's."""
        own = p.find(f"{W}pPr/{W}numPr")
        num, level = _val(own, "numId"), _val(own, "ilvl")
        if num is None:
            style = _val(p.find(f"{W}pPr"), "pStyle") or self.package.defaults.get("paragraph")
            for s in self.package.chain(style):
                theirs = s.find(f"{W}pPr/{W}numPr")
                if (num := _val(theirs, "numId")) is not None:
                    level = level or _val(theirs, "ilvl") or self._level_of(num, str(s.get(f"{W}styleId")))
                    break
        return num, int(level) if level and level.isdigit() else 0

    def _level_of(self, num: str, style: str) -> str | None:
        """The level of a list that a style numbers, as the list's own definition names it."""
        levels = self._levels(_val(self.nums.get(num), "abstractNumId"))
        return next((lvl.get(f"{W}ilvl") for lvl in levels if _val(lvl, "pStyle") == style), None)

    def _levels(self, base: str | None) -> list[Element]:
        held = self.abstracts.get(base)
        return held.findall(f"{W}lvl") if held is not None else []

    @staticmethod
    def _says(level: Element) -> str:
        """A level's definition without its look."""
        bullet = any(x.get(f"{W}val") == "bullet" for x in level.iter(f"{W}numFmt"))  # its symbol is look
        told = ("numFmt",) if bullet else ("start", "numFmt", "lvlText", "lvlRestart", "isLgl", "startOverride")
        return str([level.get(f"{W}ilvl"), *((_name(x), x.get(f"{W}val")) for x in level.iter() if _name(x) in told)])


# -- what the reader is told --------------------------------------------------------------------------------------


class Reader:
    """Walks one part of a file in order and writes what it tells the reader into ``out``."""

    def __init__(self, package: Package, part: str, lists: Lists) -> None:
        self.package, self.part, self.lists = package, part, lists
        self.out = Kept()
        self.relations = package.relations(part)
        self.open: list[list[str]] = []  # the words of each paragraph not yet ended (a text box's are inside one)
        self.styled: list[str | None] = []  # each one's style
        self.at = 0  # how many letters have been said: where a mark or a link stands
        self.shown: dict[str, str] = {}  # the headers and footers the section before this one had
        self.sections: list[tuple[int, Kept]] = []  # each section unlike the one before it, with where it begins
        self.last: Kept | None = None
        self.begins = 0
        self.handlers: dict[str, Callable[[Element], None]] = {
            "p": self._paragraph, "r": self._run, "sectPr": self._section, "hyperlink": self._link,
            "fldSimple": self._simple, "tc": self._cell, "ffData": lambda el: self._say(f"[form {canonical(el)}]"),
        }  # fmt: skip
        self.handlers |= dict.fromkeys(PROPERTIES, self._properties) | dict.fromkeys(TRACKED, self._tracked)

    def read(self, root: Element) -> Kept:
        for el in root:
            self.visit(el)
        for begins, got in self.sections:
            self.out.words += [f"[from letter {begins}] {w}" for w in got.words]
            self.out.marks, self.out.links = self.out.marks + got.marks, self.out.links + got.links
            self.out.images += got.images
        return self.out

    def visit(self, el: Element) -> None:
        name = _name(el)
        if name.endswith("Change") or name in ("cellIns", "cellDel", "cellMerge"):
            self._mark(el)
            return
        self._leads(el, name)
        if name in self.handlers:
            self.handlers[name](el)
            return
        said = self._said(el, name)
        if said is not None:
            self._say(said)
        self._notes(el, name)
        for child in el:
            self.visit(child)

    def _say(self, text: str) -> None:
        self.at += sum(not c.isspace() for c in text)
        if self.open:
            self.open[-1].append(text)
        elif text.strip():
            self.out.words.append(text)

    @staticmethod
    def _said(el: Element, name: str) -> str | None:
        """What one element says by itself."""
        if name in ("t", "instrText") or (not name and el.tag.rpartition("}")[2] == "t"):  # a formula's, a drawing's
            return el.text or ""
        if name in ("footnoteReference", "endnoteReference", "footnote", "endnote"):
            return f"[{name} {el.get(f'{W}id')}]"
        if name == "fldChar":
            return f"[field {el.get(f'{W}fldCharType')}]"
        if name == "sym":
            return f"[{el.get(f'{W}font')} {el.get(f'{W}char')}]"
        return {"tab": " ", "ptab": " ", "br": " ", "cr": " ", "noBreakHyphen": "-"}.get(name)

    def _notes(self, el: Element, name: str) -> None:
        if name in ("commentRangeStart", "commentRangeEnd", "commentReference"):
            self.out.marks.append((name, el.get(f"{W}id"), self.at))
        elif name == "comment":
            self._mark(el)
        elif name == "bookmarkStart" and el.get(f"{W}name") != "_GoBack":
            self.out.links.append((name, el.get(f"{W}name"), self.at))
        elif el.tag.endswith("}docPr") and _on(el.get("hidden")):
            self.out.images.append(("hidden",))

    def _leads(self, el: Element, name: str) -> None:
        """What an element leads to by a relationship: a link's target, or a picture or an object by its bytes."""
        if name in ("headerReference", "footerReference"):
            return
        for attr, value in sorted(el.attrib.items()):
            if not attr.startswith(R):
                continue
            kind, target, outside = self.relations.get(value, ("missing", value, True))
            if outside or kind == "hyperlink":
                self.out.links.append((kind, target, self.at))
            else:
                self.out.images.append((kind, self.package.content(target)))

    # -- paragraphs and runs ------------------------------------------------------------------------------------

    def _paragraph(self, p: Element) -> None:
        self.open.append([self.lists.number(p)])
        self.styled.append(_val(p.find(f"{W}pPr"), "pStyle") or self.package.defaults.get("paragraph"))
        for child in p:
            self.visit(child)
        self.styled.pop()
        text = " ".join("".join(self.open.pop()).split())
        if text:
            self.out.words.append(text)

    def _cell(self, tc: Element) -> None:
        """A cell merged into the one above it shows none of its words."""
        merged = _val(tc.find(f"{W}tcPr"), "vMerge")
        if merged not in (None, "restart") and any(t.text for t in tc.iter(f"{W}t")):
            self.out.words.append("[in a cell merged into the one above]")
        for child in tc:
            self.visit(child)

    def _run(self, r: Element) -> None:
        own = r.find(f"{W}rPr")
        layers = [own, *(s.find(f"{W}rPr") for style in (_val(own, "rStyle"), self.styled[-1] if self.styled else None)
                         for s in self.package.chain(style))]  # fmt: skip
        hidden = next((v for x in layers if (v := _val(x, "vanish")) is not None), None)
        fonts = next((f for x in layers if x is not None and (f := x.find(f"{W}rFonts")) is not None), None)
        font = (fonts.get(f"{W}ascii") or "").lower() if fonts is not None else ""
        said = "[hidden]" if _on(hidden) else f"[{font}]" if font.startswith(PICTURES) else ""
        holds = any(_name(x) == "t" and x.text for x in r)
        if said and holds:
            self._say(said)
        for child in r:
            self.visit(child)

    def _properties(self, pr: Element) -> None:
        """Look, but for a tracked change of it and a section's own words."""
        for child in pr:
            if _name(child) in TRACKED or _name(child).endswith("Change") or _name(child).startswith("cell"):
                self._mark(child)
            elif _name(child) in ("rPr", "sectPr"):
                self.visit(child)

    # -- links, fields, tracked changes --------------------------------------------------------------------------

    def _link(self, el: Element) -> None:
        self.out.links.append(("open", el.get(f"{W}anchor"), el.get(f"{W}docLocation"), self.at))
        for child in el:
            self.visit(child)
        self.out.links.append(("close", self.at))

    def _simple(self, el: Element) -> None:
        self._say(f"[field {' '.join((el.get(f'{W}instr') or '').split())}]")
        for child in el:
            self.visit(child)

    def _mark(self, el: Element, said: str = "") -> None:
        self.out.marks.append((_name(el), el.get(f"{W}author"), el.get(f"{W}date"), self.at, said))

    def _tracked(self, el: Element) -> None:
        if _name(el) in GONE:
            words = "".join(
                t.text or "" for t in el.iter() if _name(t) in ("t", "delText", "instrText", "delInstrText")
            )
            self._mark(el, words)
            return
        self._mark(el)
        for child in el:
            self.visit(child)
        self.out.marks.append(("end", self.at))

    # -- sections ------------------------------------------------------------------------------------------------

    def _section(self, sect: Element) -> None:
        """A section's headers and footers, which pages show them, and how it numbers pages and notes: said once for
        sections that follow each other alike, since a break put in for the layout tells the reader nothing."""
        for ref in sect:
            kind = _name(ref).removesuffix("Reference")
            if kind in ("header", "footer"):
                target = self.relations.get(ref.get(f"{R}id") or "", ("", "", True))[1]
                self.shown[f"{kind} {ref.get(f'{W}type') or 'default'}"] = target
        settings = self.package.tree(SETTINGS)
        pages = {"default": True, "first": _on(_val(sect, "titlePg")), "even": _on(_val(settings, "evenAndOddHeaders"))}
        got = Kept([f"[counts {_counted(sect)}]"])
        for kind in ("header", "footer"):
            for page, on in pages.items():
                self._shown(kind, page, on, got)
        starts, self.begins = self.begins, self.at
        if got == self.last and "start" not in got.words[0]:
            return
        self.last = got
        self.sections.append((starts, got))

    def _shown(self, kind: str, page: str, on: bool, out: Kept) -> None:
        """One header or footer. A page whose own is switched on and empty shows nothing where the others show one."""
        which, got = f"{kind} {page}", self._held(self.shown.get(f"{kind} {page}"))
        if not got.words and not got.images:
            usual = self._held(self.shown.get(f"{kind} default"))
            out.words += [f"[{which}] nothing"] if on and (usual.words or usual.images) else []
            return
        out.words += [f"[{which}{'' if on else ', on no page'}] {w}" for w in got.words]
        out.marks += [(which, *m) for m in got.marks]
        out.links += [(which, *x) for x in got.links]
        out.images += [(which, on, *x) for x in got.images]

    def _held(self, part: str | None) -> Kept:
        root = self.package.tree(part) if part else None
        if part is None or root is None:
            return Kept()
        self.package.reached.add(part)
        return Reader(self.package, part, self.lists).read(root)


def _counted(holder: Element | None) -> str:
    """How a section, or the whole file, numbers its pages and its notes."""
    out = []
    for el in holder if holder is not None else ():
        if _name(el) == "pgNumType":
            out.append(str(sorted(el.attrib.items())))
        elif _name(el) in ("footnotePr", "endnotePr"):
            told = ("numFmt", "numStart", "numRestart")
            out.append(str([_name(el), *((_name(x), x.get(f"{W}val")) for x in el if _name(x) in told)]))
    return " ".join(out)


def kept(parts: dict[str, bytes]) -> Kept:
    """What a Word file tells its reader (:class:`Kept`), from its parts. Raises Unreadable."""
    package = Package(parts)
    lists = Lists(package)
    root = package.tree(DOCUMENT)
    if root is None:
        raise Unreadable(DOCUMENT)
    out = Reader(package, DOCUMENT, lists).read(root)
    out.words.append(f"[file {_counted(package.tree(SETTINGS))}]")
    for name in (*NOTES, COMMENTS):
        tree = package.tree(name)
        if tree is None:
            continue
        got = Reader(package, name, lists).read(tree)
        package.reached.add(name)
        if name == COMMENTS:
            out.marks += [("comment", w) for w in got.words] + got.marks
        else:
            out.words += got.words
        out.links += [(name, *x) for x in got.links]
        out.images += [(name, *x) for x in got.images]
    outside = [package.relations(n) for n in sorted(parts) if not n.endswith(".rels")]
    out.links += sorted((kind, target) for found in outside for kind, target, away in found.values() if away)
    out.others = [(n, package.content(n)) for n in sorted(parts) if not _is_look(n) and n not in {*package.reached}
                  and n != DOCUMENT]  # fmt: skip
    out.others += _package_says(package)
    return out


def _package_says(package: Package) -> list[tuple[object, ...]]:
    """What the package's own lists and settings say that is no look: which part is the document and of what type,
    and whether the file is protected, tracks its changes or is merged from a list."""
    main = [(kind, target) for kind, target, _out in package.relations("").values() if kind == "officeDocument"]
    types = package.tree(CONTENT_TYPES)
    main += [("type", el.get("ContentType") or "") for el in (types if types is not None else ())
             if el.get("PartName") == f"/{DOCUMENT}"]  # fmt: skip
    told = ("documentProtection", "writeProtection", "trackRevisions", "mailMerge")
    settings = package.tree(SETTINGS)
    return [*main, *((canonical(el),) for el in (settings if settings is not None else ()) if _name(el) in told)]


def _is_look(name: str) -> bool:
    return name in LOOK_PARTS or name.startswith(LOOK_FOLDERS) or name.endswith(".rels")


def body_words(data: bytes) -> list[str] | None:
    """The words of each paragraph of a document part that says any, however they are split into runs; None when it
    cannot be read. What tells a revision of the words from one of the look."""
    root = parse(data) if declares_nothing(data) else None
    if root is None:
        return None
    gone = {id(t) for el in root.iter() if _name(el) in GONE for t in el.iter()}
    held: dict[int, list[str]] = {}
    inside = {id(x): p for p in root.iter(f"{W}p") for x in p.iter()}  # the innermost: a later paragraph wins
    for el in root.iter():
        said = Reader._said(el, _name(el)) if _name(el) in ("t", "tab", "br", "cr", "noBreakHyphen") else None
        if said and id(el) in inside and id(el) not in gone:
            held.setdefault(id(inside[id(el)]), []).append(said)
    return [text for words in held.values() if (text := " ".join("".join(words).split()))]


# -- what the reader can see of the look ---------------------------------------------------------------------------

#: What no reader sees: proofing and language marks, where a page last broke, a style's place in Word's own lists.
UNSEEN = ("lang", "noProof", "proofErr", "lastRenderedPageBreak", "bookmarkStart", "bookmarkEnd", "rsids", "rsid",
          "zoom", "proofState", "themeFontLang", "name", "aliases", "next", "link", "uiPriority", "qFormat", "locked",
          "semiHidden", "unhideWhenUsed", "nsid", "tmpl", "latentStyles", "compat", "docVars", "decimalSymbol",
          "listSeparator", "shapeDefaults", "hdrShapeDefaults", "characterSpacingControl", "attachedTemplate")  # fmt: skip
UNSEEN_ATTRS = ("paraId", "textId", "space", "tplc", "editId", "anchorId", "Ignorable")


def look(parts: dict[str, bytes]) -> list[str]:
    """What a reader can see of a file's look: every part that says something, the styles they use, its lists and its
    theme, each in one form however it was written out."""
    package = Package(parts)
    said = [
        n for n in sorted(parts) if n in (DOCUMENT, COMMENTS, *NOTES) or n.startswith(("word/header", "word/footer"))
    ]
    roots = [r for n in said if (r := package.tree(n)) is not None]
    used = {str(_val(el, t)) for r in roots for el in r.iter() for t in ("pStyle", "rStyle", "tblStyle")
            if el.find(f"{W}{t}") is not None} | {*package.defaults.values()}  # fmt: skip
    styles = {id(s): s for name in sorted(used) for s in package.chain(name)}
    base = package.all(STYLES, "docDefaults")
    lists = [n for n in (NUMBERING,) if any(r.find(f".//{W}numPr") is not None for r in [*roots, *styles.values()])]
    whole = [*lists, SETTINGS, *(n for n in sorted(parts) if n.startswith("word/theme/") and n.endswith(".xml"))]
    trees = [r for n in whole if (r := package.tree(n)) is not None]
    return [_look(r) for r in [*roots, *base, *styles.values(), *trees]]


def _look(el: Element) -> str:
    """An element as a reader sees it: no unseen property, and words said alike as one run."""
    runs: list[list[str]] = []  # each: the run's look, its words; [other, ""] for anything else
    for child in el:
        if _name(child) in UNSEEN:
            continue
        inner = [x for x in child if _name(x) not in UNSEEN]
        if _name(child) == "r" and all(_name(x) in ("rPr", "t") for x in inner):
            how = "".join(_look(x) for x in inner if _name(x) == "rPr")
            words = "".join(x.text or "" for x in inner if _name(x) == "t")
            if runs and words and runs[-1][0] == f"r{how}":
                runs[-1][1] += words
            elif words:
                runs.append([f"r{how}", words])
        elif made := _look(child):
            runs.append([made, ""])
    inside = (el.text or "").strip() + "".join(f"({how}|{words})" for how, words in runs)
    attrs = sorted((k, v) for k, v in el.attrib.items()
                   if "rsid" not in k and k.rpartition("}")[2] not in UNSEEN_ATTRS)  # fmt: skip
    if not inside and not attrs and _name(el) in PROPERTIES:
        return ""
    return f"<{el.tag}{attrs}>{inside}"


__all__ = ["DOCUMENT", "Kept", "Unreadable", "body_words", "kept", "look"]
