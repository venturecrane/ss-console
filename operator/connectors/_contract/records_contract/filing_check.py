"""The one check before any document the firm will read is filed (docs/plans/job-runner/map.md).
Trade-neutral: it names no trade, no document kind and no vendor. Stdlib only.

Every route that files a firm document calls :func:`check`: the recipe kinds, the hand-over, and SMD's
recorder. Its four parts, each a callable the caller passes in, so the check itself holds no pattern of any
trade:

* ``format``: the firm's formatting kept, measured against its own library examples (the pack's
  format check, ``documents/reference.py`` ``findings``);
* ``marks``: no mark of ours in any part of the file (``records_contract/file_marks.py``);
* ``cut``: every cut PDF page compared with its source page (no caller supplies one today: ``None`` blocks
  a cut document, as below);
* the row's own, in code here: the document is on the handed-over matter, a new version names only
  a file the hand-over was given, and a Word file shows no words of the hidden data the filing removes and
  keeps none the reset should have removed (``records_contract/borrowed.py`` ``findings``, read on the file as
  made, before the reset: what it removes cannot be compared after it).

A PART THE CALLER COULD NOT SUPPLY BLOCKS. ``None`` for a part is ``check_unavailable:<part>``, a blocking
finding: a caller whose pack supplies no such part files nothing that needs it.
A part that raises is ``check_failed:<part>``, blocking too. Never a pass by default.

THE SCRUB COMES FIRST, as filing does it. Filing makes a Word file ready before anything reads it
(``jobs/filing.py`` ``ready_bytes``: every mark of ours code can fix is scrubbed), and files those bytes. A
pack's ``ready`` is that same function, without the reset of a Word file's hidden data, which :func:`ready` runs
after it by where the file came from (``borrowed.own``: this matter's own document keeps its own); every part
reads the ready bytes. A part
read before the scrub refuses a document the scrub would clean, which is what the workspace's $0 proof found
on the firm's own finished documents (2026-12-10). The caller files :func:`ready`'s bytes, never the raw ones.

Findings are ``{"code", "file", "part"}`` (and a hidden-data finding's ``what``, the part and the field or the
kind of data, and ``fixable``): codes, part names and file names only, never document text.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from records_contract import borrowed

PARTS = ("format", "marks", "cut")
#: Every code a finding may carry. Each blocks: the check has no advisory findings.
CODES = (
    "format_differs",
    "internal_mark_in_file",
    "cut_page_differs",
    "wrong_matter",
    *borrowed.CODES,
    "file_not_handed_over",
    "check_unavailable",
    "check_failed",
)

#: (file name, bytes, the firm's example files) -> the codes found (each a format finding).
FormatCheck = Callable[[str, bytes, Sequence[bytes]], Sequence[str]]
#: (bytes) -> the marks found (any non-empty answer is one finding).
MarksCheck = Callable[[bytes], Sequence[Any]]
#: (file name, bytes) -> the pages that differ from their source (any non-empty answer is one finding).
CutCheck = Callable[[str, bytes], Sequence[Any]]
#: (bytes) -> the bytes as filed: the filing scrub of an office file.
Ready = Callable[[bytes], bytes]


@dataclass(frozen=True)
class Document:
    """One file about to be filed: its name as filed, its bytes, the matter it goes on, and for a new
    version the file id it replaces."""

    name: str
    data: bytes
    matter: str
    revises: str = ""
    cut: bool = False  # a PDF code cut from source pages: the cut part checks it


@dataclass(frozen=True)
class Checks:
    """The three parts a pack supplies. ``None`` means not available here: it blocks."""

    format: FormatCheck | None = None
    marks: MarksCheck | None = None
    cut: CutCheck | None = None
    examples: Sequence[bytes] = field(default_factory=tuple)
    #: The filing scrub, run before every part (None: the bytes are filed as they are).
    ready: Ready | None = None
    #: The firm's accepted library bases a document may be started from: the hidden data they carry is the firm's.
    bases: tuple[bytes, ...] = ()
    #: When the row started (ISO, UTC): a tracked change or comment dated at or after it is the job's own.
    since: str = ""


def _word(name: str) -> bool:
    return name.lower().endswith(".docx")


def _office(name: str) -> bool:
    return name.lower().endswith((".docx", ".xlsx"))


def _ready_bytes(doc: Document, checks: Checks) -> bytes:
    data = checks.ready(doc.data) if checks.ready is not None else doc.data
    if _word(doc.name):
        mine = borrowed.own(data, doc.matter, bool(doc.revises), checks.bases)
        data = borrowed.reset(data, own=mine, since=checks.since)
    return data


def ready(doc: Document, checks: Checks) -> Document:
    """``doc`` as it is filed: an office file through the pack's filing scrub and a Word file's hidden data reset,
    any other file as it is. A scrub that raises leaves the bytes as they were (and :func:`check` blocks on it)."""
    if checks.ready is None or not _office(doc.name):
        return doc
    try:
        data = _ready_bytes(doc, checks)
    except Exception:  # noqa: BLE001 - check() reports it; the bytes stay as they were
        return doc
    return doc if data == doc.data else replace(doc, data=data)


def _run(part: str, name: str, fn: Callable[[], Sequence[Any]]) -> list[dict[str, Any]] | None:
    try:
        return [] if not fn() else None
    except Exception:  # noqa: BLE001 - a part that cannot run blocks, never passes
        return [{"code": "check_failed", "file": name, "part": part}]


def check(
    documents: Iterable[Document], *, matter: str, handed_files: frozenset[str] | None, checks: Checks
) -> list[dict[str, Any]]:
    """Every blocking finding on the documents; [] only when every part ran and found nothing.

    ``matter``: the matter the work was handed over on. ``handed_files``: the file ids a new version may
    name (None: no new version may be filed)."""
    out: list[dict[str, Any]] = []
    docs = list(documents)
    for part in PARTS:
        if getattr(checks, part) is None and _needed(part, docs):
            out.append({"code": "check_unavailable", "file": "", "part": part})
    for doc in docs:
        if _word(doc.name):
            try:
                made = checks.ready(doc.data) if checks.ready is not None else doc.data
                found = borrowed.findings(made, matter, bool(doc.revises), checks.bases, checks.since)
                out += [{**f, "file": doc.name, "part": "borrowed"} for f in found]
            except Exception:  # noqa: BLE001 - a part that cannot run blocks, never passes
                out.append({"code": "check_failed", "file": doc.name, "part": "borrowed"})
        if checks.ready is not None and _office(doc.name):
            try:
                doc = replace(doc, data=_ready_bytes(doc, checks))
            except Exception:  # noqa: BLE001 - a scrub that cannot run blocks, never passes
                out.append({"code": "check_failed", "file": doc.name, "part": "ready"})
        if doc.matter != matter:
            out.append({"code": "wrong_matter", "file": doc.name, "part": "row"})
        if doc.revises and (handed_files is None or doc.revises not in handed_files):
            out.append({"code": "file_not_handed_over", "file": doc.name, "part": "row"})
        out += _parts(doc, checks)
    return out


def notes(documents: Iterable[Document], checks: Checks) -> list[dict[str, Any]]:
    """What the filing removes and says, never refuses: each Word file's count of the tracked changes and comments
    it came with from a document not this matter's own (records_contract.borrowed ``notes``)."""
    out: list[dict[str, Any]] = []
    for doc in documents:
        if _word(doc.name):
            try:
                made = checks.ready(doc.data) if checks.ready is not None else doc.data
                found = borrowed.notes(made, doc.matter, bool(doc.revises), checks.bases, checks.since)
            except Exception:  # noqa: BLE001 - a note that cannot be counted: check() blocks on the same bytes
                continue
            out += [{**f, "file": doc.name, "part": "borrowed"} for f in found]
    return out


def _needed(part: str, docs: list[Document]) -> bool:
    if part == "cut":
        return any(d.cut for d in docs)
    if part == "format":
        return any(_word(d.name) for d in docs)
    return bool(docs)


def _parts(doc: Document, checks: Checks) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if checks.format is not None and _word(doc.name):
        fmt = checks.format
        try:
            codes = list(fmt(doc.name, doc.data, checks.examples))
        except Exception:  # noqa: BLE001 - a part that cannot run blocks, never passes
            codes = ["check_failed"]
        out += [{"code": c if c in CODES else "format_differs", "file": doc.name, "part": "format"} for c in codes]
    if checks.marks is not None:
        marks = checks.marks
        found = _run("marks", doc.name, lambda: marks(doc.data))
        out += found if found is not None else [{"code": "internal_mark_in_file", "file": doc.name, "part": "marks"}]
    if checks.cut is not None and doc.cut:
        cut = checks.cut
        found = _run("cut", doc.name, lambda: cut(doc.name, doc.data))
        out += found if found is not None else [{"code": "cut_page_differs", "file": doc.name, "part": "cut"}]
    return out


__all__ = [
    "CODES",
    "PARTS",
    "Checks",
    "CutCheck",
    "Document",
    "FormatCheck",
    "MarksCheck",
    "Ready",
    "check",
    "notes",
    "ready",
]
