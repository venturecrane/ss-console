"""The edit-row contract, and where each row lands in the filed document.

A row is ``{ask?, region, old, new, source?}`` (a replace, the default),
``{ask?, op: "insert", after, new, like?, source?}`` (a new paragraph after the
block ``after`` names, formatted as the block ``like`` names, or as ``after``
when it is a paragraph, else the nearest paragraph before it) or
``{ask?, op: "delete", region, old}`` (the block removed; ``old`` is its whole
text as the inputs verb lists it), and nothing else (``structure.py`` places
and makes the inserts and deletes):

* ``ask``: the request's ask the row serves, numbered from 1 (``asks.split``);

* ``region``: ``"block:N"``, the N-th block (1-based) as the revise code reads
  the filed body (``revise.inplace.filed_blocks``: one block per non-empty
  paragraph or table, the numbering its proof messages use), or
  ``"anchor:TEXT"``, the one block whose text holds TEXT;
* ``old``: the exact words in the document now (never empty);
* ``new``: the words wanted in their place (empty removes them);
* ``source``: ``{file, page?, quote}``, the verbatim quote that supports any
  fact ``new`` brings in.

``parse`` is the shape: anything else is ``Malformed``. ``locate`` is the
place: each ``old`` occurs exactly once in the whole body (overlapping
occurrences counted, on word boundaries: ``occurrences``) and that once is
inside the named block, within one paragraph and on its words (``old`` holds no
tab or line break, so it never spans one); two rows never overlap. A row that fails is a named
reason, never a guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, TypeGuard

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_REGION = re.compile(r"^(block:[1-9]\d*|anchor:\S.*)$", re.S)
_ROW_KEYS = {"region", "old", "new", "source", "ask"}
_INSERT_KEYS = {"op", "after", "new", "like", "source", "ask"}
_DELETE_KEYS = {"op", "region", "old", "ask"}
OPS = ("replace", "insert", "delete")
_SOURCE_KEYS = {"file", "page", "quote"}
#: Text a paragraph holds outside its words: a nested paragraph's (a text box).
_SKIP = {f"{_W}txbxContent", f"{_W}del", f"{_W}moveFrom"}


@dataclass(frozen=True)
class Source:
    file: str
    quote: str
    page: int | None = None


@dataclass(frozen=True)
class Edit:
    """One row. An insert's ``region`` is its ``after`` and its ``old`` is empty."""

    region: str
    old: str
    new: str
    source: Source | None = None
    ask: int | None = None
    op: str = "replace"
    like: str | None = None


@dataclass(frozen=True)
class Reason:
    """Why a row (``edit``: its index, or None for the whole set) is refused."""

    code: str
    edit: int | None
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "edit": self.edit, "detail": self.detail}


class Malformed(ValueError):
    def __init__(self, reasons: list[Reason]) -> None:
        super().__init__("; ".join(f"{r.code}: {r.detail}" for r in reasons))
        self.reasons = reasons


def _source(src: Any) -> Source | str | None:
    """The row's source, None, or the sentence saying why it is not one."""
    if src is None:
        return None
    if not isinstance(src, dict) or set(src) - _SOURCE_KEYS:
        return f"source has only {sorted(_SOURCE_KEYS)}"
    f, q, page = src.get("file"), src.get("quote"), src.get("page")
    if not isinstance(f, str) or not f or not isinstance(q, str) or not q.strip():
        return "source names a file and a quote"
    if page is not None and (isinstance(page, bool) or not isinstance(page, int)):
        return "source page is a number"
    return Source(f, q, page)


def _region_ok(v: Any) -> TypeGuard[str]:
    return isinstance(v, str) and bool(_REGION.match(v))


def _structural(row: dict[str, Any], ask: int | None) -> Edit | str:
    """An insert or a delete row, or why it is not one."""
    op = row["op"]
    keys = _INSERT_KEYS if op == "insert" else _DELETE_KEYS
    if set(row) - keys:
        return f"unknown keys {sorted(set(row) - keys)} for op {op!r}"
    if op == "delete":
        old = row.get("old")
        if not _region_ok(row.get("region")):
            return "region is 'block:N' or 'anchor:TEXT'"
        if not isinstance(old, str) or not old.strip():
            return "a delete's old is the block's whole text"
        return Edit(row["region"], old, "", None, ask, "delete")
    after, new, like = row.get("after"), row.get("new"), row.get("like")
    if not _region_ok(after):
        return "after is 'block:N' or 'anchor:TEXT'"
    if like is not None and not _region_ok(like):
        return "like is 'block:N' or 'anchor:TEXT'"
    if not isinstance(new, str) or not new.strip() or any(c in new for c in "\t\n\r"):
        return "an insert's new is the words of one paragraph: no tab or line break"
    src = _source(row.get("source"))
    if isinstance(src, str):
        return src
    return Edit(after, "", new, src, ask, "insert", like)


def _row(i: int, row: Any) -> tuple[Edit | None, list[Reason]]:
    bad = lambda d: (None, [Reason("edit_malformed", i, d)])  # noqa: E731 - a one-line local builder of the malformed-edit result
    if not isinstance(row, dict):
        return bad("a row is an object")
    ask = row.get("ask")
    if ask is not None and (isinstance(ask, bool) or not isinstance(ask, int) or ask < 1):
        return bad("ask is the number of the ask the row serves, from 1")
    op = row.get("op", "replace")
    if op not in OPS:
        return bad(f"op is one of {list(OPS)}")
    if op != "replace":
        got = _structural(row, ask)
        return (got, []) if isinstance(got, Edit) else bad(got)
    extra = set(row) - _ROW_KEYS - {"op"}
    if extra:
        return bad(f"unknown keys {sorted(extra)}")
    region, old, new = row.get("region"), row.get("old"), row.get("new")
    if not _region_ok(region):
        return bad("region is 'block:N' or 'anchor:TEXT'")
    if not isinstance(old, str) or not old:
        return bad("old is the non-empty current text")
    if not isinstance(new, str):
        return bad("new is text")
    if old == new:
        return bad("old and new are the same")
    if any(c in s for s in (old, new) for c in "\t\n\r"):
        return bad("old and new are words in one paragraph: no tab or line break")
    src = _source(row.get("source"))
    if isinstance(src, str):
        return bad(src)
    return Edit(region, old, new, src, ask), []


def parse(rows: Any) -> list[Edit]:
    """The rows as edits; ``Malformed`` names every row that is not one."""
    if not isinstance(rows, list) or not rows:
        raise Malformed([Reason("edit_malformed", None, "the edits are a non-empty list")])
    out, why = [], []
    for i, r in enumerate(rows):
        e, bad = _row(i, r)
        why += bad
        if e is not None:
            out.append(e)
    if why:
        raise Malformed(why)
    return out


# ---- the document's words ---------------------------------------------------------------
@dataclass
class Para:
    """One paragraph: its block, its text, and per character the ``w:t`` that
    holds it and where (None: a tab or break, never editable)."""

    block: int  # 0-based index in ``filed_blocks``; -1 for a paragraph no block reads
    p: Any
    text: str
    chars: list[tuple[Any, int] | None] = field(default_factory=list)


def _inside(el: Any, p: Any) -> bool:
    up = el.getparent()
    while up is not None and up is not p:
        if up.tag in _SKIP or up.tag == f"{_W}p":
            return False
        up = up.getparent()
    return up is p


def read_para(p: Any, block: int) -> Para:
    out = Para(block, p, "")
    parts: list[str] = []
    for el in p.iter(f"{_W}t", f"{_W}tab", f"{_W}br", f"{_W}cr"):
        if not _inside(el, p):
            continue
        if el.tag == f"{_W}t":
            t = el.text or ""
            parts.append(t)
            out.chars += [(el, k) for k in range(len(t))]
        else:
            parts.append("\t" if el.tag == f"{_W}tab" else "\n")
            out.chars.append(None)
    out.text = "".join(parts)
    return out


def paragraphs(doc: Any) -> tuple[list[Any], list[Para]]:
    """(the blocks' elements in revise numbering, every body paragraph read)."""
    from ..revise import inplace

    tops = [el for el, _md in inplace.filed_blocks(inplace.Edit(doc))]
    where = {el: i for i, el in enumerate(tops)}
    out = []
    for p in doc.element.body.iter(f"{_W}p"):
        top = p
        while top.getparent() is not None and top.getparent() is not doc.element.body:
            top = top.getparent()
        if _inside_body_p(p, doc):
            out.append(read_para(p, where.get(top, -1)))
    return tops, out


def _inside_body_p(p: Any, doc: Any) -> bool:
    up = p.getparent()
    while up is not None and up is not doc.element.body:
        if up.tag in _SKIP or up.tag == f"{_W}p":
            return False
        up = up.getparent()
    return True


def block_text(paras: list[Para], block: int) -> str:
    return "\n".join(x.text for x in paras if x.block == block)


@dataclass(frozen=True)
class Spot:
    """Where one row lands: its paragraph and the character span of ``old``."""

    edit: int
    para: Para
    start: int
    end: int


def region_block(region: str, tops: list[Any], paras: list[Para]) -> int | None:
    if region.startswith("block:"):
        n = int(region.split(":", 1)[1]) - 1
        return n if n < len(tops) else None
    want = region.split(":", 1)[1]
    hits = {x.block for x in paras if x.block >= 0 and want in block_text(paras, x.block)}
    return hits.pop() if len(hits) == 1 else None


def occurrences(old: str, text: str) -> list[int]:
    """Where ``old`` starts in ``text``: every occurrence, overlapping ones
    counted, and only on word boundaries (an ``old`` that starts or ends with a
    letter or digit never lands inside a longer word: "routine" is not in
    "routines")."""
    head = r"(?<!\w)" if old[:1].isalnum() or old[:1] == "_" else ""
    tail = r"(?!\w)" if old[-1:].isalnum() or old[-1:] == "_" else ""
    return [m.start() for m in re.finditer(f"(?={head}{re.escape(old)}{tail})", text)]


def locate(edits: list[Edit], tops: list[Any], paras: list[Para]) -> tuple[list[Spot], list[Reason]]:
    spots: list[Spot] = []
    why: list[Reason] = []
    for i, e in enumerate(edits):
        if e.op != "replace":
            continue  # an insert or a delete: ``structure.locate``
        block = region_block(e.region, tops, paras)
        if block is None:
            why.append(Reason("region_unknown", i, f"{e.region[:80]!r} names no one block"))
            continue
        hits = [(x, at) for x in paras for at in occurrences(e.old, x.text)]
        if not hits:
            why.append(Reason("old_not_found", i, f"{e.old[:80]!r} is not in the document"))
        elif len(hits) > 1:
            why.append(Reason("old_not_unique", i, f"{e.old[:80]!r} occurs {len(hits)} times"))
        elif hits[0][0].block != block:
            why.append(Reason("old_outside_region", i, f"{e.old[:80]!r} is not in {e.region[:80]!r}"))
        else:  # ``old`` holds no tab or break (``parse``), so its span is all words
            x, at = hits[0]
            spots.append(Spot(i, x, at, at + len(e.old)))
    for a in spots:
        for b in spots:
            if a.edit < b.edit and a.para is b.para and a.start < b.end and b.start < a.end:
                why.append(Reason("edits_overlap", b.edit, f"rows {a.edit} and {b.edit} change the same words"))
    return spots, why


__all__ = [
    "OPS",
    "Edit",
    "Malformed",
    "Para",
    "Reason",
    "Source",
    "Spot",
    "block_text",
    "locate",
    "occurrences",
    "paragraphs",
    "parse",
    "region_block",
]
