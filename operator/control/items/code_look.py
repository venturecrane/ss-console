"""How the files look: against the example the document began as, on the pages it prints to, and an exhibit's cover."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from control import supervisor_inputs
from control.checklist import Property
from control.checklist_run import Ctx, Fault, Found
from control.items import code_inputs as code
from control.items import code_tables

EMPTY_SHELF, CANNOT_SETTLE = "empty_shelf", "code_cannot_settle"
#: Differences told of one file: enough to see what kind they are.
TOLD = 8


# -- the starting example --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Look:
    """What a document looks like: its page setups, and how each paragraph that prints looks (supervisor_inputs
    ``Word.look``, styles and defaults resolved)."""

    pages: list[str]
    paragraphs: list[tuple[str, str]]  # (place, how it looks)

    @property
    def letters(self) -> set[str]:
        return {x for _, said in self.paragraphs for x in _letters(said)}


def _letters(look: str) -> set[str]:
    """The fonts and sizes a paragraph's look names, bold and the like aside."""
    said = look.partition("; ")[2].partition("; ")[0].split(" + ")
    return {m.group() for x in said if (m := re.match(r".+? [\d.]+ pt", x))}


def _look(data: bytes) -> _Look | None:
    word = supervisor_inputs.word(data)
    if word is None:
        return None
    pages, paragraphs = [], []
    for place, said in word.look():
        if place.startswith("page setup"):
            pages.append(said.partition("; page numbers from")[0])  # where its numbers begin is this paper's own
        else:
            paragraphs.append((place, said.partition(" | ")[0]))
    return _Look(pages, paragraphs)


def _broken(mine: _Look, firm: _Look) -> Iterator[tuple[str, str]]:
    """(place, what) no paper laid from this example would have: another page, or letters it nowhere uses."""
    for n, said in enumerate(mine.pages, 1):
        if said not in firm.pages:
            yield f"page setup {n}", f"the page is {said}; the example's is {' or '.join(firm.pages) or 'not given'}"
    for place, said in mine.paragraphs:
        if other := _letters(said) - firm.letters:
            yield place, f"{', '.join(sorted(other))}; the example has {', '.join(sorted(firm.letters)) or 'none'}"


def _unsettled(mine: _Look, firm: _Look) -> Iterator[tuple[str, str]]:
    """A paragraph set as none of the example's is: its own mistake, or a part the example had no need of."""
    known, told = {said for _, said in firm.paragraphs}, set[str]()
    for place, said in mine.paragraphs:
        if said not in known and said not in told:
            told.add(said)
            yield place, f"no paragraph of the example is set like this: {said}"


def _told(found: Sequence[tuple[str, str]]) -> str:
    more = f"; and {len(found) - TOLD} more" if len(found) > TOLD else ""
    return "; ".join(f"{place}: {what}" for place, what in found[:TOLD]) + more


def _start(ctx: Ctx, p: code.Piece, said: Mapping[str, Any]) -> Path | None:
    """What the document began as: a new version, the live copy it was made from; else the example recorded."""
    if p.revises:
        folder = ctx.row_home / "case-files" / "files"
        return next(iter(sorted(folder.glob(f"{p.revises} *"))), None) if folder.is_dir() else None
    return code.under(ctx.row_home, said["starting"]) if said.get("starting") else None


def _layout(ctx: Ctx, p: code.Piece, said: Mapping[str, Any] | None) -> Found:
    if said is None:
        why = "The build record does not know this file, so what it began as is not known. Start it from the example laid."
        return Found("broken", p.name, file=p.name, why=why)
    start = _start(ctx, p, said)
    if start is None and (p.paper.examples or p.revises):
        why = "It is not recorded which paper this began as. Start it from the one laid for it."
        return Found("broken", p.name, file=p.name, why=why)
    if start is None:
        return Found("not_verified", p.name, EMPTY_SHELF, p.name)
    firm, mine = _look(start.read_bytes()), _look(p.data())
    if firm is None:
        raise Fault("example_unreadable")
    if mine is None or not p.paper.paras:
        return Found("not_verified", p.name, CANNOT_SETTLE, p.name, why="No paragraph can be read from this file.")
    if broken := list(_broken(mine, firm)):
        return Found(
            "broken", p.name, file=p.name, place=broken[0][0], why=f"Not as the example has it: {_told(broken)}."
        )
    if other := list(_unsettled(mine, firm)):
        return Found("not_verified", p.name, CANNOT_SETTLE, p.name, other[0][0], why=_told(other))
    return Found("met", p.name)


def layout(ctx: Ctx, row: Property) -> list[Found]:
    made = code.drafted(ctx)
    known = code.built(ctx) if made else {}
    return [_layout(ctx, p, known.get(p.name)) for p in made] or [Found("met")]


# -- the tables, on the pages ----------------------------------------------------------------------------------


def rendered(data: bytes) -> list[str] | None:
    """The words of each page the document prints to; None when this machine could not print it."""
    from workrunner_adapters import result_format

    pages = result_format.render(data)
    if pages is None:  # it keeps a failure for as long as the process runs: the next pass is to try again
        result_format._PDFS.pop(result_format._sha(data), None)
    return pages


def _rows_lost(p: code.Piece) -> Found:
    if not p.paper.paras:
        return Found("not_verified", p.name, CANNOT_SETTLE, p.name, why="No table can be read from this file.")
    if not any(any(cell for cell in r) for t in code_tables.tables(p.data()) for r in t):
        return Found("met", p.name)
    from workrunner_adapters import result_format

    pages = rendered(p.data())
    if pages is None:
        raise Fault("not_rendered")
    lost = result_format.lost_rows(p.data(), pages)
    if lost is None:
        why = "The words on its pages are not those of the file, so its tables could not be compared."
        return Found("not_verified", p.name, CANNOT_SETTLE, p.name, why=why)
    if not lost:
        return Found("met", p.name)
    first = lost[0].table
    count = "; ".join(f"table {t}: {sum(r.table == t for r in lost)}" for t in sorted({r.table for r in lost}))
    why = f"Rows that are in the file and on no page it prints to: {count}."
    return Found("broken", p.name, file=p.name, place=f"table {first}", why=why)


def table_rows(ctx: Ctx, row: Property) -> list[Found]:
    return [_rows_lost(p) for p in code.drafted(ctx)] or [Found("met")]


# -- an exhibit's cover ----------------------------------------------------------------------------------------

#: How far apart, in points, two things may lie and still be in the same place; and two sizes be the same.
PLACE, SIZE = 9.0, 0.6


@dataclass(frozen=True)
class _Line:
    text: str
    middle: tuple[float, float]
    size: float
    font: str


@dataclass(frozen=True)
class _Cover:
    page: tuple[float, float]
    lines: list[_Line]
    drawn: bool  # a rule, a border or a picture


def _cover(path: Path, n: int = 1) -> _Cover | None:
    """One page of a PDF; None when the file does not open or has no such page."""
    import pymupdf  # pyright: ignore[reportMissingImports] - the workspace's venv has it; without it the row faults

    try:
        doc = pymupdf.open(str(path))
    except (RuntimeError, ValueError, OSError):  # what MuPDF raises for a file it does not open
        return None
    with doc:
        if not 1 <= n <= len(doc):
            return None
        page = doc[n - 1]
        lines = []
        read: Any = page.get_text("dict")
        for block in read["blocks"]:
            for line in block.get("lines") or []:
                spans = [s for s in line["spans"] if s["text"].strip()]
                if spans:
                    x0, y0, x1, y1 = line["bbox"]
                    big = max(spans, key=lambda s: s["size"])
                    text = " ".join("".join(s["text"] for s in line["spans"]).split())
                    lines.append(_Line(text, ((x0 + x1) / 2, (y0 + y1) / 2), big["size"], big["font"]))
        drawn = bool(page.get_drawings() or page.get_images())
        return _Cover((page.rect.width, page.rect.height), lines, drawn)


def _marked(cover: _Cover, mark: str) -> tuple[_Line, str] | None:
    """The line that bears the mark, and its words with the mark taken out."""
    find = re.compile(rf"(?<!\w){re.escape(mark)}(?!\w)")
    line = max((x for x in cover.lines if mark and find.search(x.text)), key=lambda x: x.size, default=None)
    return (line, code.flat(find.sub(" ", line.text))) if line else None


def _as_seen(cover: _Cover) -> str:
    said = "; ".join(f'"{x.text[:60]}" in {x.font} {x.size:g} pt' for x in cover.lines[:TOLD])
    return f"{cover.page[0]:g} by {cover.page[1]:g} pt: {said or 'no words'}"


def _differs(mine: _Cover, mark: str, firm: _Cover, firm_mark: str) -> list[str]:
    shown, wanted = _marked(mine, mark), _marked(firm, firm_mark)
    if wanted is None:
        raise Fault("cover_without_its_mark")
    if shown is None:
        return [f"its first page is no cover with the mark {mark or '(none recorded)'}: {_as_seen(mine)}"]
    (a, words), (b, theirs) = shown, wanted
    out = []
    if any(abs(x - y) > PLACE for x, y in zip(mine.page, firm.page, strict=True)):
        out.append(
            f"the page is {mine.page[0]:g} by {mine.page[1]:g} pt, the firm's {firm.page[0]:g} by {firm.page[1]:g}"
        )
    if words != theirs:
        out.append(f'it says "{a.text}" where the firm\'s says "{b.text}"')
    if a.font != b.font or abs(a.size - b.size) > SIZE:
        out.append(f"the mark is in {a.font} {a.size:g} pt, the firm's in {b.font} {b.size:g} pt")
    if any(abs(x - y) > PLACE for x, y in zip(a.middle, b.middle, strict=True)):
        out.append("the mark is not where the firm's cover has it")
    if bool(mine.lines[1:]) != bool(firm.lines[1:]):
        out.append(f"beside the mark's line it has {len(mine.lines) - 1} lines, the firm's {len(firm.lines) - 1}")
    if mine.drawn != firm.drawn:
        out.append("one has a rule, border or picture and the other has none")
    return out


def _firms(ctx: Ctx) -> tuple[_Cover, str] | None:
    """The firm's own cover, from this request's library; None when the shelf holds none."""
    said = code.record(ctx).get("cover")
    if not said:
        return None
    if not isinstance(said, dict) or not str(said.get("mark") or ""):
        raise Fault("cover_not_in_form")
    path = code.under(ctx.row_home, said.get("path"))
    if not path.is_relative_to((ctx.row_home / "library").resolve()):
        raise Fault("cover_not_from_library")
    got = _cover(path, int(said.get("page") or 1))
    if got is None:
        raise Fault("cover_unreadable")
    return got, str(said["mark"])


def _exhibits(ctx: Ctx) -> tuple[list[code.Piece], list[Found]]:
    """The exhibits, and each file that may be one put together by hand, which the build record does not know."""
    known, exhibits, unknown = code.built(ctx), [], []
    for p in code.pieces(ctx):
        said = known.get(p.name)
        if p.paper.exhibit:
            exhibits.append(p)
        elif (said is None and not p.paper.paras) or (said or {}).get("exhibit") is True:
            why = "The build record does not have this file as it is. Build the exhibit again, with its cover."
            unknown.append(Found("broken", p.name, file=p.name, why=why))
    return exhibits, unknown


def exhibit_covers(ctx: Ctx, row: Property) -> list[Found]:
    """The first page of every exhibit against the firm's own cover, its mark aside."""
    if not ctx.files:
        return [Found("met")]
    exhibits, out = _exhibits(ctx)
    firm = _firms(ctx) if exhibits else None
    for p in exhibits:
        mine = _cover(p.filed.path)
        if mine is None:
            out.append(Found("broken", p.name, file=p.name, place="page 1", why="The exhibit does not open."))
        elif firm is None:
            why = (
                f"The library has no exhibit cover of the firm's to compare with. This one opens with {_as_seen(mine)}."
            )
            out.append(Found("not_verified", p.name, EMPTY_SHELF, p.name, "page 1", why=why))
        elif wrong := _differs(mine, p.paper.mark, *firm):
            why = f"Not the firm's cover: {'; '.join(wrong)}."
            out.append(Found("broken", p.name, file=p.name, place="page 1", why=why))
    return code.all_of(out)


__all__ = ["exhibit_covers", "layout", "rendered", "table_rows"]
