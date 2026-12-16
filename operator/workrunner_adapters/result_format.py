"""A filed Word file's format and its pages, for result_check.py: which finished example it is compared with, what
differs from it by name, and whether every row of its tables is on the rendered pages.

WHY (2026-12-16, 1 rehearsed demand measured). The check passed a letter that differed from its attorney's own
signed demand in 12 ways and had lost all but one row of a table when rendered. The examples of a kind held in more
than one library slot (a demand's) lie in a folder each, and the check read only the folder above them; the kind
came only from a document class, which a row handed over by its lane has none of; the finding said no more than
"format"; and nothing read the pages. So: the examples are the slots' own folders, no example compared is said
in a note, each finding names what differs (packs/law_ca/documents/format_named.py), and the pages are read.

A named difference is the lead's to fix or explain: result_check refuses it once and passes it the second time.
A table row missing from the pages always refuses. Nothing here holds a word of either document.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import unicodedata
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packs.law_ca.discovery import companion
from packs.law_ca.documents import format_check, format_measure, format_strict, format_tie, reference
from packs.law_ca.documents.format_named import compared
from workrunner_adapters import exhibit_check

FORMAT_DIFFERS = "format_differs"
NO_EXAMPLE, ROWS_LOST, RENDER_UNCHECKED = "no_example_compared", "table_rows_not_on_the_page", "render_unchecked"
#: The slots the lead's last ``row_tools library`` laid out, as [[kind, folder]...].
ASKED = "asked.json"
NO_EXAMPLE_SAY = (
    "No finished example of this kind was laid out, so its format was compared with nothing. Run row_tools library "
    "with the kind's name, or compare it yourself with the closest document the business has."
)
DIFFERS_SAY = (
    "Fix each of these, or say why it stands. They are measured against one finished example of the kind this job "
    "makes: a file that is not that kind of document (notes, an index, a list) is left as it is, and you say so."
)
ROWS_SAY = (
    "Words of these rows are in the Word file and on none of its rendered pages. Look at the page. Rows set not to "
    "break across pages, held to a fixed height, or merged downward are the usual reason: take that setting off and "
    "render again."
)
UNCHECKED_SAY = "Its pages could not be rendered here, so nobody has seen whether every table row is on them."
#: A word this long is counted wherever its letters stand together: a PDF's text layer may split one with a space.
LONG = 6
#: The share of a row that must be missing from the pages for the row to be (``_gone``).
MISSING = 0.8
_W = format_check.W
Finding = dict[str, Any]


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
    it pulled of the row's, else the ones laid out with the row."""
    from workrunner_adapters.handover_job import library_slots

    slots, asked = library_slots(row), _asked(home)
    for wanted in ([s for s in asked if not slots or s in slots], slots):
        pulled = [home / "library" / (sub or kind) / "examples" for kind, sub in wanted]
        if held := [p for p in pulled if _docx(p)]:
            return held
    laid = home / "inputs" / "examples"
    return [p for p in dict.fromkeys([laid, *(laid / sub for _kind, sub in slots if sub)]) if _docx(p)]


def examples(home: Path, row: dict[str, Any]) -> list[Path]:
    return [p for folder in examples_dirs(home, row) for p in _docx(folder)]


def one_of(examples: list[bytes], data: bytes) -> bytes | None:
    """The ONE example ``data`` is compared with, of one slot's: the signer's own where it holds one, else the
    newest, among those of its own kind of set (reference.py's falling order)."""
    pool = [e for e in reference.References(examples, held=False).of(data).examples if format_strict.read(e)]
    pool = [e for e in pool if getattr(e, "own", False)] or pool
    return max(enumerate(pool), key=lambda x: (format_tie.dated(x[1]), x[0]))[1] if pool else None


def nearest(folders: list[Path], data: bytes, base: bytes | None) -> tuple[str, list[str]] | None:
    """(the example compared, by its slot's folder and name; what differs from it), for the slot whose example the
    document is nearest to, since which variant of a kind a letter is is the lead's. A new version of a live file
    answers only for what its base did not already differ in. None: no example code can read."""
    made, before = format_measure.measure(data), format_measure.measure(base) if base is not None else None
    found: list[tuple[str, list[str]]] = []
    for folder in folders if made is not None else []:
        example = one_of(format_check.references(folder), data)
        theirs = format_measure.measure(example) if example is not None else None
        if made is None or theirs is None or example is None:
            continue
        was = set(compared(before, theirs)) if before is not None else set()
        name = next((p.name for p in _docx(folder) if _sha(p.read_bytes()) == _sha(example)), "")
        found.append(
            (
                f"{folder.parent.name if folder.name == 'examples' else folder.name}/{name}",
                [d for d in compared(made, theirs) if d not in was],
            )
        )
    return min(found, key=lambda x: len(x[1])) if found else None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def named(home: Path, row: dict[str, Any], made: list[tuple[str, bytes, bytes | None]], found: list[Finding]
          ) -> tuple[list[Finding], list[Finding]]:  # fmt: skip
    """The shared check's findings with each file's ``format_differs`` made one that names what differs, and one
    added for a file only the named comparison finds off; a note for each file nothing was compared with. ``made``:
    each Word file's (name, bytes, the live version's bytes a new version is built on)."""
    folders = examples_dirs(home, row)
    off = {str(f.get("file")) for f in found if f["code"] == FORMAT_DIFFERS}
    out, notes = [f for f in found if f["code"] != FORMAT_DIFFERS], []
    for name, data, base in made:
        if companion.is_note(name):  # our own note beside the document: the firm has no example of one
            continue
        got = nearest(folders, data, base)
        if got is None:
            if format_measure.measure(data) is not None:
                notes.append({"code": NO_EXAMPLE, "file": name, "say": NO_EXAMPLE_SAY})
            if name in off:
                out.append({"code": FORMAT_DIFFERS, "file": name, "part": "format"})
            off.discard(name)
            continue
        example, differs = got
        if differs or name in off:
            differs = differs or _places(folders, data)
            out.append({"code": FORMAT_DIFFERS, "file": name, "part": "format", "reference": example,
                        "differences": differs, "say": DIFFERS_SAY})  # fmt: skip
        off.discard(name)
    return out + [f for f in found if f["code"] == FORMAT_DIFFERS and f.get("file") in off], notes


def _places(folders: list[Path], data: bytes) -> list[str]:
    """Where the pack's own rules find a document off that differs from its example in nothing named: the
    paragraphs, by number, whose formatting no example has."""
    seen = format_strict.reference(e for folder in folders for e in format_check.references(folder))
    _bad, at = format_strict.offenders(data, seen)
    return [f"paragraphs {', '.join(str(i + 1) for i in where[:10])}{' and more' if len(where) > 10 else ''} ({role}): "
            "formatted as no paragraph of the examples is" for role, where in sorted(at.items())]  # fmt: skip


# -- the rendered pages -----------------------------------------------------------------------------------------


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())


def lost_rows(data: bytes, pages: list[str]) -> dict[int, int] | None:
    """{a table's number in the document, from 1: how many of its rows are not on the pages}. Counted, not
    searched: words said elsewhere in the document stand on the pages once for each time it says them. None when
    the pages' text is not the document's outside its tables either: nothing can be read from it."""
    read = format_measure.opened(data)
    body = read[1].find(f"{_W}body") if read is not None else None
    if body is None:
        return {}
    tables = [el for el in format_measure.blocks(body) if el.tag == f"{_W}tbl"]
    rows = [(n + 1, Counter(_words(format_measure.shown(r)))) for n, t in enumerate(tables)
            for r in format_measure.table_rows(t)]  # fmt: skip
    said, there = Counter(_words(format_measure.shown(body))), Counter(_words("\n".join(pages)))
    squashed = "".join(_words("\n".join(pages)))
    short = Counter({w: n - _there(w, there, squashed) for w, n in said.items()})
    around = said - sum((words for _n, words in rows), Counter())
    if around and _gone(around, short) > 0.5:
        return None
    out: Counter[int] = Counter()
    left = [(n, words) for n, words in rows if words]
    while left:
        at, (n, words) = max(enumerate(left), key=lambda x: _gone(x[1][1], short))
        if _gone(words, short) < MISSING:
            break
        out[n] += 1
        short -= words  # those words are this row's: another row is missing only for what is still short
        left.pop(at)
    return dict(sorted(out.items()))


def _there(word: str, words: Counter[str], squashed: str) -> int:
    return max(words[word], squashed.count(word)) if len(word) >= LONG else words[word]


def _gone(row: Counter[str], short: Counter[str]) -> float:
    """The share of a row's letters in words the pages are short of: a page or list number on the pages may stand
    for a figure of a lost row, so a word counts by its length."""
    return sum(len(w) * min(n, max(short[w], 0)) for w, n in row.items()) / sum(len(w) * n for w, n in row.items())


def render(data: bytes) -> list[str] | None:
    """The document's pages as text, by the drafting lane's own converter (jobs/drafting/page_limits.py
    ``convert``); None when this machine has none or it failed."""
    from jobs.drafting import page_limits as limits  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "document.docx"
        path.write_bytes(data)
        try:
            return exhibit_check.page_texts(limits.convert(path, Path(tmp)).read_bytes())
        except (limits.Unmeasured, OSError):
            return None


def render_findings(
    made: list[tuple[str, bytes]], pages_of: Callable[[bytes], list[str] | None] | None = None
) -> tuple[list[Finding], list[Finding]]:
    """Each Word file that holds a table, rendered: a finding for each table with rows missing from the pages; a note
    when it could not be rendered or its pages gave no text."""
    found, notes = [], []
    for name, data in made:
        read = format_measure.opened(data)
        if read is None or not any(True for _t in read[1].iter(f"{_W}tbl")):
            continue
        pages = (pages_of or render)(data)
        lost = lost_rows(data, pages) if pages else None
        if lost is None:
            notes.append({"code": RENDER_UNCHECKED, "file": name, "say": UNCHECKED_SAY})
            continue
        found += [{"code": ROWS_LOST, "file": name, "table": table, "rows": n, "say": ROWS_SAY}
                  for table, n in lost.items()]  # fmt: skip
    return found, notes


__all__ = ["examples", "examples_dirs", "lost_rows", "named", "nearest", "record_asked", "render", "render_findings"]
