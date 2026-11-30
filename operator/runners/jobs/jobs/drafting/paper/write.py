"""A read ``Paper`` written back into the firm's own Word file, in place
(design.md section 2, slice 3).

The filed .docx is opened and only the blocks an edit names change; every
other element and every other part of the package stays the filed XML, which
``revise/xmlproof`` proves after the write. Three edits, each naming a block by
the id the reader gave it (``blocks.Block.id``):

* ``SetText(id, text)``: the paragraph's words become ``text``. Only the
  characters that differ are changed, each inside the run that held it, so a
  bold label keeps its bold and only its number moves ("NO. 4" to "NO. 5").
* ``Insert(after, like, text, new_id)``: a new paragraph after block
  ``after``, a clone of block ``like`` (its paragraph properties, its runs'
  look, Word's numbering if it has any; never its bookmarks), its words then
  set as ``SetText`` sets them. ``new_id`` names it to later edits.
* ``Remove(id)``: the paragraph goes.

A table row is never removed or cloned here (a signature table stays the
firm's own); an insert may follow one. ``SetText`` on a row (its text the
cells joined by " | ", as the reader gives it, or every cell, empty ones
included; a line break inside a cell names its paragraphs) sets the words of
each cell that changed: paragraph by paragraph, a paragraph added like its
neighbour or dropped where the count differs, and one line for a cell of
several paragraphs shared among them. A cell that does not change is never
touched; the row's cells and their properties stay the filed XML. ``apply`` makes the same edits on the
block list, so an op can re-read its result (``ops.py``) and the writer can
check the saved file reads back as exactly those blocks.

``write(read(doc), [], doc)`` is the filed XML: the proof holds it to that.
Shadow only: nothing on a seat calls this yet.
"""

from __future__ import annotations

import copy
import dataclasses
import difflib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..revise import inplace, xmlproof
from ..revise.xmlproof import Allow
from . import blocks as blocks_mod
from .model import Block, Paper

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_PARA = re.compile(r"^p(\d+)$")
_BOX = re.compile(r"^p(\d+)\.x(\d+)$")
_ROW = re.compile(r"^t(\d+)\.r(\d+)$")


@dataclass(frozen=True)
class SetText:
    id: str
    text: str


@dataclass(frozen=True)
class Insert:
    after: str
    like: str
    text: str
    new_id: str


@dataclass(frozen=True)
class Remove:
    id: str


PaperEdit = SetText | Insert | Remove


class WriteRefused(ValueError):
    """An edit names a block the writer will not touch, or one that is not there."""


# ---- the block list -----------------------------------------------------------------------------
def apply(blocks: list[Block], edits: list[PaperEdit]) -> list[Block]:
    """The blocks after ``edits``, in order: what the written file reads as."""
    out = list(blocks)
    for e in edits:
        at = {b.id: k for k, b in enumerate(out)}
        if isinstance(e, SetText):
            k = _at(at, e.id)
            out[k] = dataclasses.replace(out[k], text=row_text(e.text) if _ROW.match(e.id) else _norm(e.text))
        elif isinstance(e, Remove):
            del out[_at(at, e.id)]
        else:
            like = out[_at(at, e.like)]
            if e.new_id in at:
                raise WriteRefused(f"block id {e.new_id} is already taken")
            out.insert(_at(at, e.after) + 1, dataclasses.replace(like, id=e.new_id, text=_norm(e.text)))
    return out


def _at(at: dict[str, int], bid: str) -> int:
    if bid not in at:
        raise WriteRefused(f"no block {bid} in the paper")
    return at[bid]


def _norm(text: str) -> str:
    return " ".join(text.split())


# ---- one paragraph's words, changed in place ------------------------------------------------------
@dataclass
class _Char:
    node: Any  # a w:t, or a w:tab / w:br read as one space
    offset: int


def _raw(p: Any) -> list[_Char]:
    out: list[_Char] = []
    for el in p.iter(f"{_W}t", f"{_W}tab", f"{_W}br"):
        if blocks_mod._in_box(el, p):
            continue
        if el.tag == f"{_W}t":
            out += [_Char(el, k) for k in range(len(el.text or ""))]
        else:
            out.append(_Char(el, -1))
    return out


def _text(chars: list[_Char]) -> str:
    return "".join(" " if c.offset < 0 else (c.node.text or "")[c.offset] for c in chars)


def _spans(raw: str) -> list[tuple[int, int]]:
    """Each character of the block's text (whitespace collapsed, ends trimmed)
    as the span of raw characters it stands for."""
    out: list[tuple[int, int]] = []
    k = 0
    while k < len(raw):
        if raw[k].isspace():
            j = k
            while j < len(raw) and raw[j].isspace():
                j += 1
            if out and j < len(raw):
                out.append((k, j))
            k = j
        else:
            out.append((k, k + 1))
            k += 1
    return out


def _host(chars: list[_Char], a: int) -> tuple[Any, int] | None:
    """The w:t and offset where text inserted at raw position ``a`` goes: the
    run holding the character at ``a``, else the one before it."""
    if a < len(chars) and chars[a].offset >= 0:
        return chars[a].node, chars[a].offset
    for k in range(min(a, len(chars)) - 1, -1, -1):
        if chars[k].offset >= 0:
            return chars[k].node, chars[k].offset + 1
    for c in chars[a:]:
        if c.offset >= 0:
            return c.node, c.offset
    return None


def _drop(chars: list[_Char], a: int, b: int) -> None:
    """Raw characters [a, b) removed, last first so earlier offsets hold."""
    for c in reversed(chars[a:b]):
        if c.offset < 0:
            c.node.getparent().remove(c.node)
        else:
            t = c.node.text or ""
            c.node.text = t[: c.offset] + t[c.offset + 1 :]
            c.node.set(_XML_SPACE, "preserve")


def set_words(p: Any, text: str) -> None:
    """The paragraph's words made ``text``, changing only the characters that
    differ, each in the run that held it. Right to left, so the raw positions
    of every change still to make hold."""
    chars = _raw(p)
    raw = _text(chars)
    spans = _spans(raw)
    old = "".join(raw[a] if b - a == 1 else " " for a, b in spans)
    new = _norm(text)
    ops = difflib.SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes()
    for op, i1, i2, j1, j2 in reversed(ops):
        if op == "equal":
            continue
        a = spans[i1][0] if i1 < len(spans) else (spans[-1][1] if spans else 0)
        b = spans[i2 - 1][1] if i2 > i1 else a
        _drop(chars, a, b)
        chars = _raw(p)
        if j2 > j1:
            host = _host(chars, a)
            if host is None:  # a paragraph with no text to sit beside: one run of its own
                inplace._set_runs(p, new, heading=True)
                return
            node, off = host
            t = node.text or ""
            node.text = t[:off] + new[j1:j2] + t[off:]
            node.set(_XML_SPACE, "preserve")
            chars = _raw(p)


# ---- the document ---------------------------------------------------------------------------------
@dataclass
class Written:
    """The written file and where its proof failed (empty is a proof)."""

    blob: bytes
    problems: list[str] = field(default_factory=list)

    def save(self, out: Path) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_name(f".{out.name}.tmp")
        part.write_bytes(self.blob)
        part.replace(out)


def _element(body: list[Any], bid: str) -> Any:
    """The element block ``bid`` names, in the body AS FILED (ids are
    positions there, and an insert moves every position after it)."""
    m = _PARA.match(bid) or _BOX.match(bid) or _ROW.match(bid)
    if m is None or int(m.group(1)) >= len(body):
        raise WriteRefused(f"no block {bid} in the filed file")
    top = body[int(m.group(1))]
    if _BOX.match(bid):
        paras = blocks_mod._textboxes(top)
        k = int(m.group(2))
        if k >= len(paras):
            raise WriteRefused(f"no block {bid} in the filed file")
        return paras[k]
    return top


def _row_runs(j: int) -> re.Pattern[str]:
    """The leaves a cell edit of row ``j`` may change: its cell paragraphs' runs."""
    return re.compile(rf"^tbl/tr\[{j}\]/tc\[\d+\]/p\[\d+\]/(r|hyperlink|ins|del|proofErr)\[\d+\]")


def _cell_paras(j: int, c: int | None) -> re.Pattern[str]:
    """The leaves a cell edit that adds or drops paragraphs in cell ``c`` of
    row ``j`` may change: that cell's paragraphs and their order, never its
    properties."""
    cell = r"\d+" if c is None else str(c)
    return re.compile(rf"^tbl/tr\[{j}\]/tc\[{cell}\]/(p\[\d+\](/.*|@)?|order)$")


def cells_of(text: str) -> list[list[str]]:
    """A row edit's text as its cells, each as its paragraphs' words: cells
    split at "|", a cell's paragraphs at a line break. An empty cell is an
    empty list."""
    return [[_norm(line) for line in part.split("\n") if _norm(line)] for part in re.split(r"[ \t]*\|[ \t]*", text)]


def row_text(text: str) -> str:
    """What a row edit's text reads back as: the reader's row text, its empty
    cells dropped and a cell's paragraphs joined by a space."""
    return " | ".join(" ".join(lines) for lines in cells_of(text) if lines)


def _share(old: list[str], new: str) -> list[str]:
    """``new``'s words shared among the cell's paragraphs ``old``, each word
    going to the paragraph whose word it matches or replaces, so a cell keeps
    its paragraphs and each keeps its look."""
    owner = [(k, w) for k, words in enumerate(old) for w in words.split()]
    words = new.split()
    if not owner:
        return [" ".join(words)] + [""] * (len(old) - 1)
    out: list[list[str]] = [[] for _ in old]
    sm = difflib.SequenceMatcher(a=[w for _, w in owner], b=words, autojunk=False)
    for _op, i1, i2, j1, j2 in sm.get_opcodes():
        for j in range(j1, j2):
            i = i1 + (j - j1) * (i2 - i1) // (j2 - j1) if i2 > i1 else max(i1 - 1, 0)
            out[owner[i][0]].append(words[j])
    return [" ".join(w) for w in out]


def _strip_marks(el: Any) -> Any:
    for mark in list(el.iter(f"{_W}bookmarkStart", f"{_W}bookmarkEnd")):
        mark.getparent().remove(mark)
    for x in el.iter():
        for k in [k for k in x.attrib if k.endswith("}paraId") or k.endswith("}textId")]:
            del x.attrib[k]
    return el


class _Writer:
    def __init__(self, ed: inplace.Edit) -> None:
        self.ed = ed
        self.body = list(ed.doc.element.body)
        self.els: dict[str, Any] = {}

    def el(self, bid: str) -> Any:
        if bid not in self.els:
            self.els[bid] = _element(self.body, bid)
        return self.els[bid]

    def paragraph(self, bid: str, what: str) -> Any:
        if _ROW.match(bid):
            raise WriteRefused(f"{what} names table row {bid}: a table row is never rewritten here")
        el = self.el(bid)
        if el.tag != f"{_W}p":
            raise WriteRefused(f"{what} names {bid}, which is not a paragraph")
        return el

    def row(self, e: SetText) -> None:
        """The cells of row ``e.id`` whose words ``e.text`` changes. The text
        gives every cell, empty ones included, or only the cells that hold
        words (the row's text as read). A cell that does not change is never
        touched."""
        m = _ROW.match(e.id)
        assert m is not None
        j = int(m.group(2))
        rows = list(self.el(e.id).iterchildren(f"{_W}tr"))
        if j >= len(rows):
            raise WriteRefused(f"no block {e.id} in the filed file")
        cells = list(rows[j].iter(f"{_W}tc"))
        full = [c for c in cells if blocks_mod.cell_text(c)]
        new = cells_of(e.text)
        if len(new) not in (len(cells), len(full)):
            raise WriteRefused(f"an edit of table row {e.id} gives {len(new)} cells for its {len(cells)}")
        own = list(rows[j].iterchildren(f"{_W}tc"))
        for cell, lines in zip(cells if len(new) == len(cells) else full, new, strict=True):
            self.cell(cell, lines, explicit=len(lines) > 1, j=j, c=own.index(cell) if cell in own else None)

    def cell(self, cell: Any, lines: list[str], *, explicit: bool, j: int, c: int | None) -> None:
        """One cell's paragraphs made ``lines``. Lines given one per paragraph
        set the paragraphs that differ, adding a paragraph like its neighbour
        or dropping one where the count differs; one line for a cell of
        several paragraphs shares its words among them."""
        paras = blocks_mod.cell_paragraphs(cell)
        old = [words for _, words in paras]
        if old == lines or (not explicit and " ".join(old) == " ".join(lines)):
            return
        if not paras:  # an empty cell: its first paragraph takes the words
            first = next(cell.iterchildren(f"{_W}p"), None)
            if first is None:
                raise WriteRefused(f"cell {c} of table row {j} has no paragraph to write in")
            paras, old = [(first, "")], [""]
        if not explicit:
            lines = _share(old, " ".join(lines)) if lines else [""] * len(old)
        if len(lines) == len(old):
            for (p, was), now in zip(paras, lines, strict=True):
                if was != now:
                    set_words(p, now)
                    self.ed.mark(p, _row_runs(j))
            return
        self._restructure([p for p, _ in paras], old, lines)
        self.ed.mark(cell, _cell_paras(j, c))

    def _restructure(self, paras: list[Any], old: list[str], lines: list[str]) -> None:
        last: Any = None
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=old, b=lines, autojunk=False).get_opcodes():
            if op == "equal":
                last = paras[i2 - 1]
                continue
            n = min(i2 - i1, j2 - j1)
            for k in range(n):
                set_words(paras[i1 + k], lines[j1 + k])
                last = paras[i1 + k]
            for p in paras[i1 + n : i2]:
                p.getparent().remove(p)
            for line in lines[j1 + n : j2]:
                like = last if last is not None else paras[i2]
                clone = _strip_marks(copy.deepcopy(like))
                set_words(clone, line)
                if last is not None:
                    last.addnext(clone)
                else:
                    like.addprevious(clone)
                last = clone

    def apply(self, e: PaperEdit) -> None:
        if isinstance(e, SetText) and _ROW.match(e.id):
            self.row(e)
        elif isinstance(e, SetText):
            p = self.paragraph(e.id, "an edit")
            set_words(p, e.text)
            self.ed.mark(p, Allow.RUNS)
            self.ed.mark(p, Allow.MARKER_LINE)
        elif isinstance(e, Remove):
            p = self.paragraph(e.id, "a removal")
            if self.ed.top(p) is not p:
                raise WriteRefused(f"a removal names {e.id}, inside a text box")
            p.getparent().remove(p)
            if p in self.ed.added:
                self.ed.added.discard(p)
            else:
                self.ed.removed += 1
        else:
            like = self.paragraph(e.like, "an insert")
            if self.ed.top(like) is not like:
                raise WriteRefused(f"an insert clones {e.like}, inside a text box")
            clone = _strip_marks(copy.deepcopy(like))
            set_words(clone, e.text)
            self.ed.top(self.el(e.after)).addnext(clone)
            self.ed.added.add(clone)
            self.els[e.new_id] = clone


def write(paper: Paper, edits: list[PaperEdit], source: Path | bytes) -> Written:
    """``edits`` made in ``source``, the file ``paper`` was read from, and the
    proof: every leaf that changed is one an edit names, every other part is
    the filed XML, and the written file reads back as ``apply(paper.blocks,
    edits)``."""
    import docx

    blob = source if isinstance(source, bytes) else Path(source).read_bytes()
    ed = inplace.Edit(docx.Document(io.BytesIO(blob)))
    filed = blocks_mod.from_document(ed.doc)
    if [(b.id, b.text) for b in filed] != [(b.id, b.text) for b in paper.blocks]:
        raise WriteRefused("the paper was not read from this file: its blocks differ")
    want = [b.text for b in apply(paper.blocks, edits)]  # refuses an id that is not there, first
    before = inplace.snapshot(ed)
    w = _Writer(ed)
    for e in edits:
        w.apply(e)
    buf = io.BytesIO()
    ed.doc.save(buf)
    out = buf.getvalue()
    problems = xmlproof.prove_body(ed, before, blob, out)
    problems += [f"{name} changed, and no edit names it" for name in xmlproof.parts_differ(blob, out)]
    got = [b.text for b in blocks_mod.from_document(docx.Document(io.BytesIO(out)))]
    if got != want:
        at = next((k for k, (x, y) in enumerate(zip(got, want)) if x != y), min(len(got), len(want)))
        problems.append(f"the written file does not read as the edits: block {at + 1} ({len(got)} for {len(want)})")
    return Written(out, problems)


__all__ = ["Insert", "PaperEdit", "Remove", "SetText", "WriteRefused", "Written", "apply", "set_words", "write"]
