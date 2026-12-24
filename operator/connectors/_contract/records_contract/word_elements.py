"""Word's own elements in a part, by local name under the prefixes the part binds to Word's namespace, read and
changed as bytes: tracked changes resolved, and the fields that read a document's data found and locked.

``records_contract.borrowed`` is its one caller: a file not this matter's own has its revisions resolved (an
insertion's words kept, a deletion's dropped, a formatting change's old formatting dropped, comment marks and
data bindings gone), and every field whose result Word reads from the data the reset empties is locked so it
keeps the words it shows. An element of another namespace with the same local name is never touched (DrawingML's
``a:moveTo`` is a pen stroke). Stdlib only, as the whole package is.
"""

from __future__ import annotations

import functools
import html
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from dataclasses import field as dc_field

#: The fields whose result Word reads from the document's properties, variables or merge data (ECMA-376 Part 1
#: 17.16.5, "document information" and mail merge), not those it computes from the document itself (a page
#: number, a count, the file's name or size): every value they read is one the reset empties.
READING_FIELDS = frozenset(
    {"AUTHOR", "COMMENTS", "DOCPROPERTY", "DOCVARIABLE", "INFO", "KEYWORDS", "LASTSAVEDBY", "MERGEFIELD",
     "SUBJECT", "TEMPLATE", "TITLE"}
)  # fmt: skip
#: Tracked-change elements whose content is the old state: dropped whole (a deletion, a move's source, the
#: formatting before a change, a table cell's change, a moved range's and a comment's marks).
DROPPED = (
    "del", "moveFrom", "rPrChange", "pPrChange", "sectPrChange", "tblPrChange", "trPrChange", "tcPrChange",
    "tblGridChange", "tblPrExChange", "numberingChange", "cellIns", "cellDel", "cellMerge", "moveFromRangeStart",
    "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd", "customXmlInsRangeStart", "customXmlInsRangeEnd",
    "customXmlDelRangeStart", "customXmlDelRangeEnd", "customXmlMoveFromRangeStart", "customXmlMoveFromRangeEnd",
    "customXmlMoveToRangeStart", "customXmlMoveToRangeEnd", "commentRangeStart", "commentRangeEnd",
    "commentReference", "dataBinding",
)  # fmt: skip
#: Tracked-change elements whose content is the new state: their content kept, the mark itself dropped.
UNWRAPPED = ("ins", "moveTo")
#: The tracked changes themselves, as counted (not the range marks of a move or a comment, nor a data binding).
CHANGES = tuple(
    n for n in (*UNWRAPPED, *DROPPED) if not n.endswith(("RangeStart", "RangeEnd", "Reference")) and n != "dataBinding"
)
#: Whether a tracked change or comment mark, by its opening tag, is kept (markup the job itself made).
Kept = Callable[[bytes], bool]
ANY = rb"(?:[\w.-]+:)?"
W_NS = b"http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def w_prefix(xml: bytes) -> bytes:
    """The prefixes a part binds to Word's own namespace, as a pattern: an element of Word is read by its local
    name under any prefix bound to that namespace, and never one of another (DrawingML's ``a:moveTo`` is a pen
    stroke, not a tracked move)."""
    found = re.findall(rb'xmlns(?::([\w.-]+))?="' + re.escape(W_NS) + rb'"', xml) or [b"w"]
    return rb"(?:" + b"|".join(re.escape(f) + b":" if f else b"" for f in sorted(set(found))) + rb")"


@functools.lru_cache(maxsize=8)
def _tokens(p: bytes) -> tuple[re.Pattern[bytes], ...]:
    """The field tokens, a field's kind and code, and a text run, under Word's prefix pattern ``p``."""
    token = re.compile(
        rb"<" + p + rb"fldChar\b[^>]*>|<" + p + rb"instrText\b[^>]*>([^<]*)</" + p + rb"instrText>"
        rb"|<" + p + rb"fldSimple\b[^>]*?/>|<" + p + rb"fldSimple\b[^>]*>|</" + p + rb"fldSimple>"
        rb"|<" + p + rb"t(?:\s[^>]*)?>([^<]*)</" + p + rb"t>"
    )
    kind = re.compile(rb"\s" + p + rb'fldCharType="(\w+)"')
    instr = re.compile(rb"\s" + p + rb'instr="([^"]*)"')
    words = re.compile(rb"<" + p + rb"t(?:\s[^>]*)?>([^<]*)</" + p + rb"t>")
    return token, kind, instr, words, re.compile(rb"<" + p + rb"fldChar\b"), re.compile(rb"<" + p + rb"fldSimple\b")


# -- elements by local name, any prefix --------------------------------------------------------------------------


def spans(xml: bytes, name: str, p: bytes = ANY) -> list[tuple[int, int, int, int]]:
    """Each outermost ``name`` element (any prefix): (start, end of its opening tag, start of its closing tag,
    end); an empty element has its opening tag's end as both inner bounds."""
    tag = re.compile(rb"<(/?)(" + p + re.escape(name.encode()) + rb")(?=[\s/>])[^>]*?(/?)>")
    out, depth, start, inner = [], 0, 0, 0
    for m in tag.finditer(xml):
        closing, empty = m.group(1) == b"/", m.group(3) == b"/"
        if closing:
            depth -= 1
            if depth == 0:
                out.append((start, inner, m.start(), m.end()))
            depth = max(depth, 0)
        elif empty:
            if depth == 0:
                out.append((m.start(), m.end(), m.end(), m.end()))
        else:
            if depth == 0:
                start, inner = m.start(), m.end()
            depth += 1
    return out


def edit(xml: bytes, name: str, keep_inner: bool, p: bytes = ANY, kept: Kept | None = None) -> bytes:
    """Every outermost ``name`` element dropped (``keep_inner``: its content kept), but one whose opening tag
    ``kept`` keeps."""
    for start, inner, close, end in reversed(spans(xml, name, p)):
        if kept is None or not kept(xml[start:inner]):
            xml = xml[:start] + (xml[inner:close] if keep_inner else b"") + xml[end:]
    return xml


def _deleted_rows(xml: bytes, p: bytes, kept: Kept | None = None) -> bytes:
    """A table row marked deleted (``trPr`` holding ``del``) goes whole, unless ``kept`` keeps that mark."""
    for start, _inner, _close, end in reversed(spans(xml, "tr", p)):
        row = xml[start:end]
        props = spans(row, "trPr", p)
        marks = spans(row[props[0][0] : props[0][3]], "del", p) if props else []
        if marks and not (kept is not None and kept(row[props[0][0] :][marks[0][0] : marks[0][1]])):
            xml = xml[:start] + xml[end:]
    return xml


def resolved(xml: bytes, kept: Kept | None = None) -> bytes:
    """A story part with every tracked change resolved, every comment mark and data binding gone, but those whose
    opening tag ``kept`` keeps (markup the job made itself)."""
    p = w_prefix(xml)
    xml = _deleted_rows(xml, p, kept)
    for name in DROPPED:
        xml = edit(xml, name, keep_inner=False, p=p, kept=kept)
    for name in UNWRAPPED:
        xml = edit(xml, name, keep_inner=True, p=p, kept=kept)
    return xml


def changes(xml: bytes, kept: Kept | None = None) -> int:
    """How many tracked changes a story part holds that ``kept`` does not keep."""
    p = w_prefix(xml)
    return sum(1 for n in CHANGES for s, i, _c, _e in spans(xml, n, p) if kept is None or not kept(xml[s:i]))


# -- the fields ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Field:
    """One field that reads the document's data, or one content control bound to custom XML: the part, where
    its tag starts and ends, what it is, the name it reads, and the words it shows."""

    part: str
    at: int
    end: int
    kind: str
    reads: str
    shows: str


@dataclass
class _Open:
    at: int
    end: int
    code: list[str] = dc_field(default_factory=list)
    shows: list[str] = dc_field(default_factory=list)
    result: bool = False


def _text(raw: bytes) -> str:
    return html.unescape(raw.decode("utf-8", "replace"))


def fields(part: str, xml: bytes) -> Iterator[Field]:
    """Each reading field of one story part, complex or simple, outermost and nested alike."""
    token, kind_of, instr_of, _words, is_char, is_simple = _tokens(w_prefix(xml))
    open_: list[_Open] = []
    simple: list[_Open] = []
    for m in token.finditer(xml):
        tag = m.group(0)
        if is_char.match(tag):
            kind = kind_of.search(tag)
            what = kind.group(1) if kind else b""
            if what == b"begin":
                open_.append(_Open(m.start(), m.end()))
            elif what == b"separate" and open_:
                open_[-1].result = True
            elif what == b"end" and open_:
                yield from _field(part, open_.pop())
        elif m.group(1) is not None:
            if open_ and not open_[-1].result:
                open_[-1].code.append(_text(m.group(1)))
        elif is_simple.match(tag):
            instr = instr_of.search(tag)
            f = _Open(m.start(), m.end(), [_text(instr.group(1))] if instr else [], result=True)
            if tag.endswith(b"/>"):
                yield from _field(part, f)
            else:
                simple.append(f)
        elif tag.startswith(b"</") and simple:
            yield from _field(part, simple.pop())
        elif m.group(2) is not None:
            for f in [*open_, *simple]:
                if f.result:
                    f.shows.append(_text(m.group(2)))


def _field(part: str, f: _Open) -> Iterator[Field]:
    words = " ".join(f.code).replace('"', " ").split()
    if words and words[0].upper() in READING_FIELDS:
        reads = (
            words[1]
            if len(words) > 1 and words[0].upper() in ("DOCPROPERTY", "DOCVARIABLE", "MERGEFIELD")
            else words[0]
        )
        yield Field(part, f.at, f.end, words[0].upper(), reads, "".join(f.shows))


def bound(part: str, xml: bytes) -> Iterator[Field]:
    """Each content control bound to custom XML data (``sdt`` with a ``dataBinding``), with the words it shows."""
    p = w_prefix(xml)
    words = _tokens(p)[3]
    for start, inner, close, end in spans(xml, "sdt", p):
        body = xml[inner:close]
        if spans(body, "dataBinding", p):
            content = b"".join(body[i:c] for _s, i, c, _e in spans(body, "sdtContent", p))
            yield Field(part, start, end, "bound", "custom XML", "".join(_text(w) for w in words.findall(content)))


def lock(xml: bytes, fields: list[Field]) -> bytes:
    """Each field's opening tag with ``fldLock`` set, so Word never re-reads the data it named."""
    for f in sorted(fields, key=lambda f: f.at, reverse=True):
        tag = xml[f.at : f.end]
        if re.search(rb"\sfldLock=|\s[\w.-]+:fldLock=", tag):
            continue
        prefix = re.match(rb"<([\w.-]+:)?", tag)
        cut = len(tag) - (2 if tag.endswith(b"/>") else 1)
        attr = (prefix.group(1) if prefix and prefix.group(1) else b"") + b'fldLock="1"'
        xml = xml[: f.at] + tag[:cut].rstrip() + b" " + attr + tag[cut:] + xml[f.end :]
    return xml


__all__ = [
    "CHANGES",
    "READING_FIELDS",
    "W_NS",
    "Kept",
    "changes",
    "Field",
    "bound",
    "fields",
    "lock",
    "resolved",
    "spans",
    "w_prefix",
]
