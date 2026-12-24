"""A filed Word file's format and its pages, for result_check.py: which finished example it is compared with, what
differs from it by name, and whether every row of its tables is on the rendered pages.

WHY (2026-12-16, 1 rehearsed demand measured). The check passed a letter that differed from its attorney's own
signed demand in 12 ways and had lost all but one row of a table when rendered. The examples of a kind held in more
than one library slot (a demand's) lie in a folder each, and the check read only the folder above them; the kind
came only from a document class, which a row handed over by its lane has none of; the finding said no more than
"format"; and nothing read the pages. So: the examples are the slots' own folders, no example compared is said
in a note, each finding names what differs (packs/law_ca/documents/format_named.py), and the pages are read.

A paper is compared with its own slot's examples only (paper_slot.py ``pair``, 2026-12-22): a paper whose slot holds
nothing, or whose slot cannot be told, is one note and nothing else, never a comparison with another kind's papers.

What is off is the lead's to fix or explain: result_check refuses it once and passes it the second time, missing
table rows included. Nothing here refuses a document for good, and an error is a note. No word of either document
is said.

THE VOICE (2026-12-21). A new document of a drafting kind drafted without the lead's own ``library`` call laying out
its signer's voice first (handed.py) is refused on every run, ``voice_not_held``, never passed the second time: its
way out is that call and a redraft.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
import unicodedata
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from packs.law_ca.discovery import companion
from packs.law_ca.documents import format_check, format_measure, format_strict, format_tie, reference
from packs.law_ca.documents.chosen import CHOICE
from packs.law_ca.documents.format_named import compared
from packs.law_ca.documents.revise import formatting
from workrunner_adapters import exhibit_check
from workrunner_adapters.voice_inputs import RECORD

FORMAT_DIFFERS = "format_differs"
NO_EXAMPLE, RENDER_UNCHECKED = "no_example_compared", "render_unchecked"
#: The slots of the lead's last ``row_tools library`` that laid out an example, as [[kind, folder]...].
ASKED = "asked.json"
NO_EXAMPLE_SAY = (
    "Its format was compared with no finished example: none of this kind was laid out, or none could be read. Run "
    "row_tools library "
    "with the kind's name, or compare it yourself with the closest document the business has."
)
CAPTION_UNCHECKED = "caption_not_checked"
CAPTION_SAY = (
    "Caption not checked: compare it yourself with the signer's filed example. The space around the court's name and "
    "where the caption's lines end are not measured."
)
DIFFERS_SAY = (
    "Fix each of these, or say why it stands. They are measured against one finished example of the kind this job "
    "makes: a file that is not that kind of document (notes, an index, a list) is left as it is, and you say so. "
    "Where the example is not consistent with itself (one paragraph set unlike the rest), follow what it does most "
    "of the time. A difference refuses once: found again unchanged, it passes to you as a note."
)
ROWS_SAY = (
    "Look at the page for the missing rows. Rows set not to break across pages, held to a fixed height, or merged "
    "downward are the usual reason: take that setting off and render again."
)
UNCHECKED_SAY = "Its pages could not be rendered here, so nobody has seen whether every table row is on them."


class Near(NamedTuple):
    """The example a document was compared with, by its slot's folder and name, what differs from it, and its bytes."""

    name: str
    lines: list[str]
    example: bytes


#: The share of a row that must be missing from the pages for the row to be (``_gone``).
MISSING = 0.8
_W = format_check.W
Finding = dict[str, Any]
#: A Word file's bytes -> its rendered pages as text, None when they were not read.
Render = Callable[[bytes], list[str] | None]


# -- the examples -----------------------------------------------------------------------------------------------


def _docx(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".docx") if folder.is_dir() else []


def record_asked(home: Path, slots: list[tuple[str, str]]) -> None:
    """What the lead was just given, unless it holds no example: that never replaces the last answer that did."""
    if not any(_docx(home / "library" / (sub or kind) / "examples") for kind, sub in slots):
        return
    (home / "library" / ASKED).write_text(json.dumps(slots), encoding="utf-8")


def _asked(home: Path) -> list[tuple[str, str]]:
    try:
        got = json.loads((home / "library" / ASKED).read_text(encoding="utf-8"))
        return [(str(kind), str(sub)) for kind, sub in got]
    except (OSError, ValueError, TypeError):
        return []


def examples_dirs(home: Path, row: dict[str, Any]) -> list[Path]:
    """The folders of the firm's examples a paper's format is compared with: its own slot's only (paper_slot.py; none
    when that slot holds none or is not known). Before 2026-12-22 it was :func:`laid_dirs`, which falls back to
    another kind's slot."""
    from workrunner_adapters import paper_slot

    return paper_slot.own(home, row).examples


def filing_checks(home: Path, row: dict[str, Any], checks: Any) -> Any:
    """The shared check's parts with what the row knows of a paper's source: the firm's accepted library bases of
    its own slot (paper_slot.py ``bases``: library_lead.lay_out writes there only the ledger's entries accepted as
    bases, seat_scripts.py, never a kept example; what their fields show is the firm's, records_contract/borrowed.py)
    and when the row started (a tracked change or comment dated at or after it is the lead's own)."""
    from dataclasses import replace

    from workrunner_adapters import paper_slot

    bases = []
    for folder in paper_slot.own(home, row).bases:
        try:
            bases += [p.read_bytes() for p in sorted(folder.iterdir()) if p.suffix.lower() == ".docx"]
        except OSError:
            continue
    return replace(checks, bases=tuple(bases), since=str(row.get("claimed_at") or ""))


def laid_dirs(home: Path, row: dict[str, Any]) -> list[Path]:
    """The folders of the firm's examples laid out for the row, as firm text the matter checks read (:func:`examples`),
    one for each library slot that holds a Word example: those of the lead's last pull that held any, whatever name it asked by and whatever the row calls its
    kind (2026-12-16: a row's ``discovery_responses`` and the lead's ``discovery_response`` were one kind, and four
    finished papers were thrown away for the name); else every one it pulled of the row's, else, for a slot
    ``library`` was never asked for, the ones laid out with the row, which hold every attorney's. Never ``others/``
    (library_lead.py). Not the nearest of all it ever pulled: a plain document of another kind has the fewest parts,
    so it differs least from a draft whose own parts are missing."""
    from workrunner_adapters.handover_job import library_slots

    slots = library_slots(row)
    for wanted in (_asked(home), slots):
        pulled = [home / "library" / (sub or kind) / "examples" for kind, sub in wanted]
        if held := [p for p in pulled if _docx(p)]:
            return held
    laid = home / "inputs" / "examples"
    # Once ``library`` has answered for a slot, what it gave is the answer, nothing included.
    from workrunner_adapters.library_lead import answered

    given = {
        sub for _kind, sub in slots if laid / sub in answered(home, row)
    }  # by the slot, whatever name it was asked by
    if not slots and any((home / "library").glob(f"*/examples/{CHOICE}")):  # a row that names no kind: for any
        given = {""}
    return [
        laid / sub for sub in dict.fromkeys(["", *(s for _kind, s in slots)]) if sub not in given and _docx(laid / sub)
    ]


# -- the voice -------------------------------------------------------------------------------------------------

VOICE_NOT_HELD = "voice_not_held"
VOICE_SAY = (
    "This new document was drafted without running row_tools library for its kind, or before the signer's voice was "
    "first laid out by it, even if the row came with examples. Run row_tools library with the kind's name (and --for the signer), read voice.txt beside "
    "the examples it lays out, and draft the document again from them."
)


def _voice_held(folder: Path, written: float) -> bool:
    """Whether the lead's own ``library`` call laid out the slot's voice in ``folder`` (library/<kind>/: its choice
    record and its voice record, a voice not read counting as laid), for the attorney the files were chosen for, no
    later than the draft was written: the FIRST time it was laid for that attorney (handed.LAID), so a worker that
    runs ``library`` again never makes a finished draft look older than its voice."""
    from workrunner_adapters import handed

    examples = folder / "examples"
    try:
        doc = json.loads((examples / RECORD).read_text(encoding="utf-8"))
        whose = json.loads((examples / CHOICE).read_text(encoding="utf-8")).get("attorney") or {}
        laid = (examples / RECORD).stat().st_mtime
    except (OSError, ValueError, AttributeError):
        return False
    if not isinstance(doc, dict) or not doc:
        return False
    key = whose.get("key") or None
    if not all(isinstance(v, dict) and v.get("attorney") == key for v in doc.values()):
        return False
    return handed.laid_at(folder).get(key or "", laid) <= written


def _voice_kept(home: Path) -> bool:
    """Whether any voice was ever laid out in the row's home: a row laid out before the voice was kept (2026-12-21)
    holds none, and is not judged by it."""
    from workrunner_adapters import handed

    lib = home / "library"
    return (
        any((home / "inputs" / "examples").rglob(RECORD))
        or any(lib.glob(f"*/examples/{RECORD}"))
        or any(lib.glob(f"*/{handed.LAID}"))
    )


def voice_findings(home: Path, row: dict[str, Any], new: list[tuple[str, Path]]) -> list[Finding]:
    """A refusal for each NEW Word document (``new``: its name and the file the lead wrote) of a row whose library
    slots include a drafting kind (handed.drafting), drafted without the lead's own ``library`` call laying out the
    signer's voice before it was written. Never a companion note or an exhibit copy, never a chronology or a demand,
    never a row that names no kind or was laid out before the voice was kept. Refused on every run: the lead runs
    ``library`` and redrafts."""
    from records_contract import exhibits

    from workrunner_adapters import handed
    from workrunner_adapters.handover_job import library_slots

    slots = [(kind, sub) for kind, sub in _asked(home) or library_slots(row) if handed.drafting(kind)]
    if not slots or not _voice_kept(home):
        return []
    folders = [home / "library" / (sub or kind) for kind, sub in slots]
    out: list[Finding] = []
    for name, src in new:
        if companion.is_note(name) or exhibits.number_of(name) is not None:
            continue
        written = src.stat().st_mtime if src.is_file() else 0.0
        if not any(_voice_held(folder, written) for folder in folders):
            out.append({"code": VOICE_NOT_HELD, "file": name, "say": VOICE_SAY})
    return out


def examples(home: Path, row: dict[str, Any]) -> list[Path]:
    """The firm's finished papers laid out for the row, of any kind: firm words, never what a paper is compared with."""
    return [p for folder in laid_dirs(home, row) for p in _docx(folder)]


def one_of(examples: list[bytes], data: bytes) -> bytes | None:
    """The ONE example ``data`` is compared with, of one slot's: the signer's own where it holds one, else the
    newest, among those of its own kind of set (reference.py's falling order)."""
    pool = [e for e in reference.References(examples, held=False).of(data).examples if format_strict.read(e)]
    pool = [e for e in pool if getattr(e, "own", False)] or pool
    return max(enumerate(pool), key=lambda x: (format_tie.dated(x[1]), x[0]))[1] if pool else None


def nearest(folders: list[Path], data: bytes, base: bytes | None) -> Near | None:
    """(the example compared, by its slot's folder and name; what differs from it), for the slot whose example the
    document is nearest to, since which variant of a kind a letter is is the lead's. A new version of a live file
    answers only for what its base did not already differ in. None: no example code can read."""
    made, before = format_measure.measure(data), format_measure.measure(base) if base is not None else None
    found: list[Near] = []
    for folder in folders if made is not None else []:
        example = one_of(format_check.references(folder), data)
        theirs = format_measure.measure(example) if example is not None else None
        if made is None or theirs is None or example is None:
            continue
        was = set(compared(before, theirs)) if before is not None else set()
        name = next((p.name for p in _docx(folder) if _sha(p.read_bytes()) == _sha(example)), "")
        found.append(
            Near(
                f"{folder.parent.name if folder.name == 'examples' else folder.name}/{name}",
                [d for d in compared(made, theirs, before) if d not in was],
                example,
            )
        )
    return min(found, key=lambda x: len(x[1])) if found else None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def named(home: Path, row: dict[str, Any], made: list[tuple[str, bytes, bytes | None]], found: list[Finding],
          pages_of: Render | None = None, examples: dict[bytes, Near] | None = None) -> tuple[list[Finding], list[Finding]]:  # fmt: skip
    """The shared check's findings with each file's ``format_differs`` made one that names what is off: what differs
    from its example, and the table rows on none of its rendered pages. Added for a file only these find off. And a
    note for each file nothing was compared with or whose pages were not read, an error in either included: nothing
    here refuses a document for good. ``made``: each Word file's (name, bytes, the live version's bytes a new version
    is built on). ``examples``: where the example each file was compared with is put, by the file's bytes."""
    from workrunner_adapters import paper_slot

    off = {str(f.get("file")): f for f in found if f["code"] == FORMAT_DIFFERS}
    out, notes = [f for f in found if f["code"] != FORMAT_DIFFERS], []
    shared = set(examples_dirs(home, row))  # what the shared check compared each file with
    for name, data, base in made:
        lines: list[str] = []
        says: list[str] = []
        finding: Finding = {"code": FORMAT_DIFFERS, "file": name, "part": "format"}
        paired = _tried(lambda n=name, d=data: paper_slot.pair(home, row, n, d)) if _is_word(data) else None
        mine = [s.examples for s in paired.slots if s.examples] if paired is not None else []
        if paired is not None and paired.carried and not (mine and set(mine) <= shared):  # held to another slot
            off.pop(name, None)
        if paired is not None and paired.note is not None and not companion.is_note(name):  # nothing of its kind
            off.pop(name, None)
            notes.append(paired.note)
        elif not companion.is_note(name):  # our own note beside the document: the firm has no example of one
            got = _tried(lambda d=data, b=base, n=name, m=mine: _compared(m, d, b, n in off))
            if got is None:
                notes += [{"code": NO_EXAMPLE, "file": name, "say": NO_EXAMPLE_SAY}] if _is_word(data) else []
            elif got.lines:
                finding["reference"], lines, says = got.name, got.lines, [DIFFERS_SAY]
            if got is not None and examples is not None:
                examples[data] = got
            if _has_caption(data):
                notes.append({"code": CAPTION_UNCHECKED, "file": name, "say": CAPTION_SAY})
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
    """Whether the Word file has a court's caption (a court's line or a case number, revise/formatting.py)."""
    return _is_word(data) and bool((_tried(lambda: formatting.caption_evidence(data)) or (False,))[0])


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


#: Each document rendered in this run, by its sha256: its PDF, None where that failed. One file is asked for its tables
#: and for its pages as pictures (page_pairs.py).
_PDFS: dict[str, bytes | None] = {}


def pdf_of(data: bytes, within: float | None = None) -> bytes | None:
    """The document as a PDF, by the drafting lane's own converter (jobs/drafting/page_limits.py ``convert``), in
    ``within`` seconds when given; None when this machine has none or it failed."""
    if _sha(data) not in _PDFS:
        _PDFS[_sha(data)] = _converted(data, within)
    return _PDFS[_sha(data)]


def _converted(data: bytes, within: float | None) -> bytes | None:
    from jobs.drafting import page_limits as limits  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

    most = limits.CONVERT_TIMEOUT_S
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:  # a converter cut off may still hold it
        path = Path(tmp) / "document.docx"
        path.write_bytes(data)
        try:
            return limits.convert(path, Path(tmp), most if within is None else min(within, most)).read_bytes()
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


__all__ = [
    "VOICE_NOT_HELD",
    "examples",
    "examples_dirs",
    "laid_dirs",
    "lost_rows",
    "named",
    "nearest",
    "record_asked",
    "off_the_pages",
    "render",
    "voice_findings",
]
