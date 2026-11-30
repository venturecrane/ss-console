"""Response and amended-response operations on the paper model (design.md
sections 2 to 4, slice 4). Shadow only: no lane calls this yet.

Today three readers find a filed response's structure with regexes of their
own over the markdown ``revise/prior.py`` makes of the Word file:
``revise/responses.read`` (``_HEAD``/``_head``), ``exhibit_index.read_responses``
and ``amended.our_responses``. Here the same answers come from the ``Paper``
the slice-1 reader built straight from the Word blocks:

* :func:`of` turns a response paper (``responses_to_*``, an amended or
  supplemental response, or an index of exhibits filed alone) into
  :class:`Responses`: per number the request as restated, the objections, the
  answer and the exhibits it cites, plus the index of exhibits as rows;
* :func:`subset` is the amended paper's items, only the challenged numbers;
* :func:`carry_over` says which items of an amended paper keep the answer
  served before.

What counts as an objection, an answer or a cite is the reader's split
(``read._item``); this module only joins block ids back to their words. The
exhibit letters a response cites are read with ``exhibit_index.letters_in``,
the rule the live lane uses, so a disagreement in the shadow comparison
(``responses_rehearse``) is a disagreement in structure, never in that rule.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from ..exhibit_index import letters_in
from . import blocks as blocks_mod, read as read_mod, vocab
from .model import Block, Item, Paper, Unread

#: The paper types this module reads.
INDEX_ONLY = "index_of_exhibits"
AMENDED = "amended"
RESPONSE_PREFIX = "responses_to_"
#: A block in the response that objects (the reader's own split, for the words
#: a response heading carries on its own line: "RESPONSE TO ... NO. 3: Objection.").
_OBJECTS = re.compile(r"(?i)\bobjects?\b|^\W*objections?\b")
#: An exhibit's index line: "EXHIBIT B: TITLE", "EXHIBIT B - TITLE", "EXHIBIT AA TITLE".
_EXHIBIT = re.compile(r"^\W*(?i:EXHIBIT)\s+([A-Z]{1,2})\b\s*[:.\-–—]?\s*(.*)$")
#: An index table's first cell naming an exhibit: "A", "EXHIBIT A", "Exhibit AA".
_EXHIBIT_CELL = re.compile(r"^\W*(?:(?i:EXHIBIT)\s+)?([A-Z]{1,2})\W*$")


class NotResponses(ValueError):
    """The paper is not a response, an amended response or an index of exhibits."""


class NotAnswered(ValueError):
    """Numbers asked for that the paper does not answer."""

    def __init__(self, numbers: list[int]) -> None:
        super().__init__(f"the paper does not answer No(s). {', '.join(str(n) for n in numbers)}")
        self.numbers = numbers


@dataclass(frozen=True)
class IndexRow:
    """One exhibit in the index: its letter, its title, and the lines listed
    under it (an index table's further cells, or the paragraphs after its line)."""

    letter: str
    title: str
    lines: tuple[str, ...]
    ids: tuple[str, ...]


@dataclass(frozen=True)
class Response:
    number: int
    label: str
    #: The request as restated, its label line ("SPECIAL INTERROGATORY NO. 3:") dropped.
    request: str
    objections: tuple[str, ...]
    answer: tuple[str, ...]
    #: The exhibit letters the response's words name, in order, once each.
    cites: tuple[str, ...]
    request_ids: tuple[str, ...]
    head_id: str | None
    objection_ids: tuple[str, ...]
    answer_ids: tuple[str, ...]
    #: The answer blocks the reader marked as citing (Bates, an exhibit).
    cite_ids: tuple[str, ...]

    @property
    def answered(self) -> bool:
        """The response has words of its own after its heading."""
        return bool(self.objections or self.answer)

    @property
    def words(self) -> str:
        """The response's own words on one line: objections, then the answer."""
        return " ".join(" ".join((*self.objections, *self.answer)).split())


@dataclass(frozen=True)
class Responses:
    type: str
    #: The title names an amended or supplemental paper (it answers a subset).
    amended: bool
    items: tuple[Response, ...]
    index: tuple[IndexRow, ...]

    @property
    def numbers(self) -> list[int]:
        return [r.number for r in self.items]

    def by_number(self) -> dict[int, Response]:
        return {r.number: r for r in self.items}

    @property
    def is_index(self) -> bool:
        return not self.items and bool(self.index)


def is_response_type(kind: str) -> bool:
    return kind.startswith(RESPONSE_PREFIX) or kind in (AMENDED, INDEX_ONLY)


def of(paper: Paper) -> Responses:
    """The paper's responses by number and its index of exhibits."""
    if not is_response_type(paper.type):
        raise NotResponses(f"a {paper.type} paper holds no responses")
    by_id = {b.id: b for b in paper.blocks}
    items = tuple(_response(it, by_id) for it in paper.items)
    if paper.type.startswith(RESPONSE_PREFIX) and any(r.head_id is None for r in items):
        missing = next(r.number for r in items if r.head_id is None)
        raise NotResponses(f"item {missing} carries no response heading")
    title = " ".join(by_id[i].text for i in paper.title.ids if i in by_id)
    amended = paper.type == AMENDED or bool(vocab.PARTIAL.search(vocab.norm(title)))
    return Responses(paper.type, amended, items, index_rows([by_id[i] for i in paper.index.ids if i in by_id]))


def read_docx(path: Path) -> Responses | Unread:
    """A filed response file read by the paper reader; Unread when the reader
    cannot read it or it holds no responses."""
    got = read_mod.read(blocks_mod.read_docx(path))
    if isinstance(got, Unread):
        return got
    try:
        return of(got)
    except NotResponses as e:
        return Unread("type", None, str(e))


def _texts(ids: list[str], by_id: dict[str, Block]) -> list[str]:
    return [by_id[i].text for i in ids if i in by_id]


def _drop_label(text: str) -> str:
    """A request's words with its label ("SPECIAL INTERROGATORY NO. 3:") off the front."""
    m = vocab.LABEL.match(text)
    return text[m.end() :].strip() if m else text.strip()


def _head_words(block: Block | None) -> str:
    """The words a response heading carries after "RESPONSE TO ... NO. n:"."""
    if block is None:
        return ""
    m = vocab.RESPONSE.match(block.text)
    return block.text[m.end() :].lstrip(" :.").strip() if m else ""


def _response(it: Item, by_id: dict[str, Block]) -> Response:
    request = _drop_label(" ".join(_texts(it.request, by_id)))
    objections, answer = _texts(it.objections, by_id), _texts(it.answer, by_id)
    inline = _head_words(by_id.get(it.response_head or ""))
    if inline and _OBJECTS.search(inline):
        objections.insert(0, inline)
    elif inline:
        answer.insert(0, inline)
    words = " ".join((*objections, *answer))
    return Response(
        number=it.number,
        label=it.label,
        request=" ".join(request.split()),
        objections=tuple(objections),
        answer=tuple(answer),
        cites=tuple(letters_in(words)),
        request_ids=tuple(it.request),
        head_id=it.response_head,
        objection_ids=tuple(it.objections),
        answer_ids=tuple(it.answer),
        cite_ids=tuple(it.cites),
    )


# ---- the index of exhibits ---------------------------------------------------------------------


def _row_start(b: Block) -> tuple[str, str, list[str]] | None:
    """(letter, title, further cells) when the block opens an exhibit's row."""
    if b.in_table:
        cells = [c.strip() for c in b.text.split(" | ")]
        m = _EXHIBIT_CELL.match(cells[0])
        if m:
            return m.group(1), cells[1] if len(cells) > 1 else "", cells[2:]
        m = _EXHIBIT.match(cells[0])
        return (m.group(1), " ".join(m.group(2).split()), cells[1:]) if m else None
    m = _EXHIBIT.match(b.text)
    return (m.group(1), " ".join(m.group(2).split()), []) if m else None


def index_rows(region: list[Block]) -> tuple[IndexRow, ...]:
    """The exhibits an index region lists, in order. The region's title line
    and a header row open nothing; the rows end at a date or signature line,
    which the reader leaves in the index region when the index sits before
    the closing."""
    rows: list[tuple[str, str, list[str], list[str]]] = []
    for b in region:
        if vocab.CLOSING.match(b.text):
            break
        start = _row_start(b)
        if start is not None:
            letter, title, lines = start
            rows.append((letter, title, list(lines), [b.id]))
        elif rows and vocab.title_region(b.text) != "index":
            rows[-1][2].append(b.text)
            rows[-1][3].append(b.id)
    return tuple(IndexRow(letter, title, tuple(lines), tuple(ids)) for letter, title, lines, ids in rows)


# ---- amended operations ------------------------------------------------------------------------


def subset(rs: Responses, numbers: list[int]) -> Responses:
    """The amended paper's items: only the challenged ``numbers``, in rising
    order, each as served. ``NotAnswered`` names a challenged number the paper
    does not answer, so a letter's number is never invented an answer."""
    by = rs.by_number()
    want = sorted(set(numbers))
    missing = [n for n in want if n not in by]
    if missing:
        raise NotAnswered(missing)
    return replace(rs, amended=True, items=tuple(by[n] for n in want))


def _same(a: Response, b: Response) -> bool:
    return vocab.norm(a.words) == vocab.norm(b.words)


def carry_over(prior: Responses, amended: Responses) -> list[int]:
    """The numbers of the amended paper whose response is the one served
    before, word for word (case, spacing and punctuation aside): the items
    whose old answer carried over. ``NotAnswered`` when the amended paper
    answers a number the prior paper did not."""
    before = prior.by_number()
    missing = [r.number for r in amended.items if r.number not in before]
    if missing:
        raise NotAnswered(missing)
    return [r.number for r in amended.items if _same(r, before[r.number])]
