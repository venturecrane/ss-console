"""The one check before any document the firm will read is filed (docs/plans/job-runner/workspace-handoff.md,
section 4). Trade-neutral: it names no trade, no document kind and no vendor. Stdlib only.

Every route that files a firm document calls :func:`check`: the recipe kinds, the hand-over, and SMD's
recorder. Its four parts, each a callable the caller passes in, so the check itself holds no pattern of any
trade:

* ``format``: the firm's formatting kept, measured against its own library examples (the pack's
  format check; #4496 moves it into the packs, ``documents/format_check.py``);
* ``marks``: no mark of ours in any part of the file (#4508, ``records_contract/file_marks.py``);
* ``cut``: every cut PDF page compared with its source page (#4499, ``workrunner_adapters/cut_audit.py``);
* the row's own, in code here: the document is on the handed-over matter, and a new version names only
  a file the hand-over was given.

A PART THE CALLER COULD NOT SUPPLY BLOCKS. ``None`` for a part is ``check_unavailable:<part>``, a blocking
finding: while #4496, #4508 or #4499 is unmerged, the part it carries is missing and nothing is filed.
A part that raises is ``check_failed:<part>``, blocking too. Never a pass by default.

Findings are ``{"code", "file", "part"}``: codes and file names only, never document text.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

PARTS = ("format", "marks", "cut")
#: Every code a finding may carry. Each blocks: the check has no advisory findings.
CODES = (
    "format_differs",
    "internal_mark_in_file",
    "cut_page_differs",
    "wrong_matter",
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


def _word(name: str) -> bool:
    return name.lower().endswith(".docx")


def _run(part: str, name: str, fn: Callable[[], Sequence[Any]]) -> list[dict[str, str]] | None:
    try:
        return [] if not fn() else None
    except Exception:  # noqa: BLE001 - a part that cannot run blocks, never passes
        return [{"code": "check_failed", "file": name, "part": part}]


def check(
    documents: Iterable[Document], *, matter: str, handed_files: frozenset[str] | None, checks: Checks
) -> list[dict[str, str]]:
    """Every blocking finding on the documents; [] only when every part ran and found nothing.

    ``matter``: the matter the work was handed over on. ``handed_files``: the file ids a new version may
    name (None: no new version may be filed)."""
    out: list[dict[str, str]] = []
    docs = list(documents)
    for part in PARTS:
        if getattr(checks, part) is None and _needed(part, docs):
            out.append({"code": "check_unavailable", "file": "", "part": part})
    for doc in docs:
        if doc.matter != matter:
            out.append({"code": "wrong_matter", "file": doc.name, "part": "row"})
        if doc.revises and (handed_files is None or doc.revises not in handed_files):
            out.append({"code": "file_not_handed_over", "file": doc.name, "part": "row"})
        out += _parts(doc, checks)
    return out


def _needed(part: str, docs: list[Document]) -> bool:
    if part == "cut":
        return any(d.cut for d in docs)
    if part == "format":
        return any(_word(d.name) for d in docs)
    return bool(docs)


def _parts(doc: Document, checks: Checks) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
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


__all__ = ["CODES", "PARTS", "Checks", "CutCheck", "Document", "FormatCheck", "MarksCheck", "check"]
