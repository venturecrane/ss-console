"""A Word file as the Supervisor is shown it: its words, how each paragraph looks once styles and defaults are resolved,
and what it carries that no page shows. Read from the file's own parts, so no Word program is needed. Places are
``P14`` for the body's paragraphs and ``footer1 P2`` for another part's."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Iterator
from io import BytesIO
from xml.etree import ElementTree as ET

Paper = list[tuple[str, str]]  # (place, words)

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_OFF = ("0", "false", "off", "none")


def _inches(twips: str | None) -> str:
    try:
        return f"{int(twips or 0) / 1440:.2f}in"
    except ValueError:
        return str(twips)


class Word:
    """A Word file's words, its resolved look and its hidden parts. A table style's own look is not resolved."""

    def __init__(self, data: bytes) -> None:
        self.zip = zipfile.ZipFile(BytesIO(data))
        self.names = self.zip.namelist()
        self.body = ET.fromstring(self.zip.read("word/document.xml"))
        styles = self._part("word/styles.xml")
        self.styles = {s.get(f"{_W}styleId"): s for s in styles.iter(f"{_W}style")}
        self.plain = next(
            (i for i, s in self.styles.items() if s.get(f"{_W}type") == "paragraph" and s.get(f"{_W}default") in ("1", "true")),
            None,
        )  # fmt: skip
        self.defaults = {tag: next(styles.iter(f"{_W}{tag}Default"), None) for tag in ("rPr", "pPr")}
        numbering = self._part("word/numbering.xml")
        kinds = {a.get(f"{_W}abstractNumId"): a for a in numbering.iter(f"{_W}abstractNum")}
        self.lists = {n.get(f"{_W}numId"): kinds.get(self._val(n, "abstractNumId")) for n in numbering.iter(f"{_W}num")}
        theme = next((self._part(n) for n in self.names if n.startswith("word/theme/") and n.endswith(".xml")), None)
        self.theme = {
            key: next((f.get("typeface") or "" for f in part.iter(f"{_A}latin")), "")
            for key in ("major", "minor")
            for part in (theme.iter(f"{_A}{key}Font") if theme is not None else ())
        }

    def _part(self, name: str) -> ET.Element:
        return ET.fromstring(self.zip.read(name)) if name in self.names else ET.Element("none")

    @staticmethod
    def _val(el: ET.Element | None, tag: str, attr: str = "val") -> str | None:
        found = el.find(f"{_W}{tag}") if el is not None else None
        return found.get(f"{_W}{attr}") if found is not None else None

    def _papers(self) -> Iterator[tuple[str, ET.Element]]:
        """Every paragraph with its place: ``P14`` in the body, ``footer1 P2`` elsewhere. An older program's copy of
        a text box is counted, so places agree with the other readers', and left out."""
        parts = [("", self.body)]
        for name in sorted(self.names):
            if m := re.fullmatch(r"word/((?:header|footer)\d*|footnotes|endnotes)\.xml", name):
                parts.append((f"{m[1]} ", self._part(name)))
        for label, root in parts:
            twice = {id(p) for f in root.iter(_FALLBACK) for p in f.iter(f"{_W}p")}
            for n, p in enumerate(root.iter(f"{_W}p"), 1):
                if id(p) not in twice:
                    yield f"{label}P{n}", p

    def _runs(self, el: ET.Element) -> Iterator[ET.Element]:
        """The paragraph's own runs as they would print: no deleted ones, none of a text box inside it."""
        for child in el:
            if child.tag == f"{_W}r":
                yield child
            elif child.tag not in (f"{_W}p", f"{_W}del", f"{_W}moveFrom", f"{_W}pPr"):
                yield from self._runs(child)

    @staticmethod
    def _words(run: ET.Element) -> str:
        kinds = {f"{_W}tab": "\t", f"{_W}br": "\n", f"{_W}cr": "\n", f"{_W}noBreakHyphen": "-"}
        return "".join(t.text or "" if t.tag == f"{_W}t" else kinds.get(t.tag, "") for t in run)

    def words(self) -> Paper:
        said = ((place, "".join(map(self._words, self._runs(p)))) for place, p in self._papers())
        return [(place, text) for place, text in said if text.strip()]

    # -- the look --

    def _chain(self, style: str | None) -> Iterator[ET.Element]:
        seen: set[str | None] = set()
        while style in self.styles and style not in seen:
            seen.add(style)
            yield self.styles[style]
            style = self._val(self.styles[style], "basedOn")

    def _layers(self, tag: str, own: ET.Element | None, *styles: str | None) -> list[ET.Element]:
        """Nearest first: its own, each style's and what that is based on, the document's defaults."""
        base = self.defaults[tag]
        found = [own, *(s.find(f"{_W}{tag}") for i in styles for s in self._chain(i))]
        return [e for e in [*found, base.find(f"{_W}{tag}") if base is not None else None] if e is not None]

    def _first(self, layers: list[ET.Element], tag: str, *attrs: str) -> str | None:
        return next((v for el in layers for a in attrs if (v := self._val(el, tag, a)) is not None), None)

    def _letters(self, run: ET.Element, style: str | None) -> str:
        own = run.find(f"{_W}rPr")
        layers = self._layers("rPr", own, self._val(own, "rStyle"), style)
        font = self._first(layers, "rFonts", "ascii", "hAnsi", "asciiTheme") or "no font named"
        if font.startswith(("major", "minor")):
            font = self.theme.get(font[:5]) or font
        size = self._first(layers, "sz", "val")
        out = [font, f"{int(size) / 2:g} pt" if size and size.isdigit() else "no size named"]
        for tag, said in (("b", "bold"), ("i", "italic"), ("caps", "capitals"), ("smallCaps", "small capitals"),
                          ("strike", "struck through"), ("vanish", "HIDDEN"), ("u", "underlined")):  # fmt: skip
            el = next((e for x in layers if (e := x.find(f"{_W}{tag}")) is not None), None)
            if el is not None and (el.get(f"{_W}val") or "true").lower() not in _OFF:
                out.append(said)
        for tag in ("color", "highlight"):
            if (said := self._first(layers, tag, "val")) not in (None, "auto", "000000", "none"):
                out.append(f"{tag} {said}")
        return " ".join(out)

    def _look(self, p: ET.Element) -> str:
        own = p.find(f"{_W}pPr")
        style = self._val(own, "pStyle") or self.plain
        layers = self._layers("pPr", own, style)
        letters = list(dict.fromkeys(self._letters(r, style) for r in self._runs(p) if self._words(r).strip()))
        name = self._val(self.styles.get(style), "name") or "none"
        out = [f"style {name}", " + ".join(letters) or "blank", self._first(layers, "jc", "val") or "left"]
        gaps = {a: self._first(layers, "spacing", a) for a in ("before", "after", "line", "lineRule")}
        out += [f"{a} {int(gaps[a] or 0) / 20:g} pt" for a in ("before", "after") if (gaps[a] or "0").isdigit()]
        if line := gaps["line"]:
            exact = gaps["lineRule"] in ("exact", "atLeast")
            out.append(f"line {int(line) / 20:g} pt {gaps['lineRule']}" if exact else f"line {int(line) / 240:g}")
        for said, *attrs in (("left", "left", "start"), ("right", "right", "end"), ("first", "firstLine"), ("hanging", "hanging")):  # fmt: skip
            if (v := self._first(layers, "ind", *attrs)) not in (None, "0"):
                out.append(f"{said} {_inches(v)}")
        listed = next((e for x in layers if (e := x.find(f"{_W}numPr")) is not None), None)
        if listed is not None:
            level, kind = self._val(listed, "ilvl") or "0", self.lists.get(self._val(listed, "numId"))
            at = next((x for x in kind.iter(f"{_W}lvl") if x.get(f"{_W}ilvl") == level), None) if kind is not None else None  # fmt: skip
            if at is not None:
                out.append(f'numbered "{self._val(at, "lvlText")}" {self._val(at, "numFmt")} level {int(level) + 1}')
        return "; ".join(out)

    def look(self) -> Paper:
        """Each page setup, then each paragraph that prints, with its first words."""
        out: Paper = []
        for n, s in enumerate(self.body.iter(f"{_W}sectPr"), 1):
            size, edge = (s.find(f"{_W}{t}") for t in ("pgSz", "pgMar"))
            said = [f"page {_inches(size.get(f'{_W}w'))} x {_inches(size.get(f'{_W}h'))}"] if size is not None else []
            if edge is not None:
                said += [f"{a} margin {_inches(edge.get(f'{_W}{a}'))}" for a in ("top", "bottom", "left", "right")]
            if (lines := s.find(f"{_W}lnNumType")) is not None:
                said.append(f"line numbers every {lines.get(f'{_W}countBy') or 1}")
            if (first := self._val(s, "pgNumType", "start")) is not None:
                said.append(f"page numbers from {first}")
            out.append((f"page setup {n}", "; ".join(said)))
        for place, p in self._papers():
            text = " ".join("".join(map(self._words, self._runs(p))).split())
            fields = " ".join(t.text or "" for t in p.iter(f"{_W}instrText")).split()
            if text or fields:
                out.append((place, f"{self._look(p)}{f'; field {fields[0]}' if fields else ''} | {text[:60]}"))
        return out

    def hidden(self) -> Paper:
        out: Paper = []
        for name in sorted(self.names):
            if name.startswith(("docProps/", "customXml/", "word/comments", "word/people")) and name.endswith(".xml"):
                out.append((name, self.zip.read(name).decode("utf-8", errors="replace")))
            elif name.endswith(".rels"):
                out += [(f"{name} {r.get('Id')}", r.get("Target") or "") for r in self._part(name) if r.get("TargetMode") == "External"]  # fmt: skip
        for place, p in self._papers():
            gone = "".join(t.text or "" for t in p.iter(f"{_W}delText"))
            if gone:
                out.append((f"{place} deleted", gone))
        return out


def word(data: bytes) -> Word | None:
    """None for a file that is no Word file."""
    try:
        return Word(data)
    except (zipfile.BadZipFile, KeyError, ET.ParseError):
        return None


__all__ = ["Paper", "Word", "word"]
