"""A document's format, measured from the firm's own finished document in its
Document Library, and the differences between that and a document we wrote.

WHY (2026-12-09). The old route's demand was written in a house reference: a
copy of one of the firm's letters with a tagged prototype of each paragraph
kind, prepared once. That copy drifted from the attorney's own signed demand
in ten places (tables 11 pt not 12, two header cells right-aligned not
centered, the signature block spaced with blank lines, the typist initials at
the margin, the salutation's spacing, the exhibit list's heading). The format
now comes from the firm's finished document itself: this module measures it,
``example_apply`` writes it onto our document, and ``differences`` is the gate
that a document still unlike the firm's is never filed.

WHAT IS MEASURED, by structure alone, the same way in the firm's document and
in ours, so no paragraph is ever guessed into a kind:

* ``table.<row>``: every table of two or more rows and columns (a one-column
  box is a banner, not a table). Its first row is the header, a last row whose
  first cell opens with "Total" is the total, the rest are body rows. Each
  row kind's run size, and each cell's alignment by column (keyed by the
  table's column count, with first / middle / last as the fallback).
* ``salutation``: the first "Dear ..." line ending in a colon or comma.
* ``sign.<n>``: the closing ("Cordially," "Sincerely," ...) and each line of
  the signature block after it, by position, up to the typist initials.
* ``initials``: the typist initials line ("ABC/de", "abc:de").
* ``exhibits``: the exhibit list's heading after the closing, with its label
  (a closed list of label words: never a client's text).
* ``body``: the letter's own body paragraph between the salutation and the
  closing, as the most common paragraph shape there.

For each line: the blank paragraphs above it, its spacing before and after
(twips), its left and first-line indent (twips), its alignment and run size
(half points), read through direct formatting, the style chain and the
document defaults. Values are numbers and closed words only: a profile carries
no word of the document but an exhibit label from the closed list.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DOCUMENT = "word/document.xml"
STYLES = "word/styles.xml"
#: A part larger than this is refused rather than parsed.
MAX_PART = 32 * 1024 * 1024

SALUTATION = re.compile(r"^(?:Dear\b.*|To Whom It May Concern)[:,]$", re.I)
CLOSING = re.compile(
    r"^(?:Cordially|Sincerely(?: yours)?|Very truly yours|Yours truly|Respectfully(?: submitted)?|"
    r"(?:Best |Kind )?Regards),?$",
    re.I,
)
INITIALS = re.compile(r"^[A-Za-z]{2,4}\s*[/:]\s*[A-Za-z]{2,4}$")
EXHIBITS = re.compile(
    r"^(?:EXHIBITS?|EXHIBIT LIST|LIST OF EXHIBITS|INDEX OF EXHIBITS|ENCLOSURES?)\s*:?$",
    re.I,
)
#: A signature line is short; a longer line after the closing is not one.
_SIGN_MAX_CHARS = 90
_SIGN_MAX_LINES = 8
_BODY_MIN_CHARS = 120
#: The line properties measured for every role.
LINE_PROPS = ("blank_before", "before", "after", "indent", "first", "align", "size")


class FormatUnreadable(ValueError):
    """The document is not a Word file this module can read."""


# ---- reading the package ------------------------------------------------------


def _parse(data: bytes) -> etree._Element:
    if len(data) > MAX_PART:
        raise FormatUnreadable("a part of the document is too large to read")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, load_dtd=False)
    try:
        return etree.fromstring(data, parser)
    except etree.XMLSyntaxError as exc:
        raise FormatUnreadable(f"a part of the document is not XML ({exc.msg})") from None


def parts(blob: bytes) -> tuple[etree._Element, etree._Element | None]:
    """(document.xml, styles.xml or None), parsed."""
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            doc = _parse(z.read(DOCUMENT))
            sty = _parse(z.read(STYLES)) if STYLES in z.namelist() else None
    except (zipfile.BadZipFile, KeyError) as exc:
        raise FormatUnreadable(f"not a Word document ({type(exc).__name__})") from None
    return doc, sty


# ---- effective values -----------------------------------------------------------


def _val(el: etree._Element | None, tag: str, attr: str) -> str | None:
    if el is None:
        return None
    hit = el.find(f"{W}{tag}")
    return hit.get(f"{W}{attr}") if hit is not None else None


class Styles:
    """A document's style chain and defaults, read once."""

    def __init__(self, root: etree._Element | None) -> None:
        self.by_id: dict[str, etree._Element] = {}
        self.default_para: str | None = None
        self.ppr_default = self.rpr_default = None
        if root is None:
            return
        for s in root.iter(f"{W}style"):
            sid = s.get(f"{W}styleId")
            if sid:
                self.by_id[sid] = s
            if s.get(f"{W}type") == "paragraph" and s.get(f"{W}default") in ("1", "true"):
                self.default_para = sid
        dd = root.find(f"{W}docDefaults")
        if dd is not None:
            self.ppr_default = dd.find(f"{W}pPrDefault/{W}pPr")
            self.rpr_default = dd.find(f"{W}rPrDefault/{W}rPr")

    def chain(self, sid: str | None) -> Iterable[etree._Element]:
        seen: set[str] = set()
        while sid and sid in self.by_id and sid not in seen and len(seen) < 20:
            seen.add(sid)
            style = self.by_id[sid]
            yield style
            sid = _val(style, "basedOn", "val")

    def _sources(self, p: etree._Element, part: str) -> Iterable[etree._Element | None]:
        """Where a paragraph's ``pPr`` or ``rPr`` comes from, nearest first."""
        tbl = next((a for a in p.iterancestors(f"{W}tbl")), None)
        tsid = _val(tbl.find(f"{W}tblPr"), "tblStyle", "val") if tbl is not None else None
        for sid in (_val(p.find(f"{W}pPr"), "pStyle", "val"), tsid, self.default_para):
            for style in self.chain(sid):
                yield style.find(f"{W}{part}")
        yield self.ppr_default if part == "pPr" else self.rpr_default

    def para(self, p: etree._Element, get: Callable[[etree._Element], Any]) -> Any:
        for src in (p.find(f"{W}pPr"), *self._sources(p, "pPr")):
            got = get(src) if src is not None else None
            if got is not None:
                return got
        return None

    def run(self, p: etree._Element, r: etree._Element, get: Callable[[etree._Element], Any]) -> Any:
        rstyle = _val(r.find(f"{W}rPr"), "rStyle", "val")
        own = [r.find(f"{W}rPr"), *(s.find(f"{W}rPr") for s in self.chain(rstyle))]
        for src in (*own, *self._sources(p, "rPr")):
            got = get(src) if src is not None else None
            if got is not None:
                return got
        return None


def _spacing(attr: str) -> Callable[[etree._Element], int | None]:
    def get(ppr: etree._Element) -> int | None:
        v = _val(ppr, "spacing", attr)
        return int(v) if v is not None and v.lstrip("-").isdigit() else None

    return get


def _indent(attrs: tuple[str, ...]) -> Callable[[etree._Element], int | None]:
    def get(ppr: etree._Element) -> int | None:
        ind = ppr.find(f"{W}ind")
        if ind is None:
            return None
        for a in attrs:
            v = ind.get(f"{W}{a}")
            if v is not None and v.lstrip("-").isdigit():
                return -int(v) if a == "hanging" else int(v)
        return None

    return get


def align_of(ppr: etree._Element) -> str | None:
    v = _val(ppr, "jc", "val")
    if v is None:
        return None
    return {"start": "left", "end": "right", "both": "justify", "distribute": "justify"}.get(v, v)


def size_of(rpr: etree._Element) -> int | None:
    v = _val(rpr, "sz", "val")
    return int(v) if v is not None and v.isdigit() else None


def _flag(tag: str) -> Callable[[etree._Element], bool | None]:
    def get(rpr: etree._Element) -> bool | None:
        el = rpr.find(f"{W}{tag}")
        if el is None:
            return None
        return el.get(f"{W}val") not in ("0", "false", "none")

    return get


# ---- the document's lines ----------------------------------------------------------


def text(el: etree._Element) -> str:
    return "".join(t.text or "" for t in el.iter(f"{W}t")).strip()


def is_blank(p: etree._Element) -> bool:
    if p.tag != f"{W}p" or text(p):
        return False
    return next(p.iter(f"{W}drawing", f"{W}pict", f"{W}object"), None) is None


def text_runs(p: etree._Element) -> list[etree._Element]:
    return [r for r in p.iter(f"{W}r") if "".join(t.text or "" for t in r.iter(f"{W}t")).strip()]


@dataclass
class Doc:
    """A document's body, its styles, and the lines this module measures."""

    root: etree._Element
    styles: Styles
    blocks: list[etree._Element] = field(default_factory=list)

    @classmethod
    def read(cls, blob: bytes) -> "Doc":
        doc, sty = parts(blob)
        body = doc.find(f"{W}body")
        if body is None:
            raise FormatUnreadable("the document has no body")
        return cls(doc, Styles(sty), [k for k in body if k.tag in (f"{W}p", f"{W}tbl")])

    def line(self, p: etree._Element) -> dict[str, Any]:
        """The measured properties of one paragraph."""
        runs = text_runs(p)
        sizes = [self.styles.run(p, r, size_of) for r in runs]
        return {
            "blank_before": self.blank_before(p),
            "before": self.styles.para(p, _spacing("before")) or 0,
            "after": self.styles.para(p, _spacing("after")) or 0,
            "indent": self.styles.para(p, _indent(("left", "start"))) or 0,
            "first": self.styles.para(p, _indent(("firstLine", "hanging"))) or 0,
            "align": self.styles.para(p, align_of) or "left",
            "size": _mode([s or 20 for s in sizes]) if sizes else None,
        }

    def blank_before(self, p: etree._Element) -> int:
        i = self.blocks.index(p)
        n = 0
        while i - n - 1 >= 0 and is_blank(self.blocks[i - n - 1]):
            n += 1
        return n

    def paragraphs(self) -> list[etree._Element]:
        return [b for b in self.blocks if b.tag == f"{W}p"]

    def find(self, pattern: re.Pattern[str], start: int = 0) -> int | None:
        for i in range(start, len(self.blocks)):
            b = self.blocks[i]
            if b.tag == f"{W}p" and pattern.match(text(b)):
                return i
        return None


def _mode(values: list[Any]) -> Any:
    return Counter(values).most_common(1)[0][0] if values else None


# ---- the profile ---------------------------------------------------------------------


def data_tables(doc: Doc) -> list[etree._Element]:
    out = []
    for t in doc.blocks:
        rows = t.findall(f"{W}tr") if t.tag == f"{W}tbl" else []
        if len(rows) >= 2 and max(len(r.findall(f"{W}tc")) for r in rows) >= 2:
            out.append(t)
    return out


def row_kind(rows: list[etree._Element], i: int) -> str:
    if i == 0:
        return "header"
    if i == len(rows) - 1 and i > 1:
        first = rows[i].find(f"{W}tc")
        if first is not None and text(first).lower().startswith("total"):
            return "total"
    return "body"


def position(i: int, n: int) -> str:
    return "first" if i == 0 else ("last" if i == n - 1 else "mid")


def table_cells(doc: Doc) -> Iterable[tuple[str, int, int, etree._Element]]:
    """(row kind, column count, column index, paragraph) for every data-table cell paragraph."""
    for t in data_tables(doc):
        rows = t.findall(f"{W}tr")
        for i, tr in enumerate(rows):
            cells = tr.findall(f"{W}tc")
            for j, tc in enumerate(cells):
                for p in tc.findall(f"{W}p"):
                    yield row_kind(rows, i), len(cells), j, p


def _tables(doc: Doc) -> dict[str, Any]:
    sizes: dict[str, list[int]] = {}
    aligns: dict[str, list[str]] = {}
    for kind, n, j, p in table_cells(doc):
        if not text(p):
            continue
        sizes.setdefault(f"table.{kind}.size", []).extend(doc.styles.run(p, r, size_of) or 20 for r in text_runs(p))
        a = doc.styles.para(p, align_of) or "left"
        aligns.setdefault(f"table.{kind}.col.{n}.{j}.align", []).append(a)
        aligns.setdefault(f"table.{kind}.pos.{position(j, n)}.align", []).append(a)
    return {k: _mode(v) for k, v in {**sizes, **aligns}.items()}


def _put(out: dict[str, Any], role: str, line: dict[str, Any]) -> None:
    for k in LINE_PROPS:
        if line.get(k) is not None:
            out[f"{role}.{k}"] = line[k]


def sign_lines(doc: Doc) -> tuple[list[etree._Element], etree._Element | None]:
    """(the closing and each signature line after it up to the initials, the initials line)."""
    at = doc.find(CLOSING)
    if at is None:
        return [], None
    lines = [doc.blocks[at]]
    for b in doc.blocks[at + 1 :]:
        if b.tag != f"{W}p":
            break
        t = text(b)
        if not t:
            continue
        if INITIALS.match(t):
            return lines, b
        if EXHIBITS.match(t) or len(t) > _SIGN_MAX_CHARS or len(lines) >= _SIGN_MAX_LINES:
            break
        lines.append(b)
    return lines, None


def exhibits_head(doc: Doc) -> etree._Element | None:
    at = doc.find(CLOSING)
    hit = doc.find(EXHIBITS, at or 0) if at is not None else None
    return doc.blocks[hit] if hit is not None else None


def body_paragraphs(doc: Doc) -> list[etree._Element]:
    """The body's own paragraphs: between the salutation and the closing, long,
    not in a list, and of the most common shape there (so a quote or a heading
    is not one)."""
    start, end = doc.find(SALUTATION), doc.find(CLOSING)
    if start is None or end is None:
        return []
    cands = [
        b
        for b in doc.blocks[start + 1 : end]
        if b.tag == f"{W}p" and len(text(b)) >= _BODY_MIN_CHARS and b.find(f"{W}pPr/{W}numPr") is None
    ]
    shape = _mode([_shape(doc, b) for b in cands])
    return [b for b in cands if _shape(doc, b) == shape]


def _shape(doc: Doc, p: etree._Element) -> tuple[Any, ...]:
    ln = doc.line(p)
    return (ln["indent"], ln["first"], ln["align"])


def _body(doc: Doc) -> dict[str, Any]:
    paras = body_paragraphs(doc)
    if not paras:
        return {}
    lines = [doc.line(p) for p in paras]
    return {f"body.{k}": _mode([ln[k] for ln in lines]) for k in ("before", "after", "align", "size", "first")}


def _exhibits(doc: Doc, out: dict[str, Any]) -> None:
    head = exhibits_head(doc)
    if head is None:
        return
    _put(out, "exhibits", doc.line(head))
    out["exhibits.text"] = text(head)
    runs = text_runs(head)
    for flag, tag in (("bold", "b"), ("underline", "u"), ("caps", "caps")):
        vals = [bool(doc.styles.run(head, r, _underline if tag == "u" else _flag(tag))) for r in runs]
        out[f"exhibits.{flag}"] = all(vals) if vals else False


def _underline(rpr: etree._Element) -> bool | None:
    v = _val(rpr, "u", "val")
    return None if v is None else v != "none"


def profile(blob: bytes) -> dict[str, Any]:
    """The firm document's (or ours) measured format, as flat keys."""
    doc = Doc.read(blob)
    out: dict[str, Any] = dict(_tables(doc))
    at = doc.find(SALUTATION)
    if at is not None:
        _put(out, "salutation", doc.line(doc.blocks[at]))
    lines, initials = sign_lines(doc)
    out["sign.count"] = len(lines) if lines else None
    for n, p in enumerate(lines):
        _put(out, f"sign.{n}", doc.line(p))
    if initials is not None:
        _put(out, "initials", doc.line(initials))
    _exhibits(doc, out)
    out.update(_body(doc))
    return {k: v for k, v in out.items() if v is not None}


def expected(example: dict[str, Any], key: str) -> Any:
    """The firm's value for ``key``: its own, or, for a table column the firm's
    tables do not have at that width, the column's position's."""
    if key in example:
        return example[key]
    m = re.match(r"^table\.(\w+)\.col\.(\d+)\.(\d+)\.align$", key)
    if m:
        return example.get(f"table.{m[1]}.pos.{position(int(m[3]), int(m[2]))}.align")
    return None


def differences(example: dict[str, Any], ours: dict[str, Any]) -> list[str]:
    """Each place our document's format is not the firm's: role, property, ours, the firm's.
    Only what the firm's document shows is checked; a role the firm's document
    shows and ours lacks is a difference."""
    out = []
    for key in sorted(set(ours) | {k for k in example if not k.startswith("table.") and ".pos." not in k}):
        if ".pos." in key:
            continue
        want = expected(example, key)
        if want is None:
            continue
        have = ours.get(key)
        if have != want:
            out.append(f"{key}: ours {have!r}, the firm's {want!r}")
    return out


__all__ = [
    "CLOSING",
    "EXHIBITS",
    "INITIALS",
    "LINE_PROPS",
    "SALUTATION",
    "Doc",
    "align_of",
    "size_of",
    "FormatUnreadable",
    "Styles",
    "body_paragraphs",
    "data_tables",
    "differences",
    "exhibits_head",
    "expected",
    "is_blank",
    "parts",
    "position",
    "profile",
    "row_kind",
    "sign_lines",
    "table_cells",
    "text",
    "text_runs",
]
