"""A filed Word file's format and its pages, for result_check.py: which finished example it is compared with, what
differs from it by name, and whether every row of its tables is on the rendered pages.

WHY (2026-12-16, 1 rehearsed demand measured). The check passed a letter that differed from its attorney's own
signed demand in 12 ways and had lost all but one row of a table when rendered. The examples of a kind held in more
than one library slot (a demand's) lie in a folder each, and the check read only the folder above them; the kind
came only from a document class, which a row handed over by its lane has none of; the finding said no more than
"format"; and nothing read the pages. So: the examples are the slots' own folders, no example compared is said
in a note, each finding names what differs (packs/law_ca/documents/format_named.py), and the pages are read: the
tables' rows, and, for a document with a caption, where its caption and its body text fall on page 1
(format_page_one.py). What of that could not be measured in the two files is one note.

What is off is the lead's to fix or explain: result_check refuses it once and passes it the second time, missing
table rows included. Nothing here refuses a document for good, and an error is a note. No word of either document
is said.

    PYTHONPATH=.:runners/jobs python -m workrunner_adapters.result_format <draft.docx> <example.docx>

prints what the lead would be told of two files, page 1 rendered, one line each.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

from packs.law_ca.discovery import companion
from packs.law_ca.documents import (
    format_caption, format_check, format_measure, format_page_one, format_strict, format_tie, reference,
)  # fmt: skip
from packs.law_ca.documents.chosen import CHOICE
from packs.law_ca.documents.format_named import compared, told
from packs.law_ca.documents.revise import formatting
from workrunner_adapters import exhibit_check

FORMAT_DIFFERS = "format_differs"
NO_EXAMPLE, RENDER_UNCHECKED = "no_example_compared", "render_unchecked"
#: The slots the lead's last ``row_tools library`` laid out, as [[kind, folder]...].
ASKED = "asked.json"
NO_EXAMPLE_SAY = (
    "Its format was compared with no finished example: none of this kind was laid out, or none could be read. Run "
    "row_tools library "
    "with the kind's name, or compare it yourself with the closest document the business has."
)
UNMEASURED = "format_not_measured"
PAGE_ONE = "where the caption ends and the body text starts on page 1"
NO_LAYOUT = "the caption, whose layout code did not find in the example"
DIFFERS_SAY = (
    "Fix each of these, or say why it stands. They are measured against one finished example of the kind this job "
    "makes: a file that is not that kind of document (notes, an index, a list) is left as it is, and you say so."
)
ROWS_SAY = (
    "Look at the page for the missing rows. Rows set not to break across pages, held to a fixed height, or merged "
    "downward are the usual reason: take that setting off and render again."
)
UNCHECKED_SAY = "Its pages could not be rendered here, so nobody has seen whether every table row is on them."
#: The share of a row that must be missing from the pages for the row to be (``_gone``).
MISSING = 0.8
_W = format_check.W
Finding = dict[str, Any]
#: A Word file's bytes -> its rendered pages as text, None when they were not read.
Render = Callable[[bytes], list[str] | None]


class Near(NamedTuple):
    """The example a document was compared with, by its slot's folder and name; what differs from it; and what of its
    page could not be measured."""

    name: str
    lines: list[str]
    unmeasured: list[str]


# -- the examples -----------------------------------------------------------------------------------------------


def _docx(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".docx") if folder.is_dir() else []


def record_asked(home: Path, slots: list[tuple[str, str]]) -> None:
    (home / "library").mkdir(parents=True, exist_ok=True)
    (home / "library" / ASKED).write_text(json.dumps(slots), encoding="utf-8")


def _asked(home: Path) -> list[tuple[str, str]]:
    try:
        got = json.loads((home / "library" / ASKED).read_text(encoding="utf-8"))
        return [(str(kind), str(sub)) for kind, sub in got]
    except (OSError, ValueError, TypeError):
        return []


def examples_dirs(home: Path, row: dict[str, Any]) -> list[Path]:
    """The folders of the firm's examples the format check reads, one for each library slot that holds a Word
    example: those the lead last asked for among the row's own slots (any, for a row that names none), else every one
    it pulled of the row's, else, for a slot ``library`` was never asked for, the ones laid out with the row, which
    hold every attorney's. Never ``others/`` (library_lead.py)."""
    from workrunner_adapters.handover_job import library_slots

    slots, asked = library_slots(row), _asked(home)
    for wanted in ([s for s in asked if not slots or s in slots], slots):
        pulled = [home / "library" / (sub or kind) / "examples" for kind, sub in wanted]
        if held := [p for p in pulled if _docx(p)]:
            return held
    laid = home / "inputs" / "examples"
    # Once ``library`` has answered for a slot, what it gave is the answer, nothing included.
    given = {sub for kind, sub in [*slots, *([] if slots else asked)]
             if (home / "library" / (sub or kind) / "examples" / CHOICE).is_file()}  # fmt: skip
    return [
        laid / sub for sub in dict.fromkeys(["", *(s for _kind, s in slots)]) if sub not in given and _docx(laid / sub)
    ]


def examples(home: Path, row: dict[str, Any]) -> list[Path]:
    return [p for folder in examples_dirs(home, row) for p in _docx(folder)]


def one_of(examples: list[bytes], data: bytes) -> bytes | None:
    """The ONE example ``data`` is compared with, of one slot's: the signer's own where it holds one, else the
    newest, among those of its own kind of set (reference.py's falling order)."""
    pool = [e for e in reference.References(examples, held=False).of(data).examples if format_strict.read(e)]
    pool = [e for e in pool if getattr(e, "own", False)] or pool
    return max(enumerate(pool), key=lambda x: (format_tie.dated(x[1]), x[0]))[1] if pool else None


def nearest(folders: list[Path], data: bytes, base: bytes | None) -> Near | None:
    """The one example compared, and what differs from it, for the slot whose example the document is nearest to,
    since which variant of a kind a letter is is the lead's. A new version of a live file answers only for what its
    base did not already differ in. None: no example code can read."""
    made = format_measure.measure(data)
    before = format_measure.measure(base) if base is not None else None
    found: list[tuple[str, list[str], format_measure.Measure, bytes]] = []
    for folder in folders if made is not None else []:
        example = one_of(format_check.references(folder), data)
        theirs = format_measure.measure(example) if example is not None else None
        if made is None or theirs is None or example is None:
            continue
        was = set(compared(before, theirs)) if before is not None else set()
        name = next((p.name for p in _docx(folder) if _sha(p.read_bytes()) == _sha(example)), "")
        slot = folder.parent.name if folder.name == "examples" else folder.name
        found.append((f"{slot}/{name}", [d for d in compared(made, theirs) if d not in was], theirs, example))
    if made is None or not found:
        return None
    name, lines, theirs, example = min(found, key=lambda x: len(x[1]))
    page_one, unread = _page_one(made, theirs, data, example, lines)
    if page_one and before is not None and base is not None:
        own = {d.partition(":")[0] for d in _page_one(before, theirs, base, example, [])[0]}
        page_one = [d for d in page_one if d.partition(":")[0] not in own]
    if page_one:
        kept = {*lines, *page_one}
        lines = [d for d in compared(made, theirs, page_one) if d in kept]
    return Near(name, lines, [*told(made, theirs)[1], *unread])


#: How a difference begins that is itself why a caption ends somewhere else on page 1.
MOVES = ("top margin", "opening block", "caption", "space between the caption")


def _page_one(made: format_measure.Measure, theirs: format_measure.Measure, data: bytes, example: bytes,
              lines: list[str]) -> tuple[list[str], list[str]]:  # fmt: skip
    """What differs on page 1 as rendered, for two documents with a caption: (the differences, what was not read)."""
    if format_caption.caption(theirs) is None:
        return [], [NO_LAYOUT] if _has_caption(data) or _has_caption(example) else []
    if format_caption.caption(made) is None:
        return [], []  # named as a difference
    pages = []
    for m, whole in ((made, data), (theirs, example)):
        pdf = _tried(lambda w=whole: pdf_of(w))
        pages.append(
            _tried(lambda p=pdf, of=m: format_page_one.read(exhibit_check.page_one_words(p), of)) if pdf else None
        )
    if None in pages:
        return [], [PAGE_ONE]
    return format_page_one.differences(*pages, named=any(d.startswith(MOVES) for d in lines)), []


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def named(home: Path, row: dict[str, Any], made: list[tuple[str, bytes, bytes | None]], found: list[Finding],
          pages_of: Render | None = None) -> tuple[list[Finding], list[Finding]]:  # fmt: skip
    """The shared check's findings with each file's ``format_differs`` made one that names what is off: what differs
    from its example, and the table rows on none of its rendered pages. Added for a file only these find off. And a
    note for each file nothing was compared with or whose pages were not read, an error in either included: nothing
    here refuses a document for good. ``made``: each Word file's (name, bytes, the live version's bytes a new version
    is built on)."""
    off = {str(f.get("file")): f for f in found if f["code"] == FORMAT_DIFFERS}
    out, notes = [f for f in found if f["code"] != FORMAT_DIFFERS], []
    for name, data, base in made:
        lines: list[str] = []
        says: list[str] = []
        finding: Finding = {"code": FORMAT_DIFFERS, "file": name, "part": "format"}
        if not companion.is_note(name):  # our own note beside the document: the firm has no example of one
            got = _tried(lambda d=data, b=base, n=name: _compared(examples_dirs(home, row), d, b, n in off))
            if got is None:
                notes += [{"code": NO_EXAMPLE, "file": name, "say": NO_EXAMPLE_SAY}] if _is_word(data) else []
            elif got[1]:
                finding["reference"], lines, says = got[0], got[1], [DIFFERS_SAY]
            if got is not None and got[2]:
                say = f"not measured: {'; '.join(got[2])}. Look at it yourself beside the example."
                notes.append({"code": UNMEASURED, "file": name, "say": say})
        lost = _tried(lambda d=data, b=base: off_the_pages(d, b, pages_of or render))
        if lost is None:
            notes.append({"code": RENDER_UNCHECKED, "file": name, "say": UNCHECKED_SAY})
        elif lost:
            lines, says = lines + lost, [*says, ROWS_SAY]
        if lines:
            off[name] = {**finding, "differences": lines, "say": " ".join(says)}
    return out + list(off.values()), notes


def _tried(work: Callable[[], Any]) -> Any:
    """What ``work`` gives, or None when it broke: the caller's note, never a crash the lead cannot fix."""
    try:
        return work()
    except Exception as exc:  # noqa: BLE001 - its kind only is said: its words may be a client's
        print(f"result_format: {type(exc).__name__}", file=sys.stderr)
        return None


def _has_caption(data: bytes) -> bool:
    """Whether a Word file has a court's caption (a court's line or a case number, revise/formatting.py)."""
    return bool((_tried(lambda: formatting.caption_evidence(data)) or (False,))[0])


def _is_word(data: bytes) -> bool:
    return bool(_tried(lambda: format_measure.opened(data) is not None))


def _compared(folders: list[Path], data: bytes, base: bytes | None, off: bool) -> Near | None:
    """``nearest``, and for a file the pack's own rules find ``off`` in nothing named, the places they do."""
    got = nearest(folders, data, base)
    return got._replace(lines=_places(folders, data)) if got is not None and off and not got.lines else got


def _places(folders: list[Path], data: bytes) -> list[str]:
    """Where the pack's own rules find a document off that differs from its example in nothing named: the
    paragraphs, by number, whose formatting no example has."""
    seen = format_strict.reference(e for folder in folders for e in format_check.references(folder))
    _bad, at = format_strict.offenders(data, seen)
    return [f"paragraphs {', '.join(str(i + 1) for i in where[:10])}{' and more' if len(where) > 10 else ''} ({role}): "
            "formatted as no paragraph of the examples is" for role, where in sorted(at.items())]  # fmt: skip


# -- the rendered pages -----------------------------------------------------------------------------------------


class Row(NamedTuple):
    """A table row that is not on the pages: its table's number in the document, from 1, and its words run together."""

    table: int
    key: str


def _words(text: str) -> list[str]:
    """The words in Latin letters and figures only: a machine with no font for another script draws none of it."""
    return re.findall(r"[0-9a-z\u00df-\u024f\u1e00-\u1eff]+", unicodedata.normalize("NFKC", text).casefold())


def lost_rows(data: bytes, pages: list[str]) -> list[Row] | None:
    """The document's table rows that are not on its pages. Counted, not searched: words said
    elsewhere in the document stand on the pages once for each time it says them. What a page need not show as it is
    typed is left out (format_measure ``unsure``). None when the pages' text is not the document's outside its tables
    either: nothing can be read from it."""
    read = format_measure.opened(data)
    body = read[1].find(f"{_W}body") if read is not None else None
    if body is None:
        return []
    skip = format_measure.unsure(body)
    tables = [el for el in format_measure.blocks(body) if el.tag == f"{_W}tbl"]
    rows = [(n + 1, _words(format_measure.shown(r, skip))) for n, t in enumerate(tables)
            for r in format_measure.table_rows(t)]  # fmt: skip
    said, there = _words(format_measure.shown(body, skip)), _words("\n".join(pages))
    short = _short(said, there)
    around = Counter(said) - sum((Counter(words) for _n, words in rows), Counter())
    if around and _gone(around, short) > 0.5:
        return None
    typed, drawn = "".join(said), "".join(there)
    out: list[Row] = []
    left = [(n, "".join(words), Counter(words)) for n, words in rows if words]
    # A row whose words stand on the pages side by side as often as the document says them is there.
    left = [x for x in left if drawn.count(x[1]) < typed.count(x[1])]
    while left:
        at, (n, key, words) = max(enumerate(left), key=lambda x: _gone(x[1][2], short))
        if _gone(words, short) < MISSING:
            break
        out.append(Row(n, key))
        short -= words  # those words are this row's: another row is missing only for what is still short
        left.pop(at)
    return out


def _short(said: list[str], there: list[str]) -> Counter[str]:
    """How many times fewer the pages say each word: as a word, and as its letters wherever they stand together,
    whichever is less. Letters set apart on the page, or a word the PDF's text splits, are still there."""
    typed, drawn, on_page = "".join(said), "".join(there), Counter(there)
    return Counter({w: min(n - on_page[w], typed.count(w) - drawn.count(w)) for w, n in Counter(said).items()})


def _gone(row: Counter[str], short: Counter[str]) -> float:
    """The share of a row's letters in words the pages are short of: a page or list number on the pages may stand
    for a figure of a lost row, so a word counts by its length."""
    return sum(len(w) * min(n, max(short[w], 0)) for w, n in row.items()) / sum(len(w) * n for w, n in row.items())


def render(data: bytes) -> list[str] | None:
    """The document's pages as text; None when this machine cannot render them or it failed."""
    pdf = pdf_of(data)
    return exhibit_check.page_texts(pdf) if pdf is not None else None


@lru_cache(maxsize=4)  # the same file is asked for its tables and for page 1
def pdf_of(data: bytes) -> bytes | None:
    """The document's pages, by the drafting lane's own converter (jobs/drafting/page_limits.py ``convert``); None
    when this machine has none or it failed."""
    from jobs.drafting import page_limits as limits  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "document.docx"
        path.write_bytes(data)
        try:
            return limits.convert(path, Path(tmp)).read_bytes()
        except (limits.Unmeasured, OSError):
            return None


def off_the_pages(data: bytes, base: bytes | None, pages_of: Render) -> list[str] | None:
    """A line for each table of a Word file with rows on none of its rendered pages; None when that was not read."""
    lost = _lost(data, base, pages_of)
    if lost is None:
        return None
    return [f"{n} row{'' if n == 1 else 's'} of table {table}: in the Word file and on no rendered page"
            for table, n in sorted(Counter(r.table for r in lost).items())]  # fmt: skip


def _lost(data: bytes, base: bytes | None, pages_of: Render) -> list[Row] | None:
    """The rows missing from a file's pages, but for those its live version already loses; None when not read. The
    live version is rendered only when the new one has lost some."""
    read = format_measure.opened(data)
    if read is None or not any(True for _t in read[1].iter(f"{_W}tbl")):
        return []
    pages = pages_of(data)
    lost = lost_rows(data, pages) if pages else None
    if not lost or base is None:
        return lost
    pages = pages_of(base)
    before = lost_rows(base, pages) if pages else None
    if before is None:
        return None
    theirs = Counter(r.key for r in before)
    left = []
    for row in lost:
        if theirs[row.key]:
            theirs[row.key] -= 1
        else:
            left.append(row)
    return left[sum(theirs.values()) :]  # it lost these too, reworded since


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print("usage: python -m workrunner_adapters.result_format <draft.docx> <example.docx>")
        return 2
    data, example = (Path(a).read_bytes() for a in args)
    made, theirs = format_measure.measure(data), format_measure.measure(example)
    if made is None or theirs is None:
        print("one of the two is no Word file code can read")
        return 2
    page_one, unread = _page_one(made, theirs, data, example, compared(made, theirs))
    lines, unmeasured = told(made, theirs, page_one)
    print("\n".join([*lines, *(f"not measured: {x}" for x in [*unmeasured, *unread]), f"DIFFERENCES {len(lines)}"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["examples", "examples_dirs", "lost_rows", "named", "nearest", "record_asked", "off_the_pages", "render"]
