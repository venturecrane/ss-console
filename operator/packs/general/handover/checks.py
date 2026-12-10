"""The parts of the shared check a pack supplies (``records_contract.filing_check``), found by name.

Each part is the SAME function filing uses on main, never a copy, and runs in filing's order:

* ready: the filing scrub, ``records_contract.file_marks.scrub`` (#4508), the function ``jobs/filing.py``
  ``ready_bytes`` runs before any row is hashed. The shared check runs it first and every part reads its
  bytes, so a mark the scrub cleans never refuses a document;
* marks: ``file_marks.left_after_scrub`` (#4508), what filing holds on (``jobs/filing.py`` ``marked``,
  ``documents/code_checks.py`` ``mark_findings``);
* format: the firm's pack's own check as ``documents/job.py`` runs it before filing: ``format_check``'s
  ``document_findings`` for every kind (#4496), and ``format_strict``'s only for the kinds in
  ``format_strict.KINDS``, the propounded sets (#4515);
* cut: nothing the general kind files is cut from source pages (it files Word files only), so no
  document asks for it.

A part not merged yet is None, which blocks. The pack is named through an allow-list
(:data:`FORMAT_CHECKS`), never by an import of a name the inputs give.

WHY (2026-12-10). The workspace's $0 proof accepted 0 of 5 of the firm's own finished documents: this
module read ``marks_in`` on the raw file (before the scrub) and ran a format check that was not filing's.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from types import ModuleType
from typing import Any

from records_contract.filing_check import Checks, FormatCheck


def _law_ca_format(kind: str) -> FormatCheck | None:
    try:
        from packs.law_ca.documents import format_check, format_strict
    except ImportError:
        return None

    def run(name: str, data: bytes, examples: Sequence[bytes]) -> list[str]:
        docs = [{"name": name}]
        found = format_check.document_findings(docs, lambda _d: data, list(examples))
        if kind in format_strict.KINDS:  # documents/job.py: strict.py's rule, the propounded sets alone
            found += format_strict.document_findings(docs, lambda _d: data, list(examples))
        return [str(f.get("code") or "format_differs") for f in found]

    return run


#: Each pack's format check, by name: (document kind) -> the format part, or None when not merged.
FORMAT_CHECKS: dict[str, Callable[[str], FormatCheck | None]] = {"law_ca": _law_ca_format}


def _marks_module() -> ModuleType | None:
    try:
        from records_contract import file_marks  # pyright: ignore[reportAttributeAccessIssue] - #4508
    except ImportError:
        return None
    if not all(hasattr(file_marks, f) for f in ("scrub", "left_after_scrub")):
        return None
    return file_marks


def pack_checks(pack: str, examples: Sequence[bytes], *, kind: str = "") -> Checks:
    """The shared check's parts for ``pack`` and a document of ``kind`` (its document class, "" when the
    hand-over names none); a part not merged yet is None, which blocks."""
    loader = FORMAT_CHECKS.get(pack)
    fmt = loader(kind) if loader is not None else None
    marks = _marks_module()
    found: Any = marks.left_after_scrub if marks is not None else None
    ready: Any = marks.scrub if marks is not None else None
    return Checks(format=fmt, marks=found, cut=None, examples=tuple(examples), ready=ready)


__all__ = ["FORMAT_CHECKS", "pack_checks"]
