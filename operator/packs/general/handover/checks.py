"""The parts of the shared check a pack supplies (``records_contract.filing_check``), found by name.

Each part is the SAME function filing uses on main, never a copy, and runs in filing's order:

* ready: the filing scrub of marks of ours, ``records_contract.file_marks.scrub_ours``; the shared check runs it
  first, then resets a Word file's hidden data by where the file came from (``borrowed.reset``), which is
  ``file_marks.scrub`` as ``jobs/filing.py`` ``ready_bytes`` runs it; every part reads those bytes, so a mark the
  scrub cleans never refuses a document;
* marks: ``file_marks.left_after_scrub``, what filing holds on (``jobs/filing.py`` ``marked``,
  ``documents/code_checks.py`` ``mark_findings``);
* format: the firm's pack's own check as ``documents/job.py`` runs it before filing,
  ``documents/reference.py`` ``findings``: the format check against the examples of the document's own kind
  of set, and strict.py's rule too for a kind the pack holds to it (``format_strict.held``: the kind's
  ``format.toml`` names its examples);
* cut: nothing the general kind files is cut from source pages (it files Word files only), so no
  document asks for it.

The pack is named through an allow-list (:data:`FORMAT_CHECKS`), never by an import of a name the inputs
give, and a document kind is read only as the name of one of the pack's own kind folders.

WHY (2026-12-10). The workspace's $0 proof accepted 0 of 5 of the firm's own finished documents: this
module read ``marks_in`` on the raw file (before the scrub) and ran a format check that was not filing's.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from records_contract import file_marks
from records_contract.filing_check import Checks, FormatCheck

from packs.law_ca.documents import format_strict, reference

#: The law pack's kind folders: a kind is held to strict.py's rule only as its own folder says.
LAW_CA_KINDS = Path(__file__).resolve().parents[2] / "law_ca" / "kinds"


def _law_ca_held(kind: str) -> bool:
    """Whether documents/job.py holds a document of ``kind`` to strict.py's rule: a kind the pack has a
    folder for, whose format.toml names its examples. A kind the pack does not know is not held."""
    known = {p.name for p in LAW_CA_KINDS.iterdir() if p.is_dir()} if LAW_CA_KINDS.is_dir() else set()
    return kind in known and format_strict.held(LAW_CA_KINDS / kind)


def _law_ca_format(kind: str) -> FormatCheck:
    held = _law_ca_held(kind)

    def run(name: str, data: bytes, examples: Sequence[bytes]) -> list[str]:
        refs = reference.References(list(examples), held)
        found = reference.findings([{"name": name}], lambda _d: data, refs)
        return [str(f.get("code") or "format_differs") for f in found]

    return run


#: Each pack's format check, by name: (document kind) -> the format part.
FORMAT_CHECKS: dict[str, Callable[[str], FormatCheck]] = {"law_ca": _law_ca_format}


def pack_checks(pack: str, examples: Sequence[bytes], *, kind: str = "") -> Checks:
    """The shared check's parts for ``pack`` and a document of ``kind`` (its document class, "" when the
    hand-over names none). A pack with no format check here gets none, which blocks."""
    loader = FORMAT_CHECKS.get(pack)
    fmt = loader(kind) if loader is not None else None
    return Checks(
        format=fmt, marks=file_marks.left_after_scrub, cut=None, examples=tuple(examples), ready=file_marks.scrub_ours
    )


__all__ = ["FORMAT_CHECKS", "pack_checks"]
