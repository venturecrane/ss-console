"""Whether a client's file is a Word file, told by its bytes and never by its name, and its words for a person who works
from it.

``word_compare`` puts two Word files side by side, so it leaves out a highlighted blank, runs a tab and a line break
together and gives a table's cells one by one. Whoever reads a case document needs all of that, so :func:`text` walks
the document in its own order: each table row on one line, the note a sentence refers to by its number, then headers,
footers, notes and comments. What it cannot give it says (:data:`NOT_HERE`).
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path, PurePosixPath

from records_contract import safe_xml

WORD, OLD_WORD, LOCKED = "word", "old_word", "locked"
OLE, ZIP = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"PK\x03\x04"
#: How much of a Word file's inside is read, in bytes and in what those bytes hold (each ``<`` and each ``=``, a tag or
#: an attribute, weighs far more once read than it does on disk): a file of 89 KB took 4 GB before there was a limit.
#: At the limit it takes about 1 GB and three seconds (measured 2026-12-31); a paper of several hundred pages is well under it.
MOST_BYTES, MOST_MARKS, MOST_DEEP = 32 * 1024 * 1024, 1_500_000, 200
#: Said at the top of the words.
NOT_HERE = ("Not here: what a picture shows, the numbers Word itself puts before paragraphs and headings, and words "
            "deleted as tracked changes. Words with a line put through them are marked [struck out: ...], words Word "
            "does not show [hidden: ...]: neither is part of what the paper says now.")  # fmt: skip
#: The document's own kind, in its list of parts: a .docx, and none of the others Word writes.
_DOCX = "wordprocessingml.document.main+xml"
_EXCEL_OR_SLIDES = ("00020810", "00020820", "64818d10", "64818d11")


class Unreadable(ValueError):
    """The Word file cannot be read; the message says why."""


def _main(z: zipfile.ZipFile) -> str:
    """The part that holds the document, "" when none is a Word document's: most writers call it word/document.xml."""
    named = re.findall(r'<(?:\w+:)?Relationship\b[^>]*/officeDocument"[^>]*>', _part(z, "_rels/.rels"))
    targets = [m[1].lstrip("/") for r in named if (m := re.search(r'\bTarget="([^"]+)"', r))]
    for name in targets:
        if name in z.namelist() and b"wordprocessingml" in z.open(name).read(8192):
            return name
    return "word/document.xml" if "word/document.xml" in z.namelist() else ""


def _part(z: zipfile.ZipFile, name: str) -> str:
    return z.open(name).read(1 << 16).decode("utf-8", "replace") if name in z.namelist() else ""


def is_docx(path: Path) -> bool:
    """Whether the file is a .docx, whatever it is named: what a library that opens a .docx alone can open."""
    try:
        with zipfile.ZipFile(path) as z:
            return bool(_main(z)) and _DOCX in _part(z, "[Content_Types].xml")
    except Exception:  # noqa: BLE001 - no zip, or a damaged one: no Word file anything here can open
        return False


def kind(path: Path) -> str:
    """``WORD``, a damaged one too; ``OLD_WORD``; ``LOCKED``, a file locked by Office, whose own kind its bytes do not
    say; "" for every other file."""
    with path.open("rb") as f:
        head = f.read(8)
    if head.startswith(ZIP):
        try:
            with zipfile.ZipFile(path) as z:
                return WORD if _main(z) else ""
        except Exception:  # noqa: BLE001 - a damaged zip fails in many ways; the names of its parts are still in it
            return WORD if b"word/" in path.read_bytes() else ""
    if head != OLE:
        return ""
    data = path.read_bytes()
    # A saved email, a workbook or slides may hold a Word file whole, so what marks each is looked for first.
    if _stream(data, "__properties_version1.0") or _made_by(data) in _EXCEL_OR_SLIDES:
        return ""
    return LOCKED if _stream(data, "EncryptedPackage") else OLD_WORD if _stream(data, "WordDocument") else ""


def _stream(data: bytes, name: str) -> bool:
    return name.encode("utf-16-le") in data


def _made_by(data: bytes) -> str:
    """The start of the program's id on the file's root, "" when there is none."""
    at = data.find("Root Entry".encode("utf-16-le"))
    return data[at + 80 : at + 84][::-1].hex() if at > 0 else ""


def text(data: bytes) -> str:
    """A Word file's words, "" when it holds none; :class:`Unreadable` when it cannot be read."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return _Reader(z).text()
    except Unreadable:
        raise
    except Exception as exc:  # whatever a damaged file breaks, it is one file that cannot be read
        raise Unreadable("it is damaged") from exc


def _name(tag: str) -> str:
    return tag.rpartition("}")[2]


#: Properties, which hold tab stops and names; what was struck or moved away; a field's own code.
_LEFT_OUT = {"pPr", "rPr", "tblPr", "trPr", "tcPr", "sectPr", "sdtPr", "del", "moveFrom", "delText", "instrText", "delInstrText"}  # fmt: skip
_STANDS_FOR = {"tab": "\t", "ptab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-",
               "altChunk": "[another file is inserted here, and its words are not]\n"}  # fmt: skip
#: What Word draws over or hides, by the run's own setting: put between characters no XML may hold, then into words.
_MARKED = {"strike": "\x02\x03", "dstrike": "\x02\x03", "vanish": "\x04\x05"}
_SAID = {"\x03\x02": "", "\x05\x04": "", "\x02": "[struck out: ", "\x04": "[hidden: ", "\x03": "]", "\x05": "]"}
_DRAWN = {"drawing", "pict", "object"}
_REFERS = {"footnoteReference": "footnote", "endnoteReference": "endnote", "commentReference": "comment"}
_REST = (("header", r"header\d*"), ("footer", r"footer\d*"), ("footnote", r"footnotes\d*"),
         ("endnote", r"endnotes\d*"), ("comment", r"comments\d*"))  # fmt: skip


_TOO_MUCH = "it holds far more inside than a document does"


class _Reader:
    def __init__(self, z: zipfile.ZipFile) -> None:
        self.z, self.main, self.left, self.marks = z, _main(z), MOST_BYTES, MOST_MARKS
        self.deep, self.any = 0, False  # how far in the walk is; whether a word was met
        self.notes: dict[str, dict[str, int]] = {}  # each note by its id: its number is its place in the document

    def text(self) -> str:
        if not self.main:
            raise Unreadable("it is no Word file")
        out, seen = [self._words(self._read(self.main))], set[str]()
        folder = PurePosixPath(self.main).parent
        for what, like in _REST:
            for name in sorted(self.z.namelist(), key=lambda n: (len(n), n)):
                if PurePosixPath(name).parent != folder or not re.fullmatch(like + r"\.xml", PurePosixPath(name).name):
                    continue
                top = self._read(name)
                if what in ("header", "footer"):
                    said = [(f"[{what}] ", self._words(top))]
                else:
                    said = [(self._label(what, el), self._words(el)) for el in top if _name(el.tag) == what]
                for label, words in said:
                    if words.strip() and label + words not in seen:  # one header for each section, most often the same
                        seen.add(label + words)
                        out.append(label + words.strip())
        whole = "\n".join(x.rstrip() for x in out if x.strip())
        for mark, words in _SAID.items():
            whole = whole.replace(mark, words)
        return whole if self.any else ""

    def _read(self, name: str) -> safe_xml.Element:
        self.left -= self.z.getinfo(name).file_size  # no more than this is ever unpacked, whatever the file says
        if self.left < 0:
            raise Unreadable(_TOO_MUCH)
        data = self.z.read(name)
        self.marks -= data.count(b"<") + data.count(b"=")
        if self.marks < 0 or re.search(rb"xmlns[^=<>]{0,99}=\s*.[^\"'<>]{999}", data):
            raise Unreadable(_TOO_MUCH)
        return safe_xml.parse(data)

    def _label(self, what: str, el: safe_xml.Element) -> str:
        at = next((v for k, v in el.attrib.items() if _name(k) == "id"), "")
        of_kind = self.notes.setdefault(what, {})
        n = of_kind.setdefault(at, len(of_kind) + 1)
        by = next((v for k, v in el.attrib.items() if _name(k) == "author"), "")
        return f"[{what} {n}{', by ' + by if by else ''}] "

    def _words(self, el: safe_xml.Element) -> str:
        self.deep += 1
        if self.deep > MOST_DEEP:
            raise Unreadable(_TOO_MUCH)
        said = self._said(el, _name(el.tag))
        self.deep -= 1
        return said

    def _said(self, el: safe_xml.Element, name: str) -> str:
        if name in _LEFT_OUT:
            return ""
        if name == "t":
            self.any = self.any or bool(re.search(r"\w", el.text or ""))
            return el.text or ""
        if name in _STANDS_FOR:
            return _STANDS_FOR[name]
        if name in _REFERS:
            return self._label(_REFERS[name], el).rstrip()
        if name == "sym":
            return "[a symbol]"
        if name == "checkBox":  # a form's own box; a box drawn as a letter is in the words
            state = {_name(c.tag): next(iter(c.attrib.values()), "1") for c in el}
            return (
                "[ticked]" if state.get("checked", state.get("default", "0")) not in ("0", "false") else "[not ticked]"
            )
        if name == "AlternateContent":  # one thing said twice, for a newer Word and an older one
            return next((w for c in el if (w := self._words(c))), "")
        if name == "tbl":
            return "".join(self._row(r) for r in _under(el, "tr"))
        inner = "".join(self._words(c) for c in el)
        if name in _DRAWN:
            return f"\n{inner}" if inner.strip() else "[a picture or drawing]"
        if name == "r" and inner.strip():
            settings = [c for p in el if _name(p.tag) == "rPr" for c in p if _on(c)]
            for how in sorted({_MARKED[k] for c in settings if (k := _name(c.tag)) in _MARKED}, reverse=True):
                inner = how[0] + inner + how[1]
        return f"{inner}\n" if name == "p" else inner

    def _row(self, row: safe_xml.Element) -> str:
        cells = [self._words(c).strip() for c in _under(row, "tc")]
        if len(cells) > 1:
            cells = [" / ".join(x.strip() for x in c.splitlines() if x.strip()) for c in cells]
        return " | ".join(cells) + "\n" if any(cells) else ""


def _on(setting: safe_xml.Element) -> bool:
    return next((v for k, v in setting.attrib.items() if _name(k) == "val"), "1") not in ("0", "false", "off")


def _under(el: safe_xml.Element, name: str) -> list[safe_xml.Element]:
    """The rows of a table or the cells of a row, those inside a wrapper too; never those of a table inside it."""
    out = []
    for c in el:
        out += [c] if _name(c.tag) == name else [] if _name(c.tag) in ("tbl", "tc") else _under(c, name)
    return out


__all__ = ["LOCKED", "NOT_HERE", "OLD_WORD", "WORD", "Unreadable", "is_docx", "kind", "text"]
