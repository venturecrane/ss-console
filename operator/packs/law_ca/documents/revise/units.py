"""A delivered Word file read as addressable units, from its ``word/document.xml`` with the standard library.

The body's top-level paragraphs and tables are read in order and each belongs to one unit:

- caption fields (``caption:court``, ``caption:case_number``, ``caption:title``), read before the first item
  or heading, in a caption table's cells too;
- numbered items (``item:7``, ``item:6.1``): a request or response heading ("SPECIAL INTERROGATORY NO. 7:",
  "RESPONSE TO REQUEST FOR PRODUCTION NO. 7:") and the paragraphs after it. A response divides into its
  objections (the paragraphs it opens with that are objections) and its answer (the rest);
- headed sections (``section:3``, counted from the first heading): a heading paragraph and the body under it;
- the exhibit index ("INDEX OF EXHIBITS" and what follows it) and the signature block (from "Dated" or
  "Respectfully submitted" to the end of the body, the signature table included);
- every other paragraph with words (``para:12``, numbered among the body's top-level paragraphs).

Each unit's parts are text a reader sees; where each part sits is kept as pieces (a paragraph's span and the
label words it opens with that a change must keep), for apply.py and prove.py.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from packs.law_ca.wordxml import Span, WordError, first, read_xml, runs_text, spans

_LABEL = (
    r"(SPECIAL INTERROGATORY|FORM INTERROGATORY|REQUEST FOR PRODUCTION(?: OF DOCUMENTS)?|REQUEST FOR ADMISSION"
    r"|INTERROGATORY)"
)
#: A request or response heading, with what follows it in the same paragraph. The number is followed by
#: ":" "." ")" or a dash, or ends the paragraph, as propounded._LABELS reads a label: a sentence that only
#: opens with one ("Special Interrogatory No. 1 asks for ...") is no heading (review 2026-12-07).
HEAD = re.compile(
    r"^\s*((?:RESPONSE\s+TO\s+)?" + _LABEL + r"\s+NO\.?\s*(\d+(?:\.\d+)?)\s*(?:[:.)\-–]|(?=\s*$)))\s*(.*)$",
    re.I | re.S,
)
_CLOSING = re.compile(r"^\s*(?:DATED\b|DATE:|RESPECTFULLY\b)", re.I)
_INDEX = re.compile(r"^\s*INDEX\s+OF\s+EXHIBITS\s*:?\s*$", re.I)
_NOTES = re.compile(r"^\s*(?:NOTES\s+FOR\s+THE\s+ATTORNEY|ATTORNEY(?:'S|’S)?\s+NOTES)\s*:?\s*$", re.I)
_CASE_NO = re.compile(r"^(\s*Case\s+(?:No\.?|Number)\s*:?)\s*(.*)$", re.I | re.S)
_TITLE_WORDS = re.compile(r"\b(RESPONSES?|BRIEF|MEMORANDUM|REQUESTS?|INTERROGATORIES|OUTLINE)\b")
_HEADING_STYLE = re.compile(r'<w:pStyle w:val="(?:[Hh]eading\d*|[^"]*[Hh]eading[^"]*)"')
_OUTLINE = re.compile(r"<w:outlineLvl ")
_BOLD = re.compile(r"<w:b(?:\s+w:val=\"(?:1|true|on)\")?\s*/>")

# The one objection reader: a paragraph is an objection when it opens with "Objection(s)" or with
# "[To the extent ..., ]<subject> [further|also] objects" ("object" after a plural subject); never a
# negated one ("does not object") nor a lead-in ("Without waiving that objection, ...").
_NOT_SUBJECT = (
    r"(?:not|no|never|without|subject|notwithstanding|will|shall|does|did|do|has|have|had|is|are|was|were"
    r"|can|cannot|may|would|should|could|must)"
)
_SUBJECT = rf"(?:(?!{_NOT_SUBJECT}\b)[\w.'&-]+,?\s+){{1,8}}?"
_EXTENT = r"(?:to\s+the\s+extent\b[^.]*?,\s+)?"
OBJECTION = re.compile(
    rf"(?i)^\W*(?:objections?\b|{_EXTENT}{_SUBJECT}(?:(?:further|also)\s+)?(?:objects\b|(?<=s )object\b))"
)


class UnitsError(WordError):
    """Not a Word file code can read as units."""


@dataclass(frozen=True)
class Piece:
    """One paragraph of a part: where it is, and the label words it opens with that a change keeps."""

    span: Span
    keep: str = ""


@dataclass(frozen=True)
class Unit:
    id: str
    kind: str  # item | section | caption | paragraph | signature | exhibit_index
    number: str | None
    label: str
    parts: dict[str, str]


@dataclass
class Units:
    """The document's units in order, and where each part of each sits in ``xml``."""

    xml: str
    units: tuple[Unit, ...]
    shape: str  # items | sections | plain
    _pieces: dict[tuple[str, str], list[Piece]] = field(default_factory=dict)
    _regions: dict[str, Span] = field(default_factory=dict)
    _labels: dict[str, list[Span]] = field(default_factory=dict)

    def unit(self, unit_id: str) -> Unit | None:
        return next((u for u in self.units if u.id == unit_id), None)

    def items(self) -> list[Unit]:
        return [u for u in self.units if u.kind == "item"]

    def item(self, number: str) -> Unit | None:
        return self.unit(f"item:{number}")

    def sections(self) -> list[Unit]:
        return [u for u in self.units if u.kind == "section"]

    def sections_named(self, request_words: str) -> list[Unit]:
        """The sections whose heading's every word appears in ``request_words``."""
        have = set(words(request_words))
        return [u for u in self.sections() if words(u.label) and set(words(u.label)) <= have]

    def quoted(self, text: str) -> list[Unit]:
        """The units with a part whose words hold ``text``'s words in a row."""
        want = " ".join(words(text))
        if not want:
            return []
        return [u for u in self.units if any(want in " ".join(words(t)) for t in u.parts.values())]

    def caption(self, name: str) -> Unit | None:
        return self.unit(f"caption:{name}")

    def pieces(self, unit_id: str, part: str) -> list[Piece]:
        """Where a unit's part sits, paragraph by paragraph; [] for a part the unit does not have."""
        return list(self._pieces.get((unit_id, part), []))

    def region(self, unit_id: str) -> Span:
        """From the unit's first paragraph to its last."""
        return self._regions[unit_id]

    def labels(self, unit_id: str) -> list[Span]:
        """An item's heading paragraphs (its request's and its response's)."""
        return list(self._labels.get(unit_id, []))


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def read(docx: bytes) -> Units:
    try:
        xml = read_xml(docx)
    except WordError as exc:
        raise UnitsError(str(exc)) from exc
    return read_document_xml(xml)


# -- the body as blocks ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Block:
    kind: str  # p | tbl
    span: Span
    text: str
    index: int  # among the body's top-level paragraphs, from 1; 0 for a table


def _blocks(xml: str) -> list[_Block]:
    body = spans(xml, "w:body")
    if not body:
        raise UnitsError("the document has no body")
    b = body[0]
    inner = Span(xml.index(">", b.start) + 1, b.end - len("</w:body>"))
    tables = spans(xml, "w:tbl", inner.start, inner.end)
    out: list[_Block] = [_Block("tbl", t, "", 0) for t in tables]
    for p in spans(xml, "w:p", inner.start, inner.end):
        if not any(t.start <= p.start < t.end for t in tables):
            out.append(_Block("p", p, runs_text(xml[p.start : p.end]), 0))
    out.sort(key=lambda blk: blk.span.start)
    n, numbered = 0, []
    for blk in out:
        if blk.kind == "p":
            n += 1
            blk = _Block("p", blk.span, blk.text, n)
        numbered.append(blk)
    return numbered


def _is_heading(xml: str, blk: _Block) -> bool:
    """A heading paragraph: a heading style, an outline level, or a short line all in bold."""
    if blk.kind != "p" or not blk.text.strip():
        return False
    p = xml[blk.span.start : blk.span.end]
    p_pr = first(p, "w:pPr")
    if _HEADING_STYLE.search(p_pr) or _OUTLINE.search(p_pr) or _NOTES.match(blk.text):
        return True
    runs = [xml[blk.span.start + r.start : blk.span.start + r.end] for r in spans(p, "w:r")]
    texted = [r for r in runs if runs_text(r).strip()]
    short = len(blk.text.split()) <= 12 and not blk.text.rstrip().endswith((".", ",", ";"))
    return short and bool(texted) and all(_BOLD.search(first(r, "w:rPr")) for r in texted)


def objects(text: str) -> bool:
    return bool(OBJECTION.match(" ".join(text.split())))


# -- reading -------------------------------------------------------------------------------------------


class _Reader:
    def __init__(self, xml: str) -> None:
        self.xml = xml
        self.blocks = _blocks(xml)
        self.units: list[tuple[int, Unit]] = []
        self.pieces: dict[tuple[str, str], list[Piece]] = {}
        self.regions: dict[str, Span] = {}
        self.labels: dict[str, list[Span]] = {}
        self.taken: set[int] = set()  # block positions that belong to a unit

    def add(self, unit: Unit, parts: dict[str, list[Piece]], blocks: list[int]) -> None:
        for name, found in parts.items():
            self.pieces[(unit.id, name)] = found
        spans_ = [self.blocks[i].span for i in blocks]
        self.regions[unit.id] = Span(min(s.start for s in spans_), max(s.end for s in spans_))
        self.units.append((self.regions[unit.id].start, unit))
        self.taken.update(blocks)

    def text(self, pieces: list[Piece]) -> str:
        out = []
        for piece in pieces:
            words_ = runs_text(self.xml[piece.span.start : piece.span.end])
            out.append(words_[len(piece.keep) :].strip() if piece.keep else words_)
        return "\n".join(out)


def read_document_xml(xml: str) -> Units:
    r = _Reader(xml)
    closing = _closing_start(r)
    first_item = _read_items(r, closing)
    caption_end = first_item if first_item is not None else _first_body_heading(r, closing)
    _read_caption(r, caption_end)
    _read_sections(r, caption_end, closing, notes_only=first_item is not None)
    _read_closing(r, closing)
    _read_paragraphs(r)
    ordered = tuple(u for _, u in sorted(r.units, key=lambda pair: pair[0]))
    ids = [u.id for u in ordered]
    twice = sorted({i for i in ids if ids.count(i) > 1})
    if twice:
        # One id in two places: a change to it could land in either. Never guessed: the document is refused.
        raise UnitsError(f"{', '.join(twice)} heads more than one place in the document")
    kinds = {u.kind for u in ordered}
    shape = "items" if "item" in kinds else "sections" if "section" in kinds else "plain"
    return Units(xml, ordered, shape, r.pieces, r.regions, r.labels)


def _caption_like(text: str) -> bool:
    return bool(_CASE_NO.match(text)) or (text == text.upper() and ("COURT" in text or bool(_TITLE_WORDS.search(text))))


def _first_body_heading(r: _Reader, end: int) -> int:
    """Where the caption stops on a document of sections: its first heading that is not a caption line."""
    for i in range(end):
        if _is_heading(r.xml, r.blocks[i]) and not _caption_like(r.blocks[i].text):
            return i
    return end


def _closing_start(r: _Reader) -> int:
    """The position of the first block of the signature block or the exhibit index, or the end."""
    for i, blk in enumerate(r.blocks):
        if blk.kind == "p" and (_CLOSING.match(blk.text) or _INDEX.match(blk.text)):
            return i
    return len(r.blocks)


def _heads(r: _Reader, end: int) -> Iterator[tuple[int, re.Match[str]]]:
    for i in range(end):
        blk = r.blocks[i]
        m = HEAD.match(blk.text) if blk.kind == "p" else None
        if m:
            yield i, m


def _read_items(r: _Reader, end: int) -> int | None:
    """Every numbered item before ``end``; returns the position of the first item heading."""
    heads = list(_heads(r, end))
    groups: list[tuple[str, list[tuple[int, re.Match[str]]]]] = []
    for i, m in heads:
        number = m.group(3)
        if groups and groups[-1][0] == number:
            groups[-1][1].append((i, m))
        else:
            groups.append((number, [(i, m)]))
    for g, (number, labels) in enumerate(groups):
        stop = groups[g + 1][1][0][0] if g + 1 < len(groups) else _item_end(r, labels[-1][0], end)
        _read_item(r, number, labels, stop)
    return heads[0][0] if heads else None


def _item_end(r: _Reader, after: int, end: int) -> int:
    """Where the last item stops: at a table, a heading or the closing."""
    for i in range(after + 1, end):
        if r.blocks[i].kind == "tbl" or _is_heading(r.xml, r.blocks[i]):
            return i
    return end


def _read_item(r: _Reader, number: str, labels: list[tuple[int, re.Match[str]]], stop: int) -> None:
    unit_id = f"item:{number}"
    response = next(((i, m) for i, m in labels if m.group(1).upper().startswith("RESPONSE")), None)
    request = next(((i, m) for i, m in labels if not m.group(1).upper().startswith("RESPONSE")), None)
    first_at = labels[0][0]
    parts: dict[str, list[Piece]] = {}
    if request is not None:
        upto = response[0] if response is not None else stop
        parts["request"] = _body(r, request, upto)
    if response is not None:
        body = _body(r, response, stop)
        cut = 0
        while cut < len(body) and objects(r.text([body[cut]])):
            cut += 1
        parts["objections"], parts["answer"] = body[:cut], body[cut:]
        parts["whole"] = body
    else:
        parts["whole"] = parts.get("request", [])
    label = " ".join(labels[0][1].group(2).upper().split())
    texts = {name: r.text(found) for name, found in parts.items()}
    r.labels[unit_id] = [r.blocks[i].span for i, _ in labels]
    r.add(Unit(unit_id, "item", number, label, texts), parts, list(range(first_at, stop)))


def _body(r: _Reader, head: tuple[int, re.Match[str]], stop: int) -> list[Piece]:
    """A heading's own words after its label (when it has any) and the paragraphs after it, up to ``stop``."""
    i, m = head
    found: list[Piece] = []
    if m.group(4).strip():
        found.append(Piece(r.blocks[i].span, m.string[: m.end(1)]))
    for j in range(i + 1, stop):
        blk = r.blocks[j]
        if blk.kind == "p" and blk.text.strip() and not HEAD.match(blk.text):
            found.append(Piece(blk.span))
    return found


def _read_sections(r: _Reader, start: int, closing: int, *, notes_only: bool) -> None:
    """Every headed section from ``start``; on an items document only a notes heading starts one.

    A section before the closing runs to the next heading or the closing; one after it (the notes for the
    attorney) runs to the next heading or the end.
    """
    heads = [
        i
        for i in range(start, len(r.blocks))
        if i not in r.taken
        and _is_heading(r.xml, r.blocks[i])
        and (_NOTES.match(r.blocks[i].text) or (not notes_only and i < closing))
    ]
    for n, i in enumerate(heads, start=1):
        limit = closing if i < closing else len(r.blocks)
        stop = min(heads[n] if n < len(heads) else limit, limit)
        blocks = [j for j in range(i, stop) if j not in r.taken]
        body = [Piece(r.blocks[j].span) for j in blocks[1:] if r.blocks[j].kind == "p" and r.blocks[j].text.strip()]
        heading = [Piece(r.blocks[i].span)]
        texts = {"heading": r.text(heading), "whole": r.text(body)}
        unit = Unit(f"section:{n}", "section", None, r.blocks[i].text.strip(), texts)
        r.add(unit, {"heading": heading, "whole": body}, blocks)


def _cell_paragraphs(r: _Reader, end: int) -> Iterator[Span]:
    """Every paragraph before block ``end``, a table's cells included."""
    for blk in r.blocks[:end]:
        if blk.kind == "p":
            yield blk.span
        else:
            yield from spans(r.xml, "w:p", blk.span.start, blk.span.end)


def _read_caption(r: _Reader, end: int) -> None:
    found: dict[str, Piece] = {}
    for span in _cell_paragraphs(r, end):
        text = runs_text(r.xml[span.start : span.end])
        case = _CASE_NO.match(text)
        if case and "case_number" not in found:
            found["case_number"] = Piece(span, case.group(1))
        elif text.strip() and text == text.upper() and "COURT" in text and "court" not in found:
            found["court"] = Piece(span)
        elif text.strip() and text == text.upper() and _TITLE_WORDS.search(text) and "title" not in found:
            found["title"] = Piece(span)
    for name, piece in found.items():
        unit = Unit(f"caption:{name}", "caption", None, name, {"whole": r.text([piece])})
        r.pieces[(unit.id, "whole")] = [piece]
        r.regions[unit.id] = piece.span
        r.units.append((piece.span.start, unit))
    taken = {p.span for p in found.values()}
    r.taken.update(i for i, blk in enumerate(r.blocks) if blk.span in taken)


def _read_closing(r: _Reader, start: int) -> None:
    """The exhibit index and the signature block, from ``start`` to the end of the body."""
    index_at = next((i for i in range(start, len(r.blocks)) if _INDEX.match(r.blocks[i].text)), None)
    sign_end = index_at if index_at is not None else len(r.blocks)
    sign = [i for i in range(start, sign_end) if i not in r.taken]
    if sign and sign[0] != index_at:
        pieces = [Piece(r.blocks[i].span) for i in sign if r.blocks[i].kind == "p" and r.blocks[i].text.strip()]
        text = "\n".join(_block_text(r, i) for i in sign if _block_text(r, i).strip())
        r.add(Unit("signature", "signature", None, "signature", {"whole": text}), {"whole": pieces}, sign)
    if index_at is not None:
        rest = [i for i in range(index_at, len(r.blocks)) if i not in r.taken and not _NOTES.match(r.blocks[i].text)]
        stop = next((i for i in range(index_at + 1, len(r.blocks)) if _NOTES.match(r.blocks[i].text)), len(r.blocks))
        rest = [i for i in rest if i < stop]
        pieces = [Piece(r.blocks[i].span) for i in rest if r.blocks[i].kind == "p" and r.blocks[i].text.strip()]
        text = "\n".join(_block_text(r, i) for i in rest if _block_text(r, i).strip())
        r.add(Unit("exhibit_index", "exhibit_index", None, "exhibit_index", {"whole": text}), {"whole": pieces}, rest)


def _block_text(r: _Reader, i: int) -> str:
    blk = r.blocks[i]
    if blk.kind == "p":
        return blk.text
    return "\n".join(runs_text(r.xml[p.start : p.end]) for p in spans(r.xml, "w:p", blk.span.start, blk.span.end))


def _read_paragraphs(r: _Reader) -> None:
    for i, blk in enumerate(r.blocks):
        if i in r.taken or blk.kind != "p" or not blk.text.strip():
            continue
        unit = Unit(f"para:{blk.index}", "paragraph", None, "", {"whole": blk.text})
        r.add(unit, {"whole": [Piece(blk.span)]}, [i])


#: One written paragraph of a rewritten part, in order: ("keep", i, words) delivered paragraph i as it was;
#: ("edit", i, words) paragraph i with new words; ("add", i, words) a new paragraph after paragraph i (-1: before
#: the first). A delivered paragraph no step names is removed. i is the paragraph's place in the part.
Plan = tuple[tuple[str, int, str], ...]


class Unplanned(ValueError):
    """Which delivered paragraph a new line is cannot be told by structure: the job is held, never guessed."""


def _anchors(olds: Sequence[str], news: Sequence[str]) -> tuple[list[tuple[int, int]], int]:
    """The paragraphs whose words did not change, as the longest run of identical lines in order, and how many
    different such runs there are (more than one: two paragraphs say the same words)."""
    n, m = len(olds), len(news)
    lcs = [[0] * (m + 1) for _ in range(n + 1)]
    ways = [[1] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            match = 1 + lcs[i + 1][j + 1] if olds[i] == news[j] else -1
            best = max(match, lcs[i + 1][j], lcs[i][j + 1])
            count = ways[i + 1][j + 1] if match == best else 0
            count += ways[i + 1][j] if lcs[i + 1][j] == best else 0
            count += ways[i][j + 1] if lcs[i][j + 1] == best else 0
            if lcs[i + 1][j] == best and lcs[i][j + 1] == best and lcs[i + 1][j + 1] == best:
                count -= ways[i + 1][j + 1]  # a run that skips both i and j was counted twice
            lcs[i][j], ways[i][j] = best, count
    out, i, j = [], 0, 0
    while i < n and j < m:
        if olds[i] == news[j] and 1 + lcs[i + 1][j + 1] == lcs[i][j]:
            out.append((i, j))
            i, j = i + 1, j + 1
        elif lcs[i + 1][j] == lcs[i][j]:
            i += 1
        else:
            j += 1
    return out, ways[0][0]


def _gap(
    go: list[int], gn: list[int], after: int, news: Sequence[str], removable: set[int], props: Sequence[str] | None
) -> list[tuple[str, int, str]]:
    """Between two unchanged paragraphs: as many lines as paragraphs, each the one in its place; fewer lines,
    the paragraphs that may go (``removable``) exactly as many as went; more lines, added after the paragraph
    before them, or after the one paragraph there.

    Every paragraph of the run changed and none tells which line is its own: when the run's paragraphs carry
    byte-identical properties (``props``), which place a line takes changes nothing a reader sees, so fewer
    lines keep the first places and remove the rest (each of which may go), and more lines take every place and
    are added after the last (2026-12-14: a discovery shorten merging two objection paragraphs into one line,
    the day's most common revision). Paragraphs that differ in properties, anything else: Unplanned."""
    if len(gn) == len(go):
        return [("edit", i, news[j]) for i, j in zip(go, gn)]
    alike = props is not None and len({props[i] for i in go}) == 1
    if len(gn) < len(go):
        can = [i for i in go if i in removable]
        if len(can) == len(go) - len(gn):
            return [("edit", i, news[j]) for i, j in zip([i for i in go if i not in can], gn)]
        if alike and gn and set(go[len(gn) :]) <= removable:
            return [("edit", i, news[j]) for i, j in zip(go, gn)]
        raise Unplanned("which paragraph a taken-out line was cannot be told")
    if not go:
        return [("add", after, news[j]) for j in gn]
    if len(go) == 1 or alike:
        edits = [("edit", i, news[j]) for i, j in zip(go, gn)]
        return [*edits, *[("add", go[-1], news[j]) for j in gn[len(go) :]]]
    raise Unplanned("which paragraph an added line follows cannot be told")


def plan_lines(
    olds: Sequence[str],
    news: Sequence[str],
    keep: frozenset[int] = frozenset(),
    removable: set[int] | None = None,
    props: Sequence[str] | None = None,
) -> Plan:
    """Where each new line of a part goes, by structure, never by how alike two lines read (review of #4647:
    a guess by likeness deleted the wrong paragraph and its proof agreed). Paragraphs whose words did not change
    anchor the plan (they must be found in one way only); between two anchors, lines go by place (``_gap``).
    ``keep``: paragraphs that open with a label, never removed; ``removable``: those that may be removed (a
    located change: those whose every word is located; None: any); ``props``: each paragraph's properties as
    its file holds them (``_gap``: a run of alike paragraphs). Raises Unplanned."""
    anchors, ways = _anchors(olds, news)
    if ways > 1:
        raise Unplanned("the same words stand in more than one paragraph, so which is which cannot be told")
    may_go = set(range(len(olds))) if removable is None else set(removable)
    may_go -= set(keep)
    out: list[tuple[str, int, str]] = []
    prev_o = prev_n = -1
    for ai, aj in [*anchors, (len(olds), len(news))]:
        out += _gap(list(range(prev_o + 1, ai)), list(range(prev_n + 1, aj)), prev_o, news, may_go, props)
        if ai < len(olds):
            out.append(("keep", ai, olds[ai]))
        prev_o, prev_n = ai, aj
    return tuple(out)
