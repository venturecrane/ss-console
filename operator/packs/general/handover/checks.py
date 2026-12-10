"""The parts of the shared check a pack supplies (``records_contract.filing_check``), found by name.

Each part comes from the piece of work that carries it, and is None (blocking) until that piece is merged:

* format: the firm's pack's ``documents/format_check.py`` (#4496), against the firm's own examples;
* marks: ``records_contract.file_marks`` (#4508);
* cut: nothing the general kind files is cut from source pages (it files Word files only), so no
  document asks for it.

The pack is named through an allow-list (:data:`FORMAT_CHECKS`), never by an import of a name the inputs give.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from types import ModuleType
from typing import Any

from records_contract.filing_check import Checks


def _law_ca_format() -> ModuleType | None:
    try:
        from packs.law_ca.documents import format_check  # pyright: ignore[reportAttributeAccessIssue] - #4496
    except ImportError:
        return None
    return format_check


#: Each pack's format check, by name (#4496 adds ``format_check`` to the law pack).
FORMAT_CHECKS: dict[str, Callable[[], ModuleType | None]] = {"law_ca": _law_ca_format}


def _marks_module() -> ModuleType | None:
    try:
        from records_contract import file_marks  # pyright: ignore[reportAttributeAccessIssue] - #4508
    except ImportError:
        return None
    return file_marks


def format_findings(module: ModuleType, examples: Sequence[bytes]) -> Callable[[str, bytes], list[str]]:
    """(file name, bytes) -> the format check's codes for that file against the firm's examples."""
    firm = module.firm_uses(list(examples))

    def run(name: str, data: bytes) -> list[str]:
        return [str(f.get("code") or "format_differs") for f in module.findings(name, data, firm)]

    return run


def pack_checks(pack: str, examples: Sequence[bytes]) -> Checks:
    """The shared check's parts for ``pack``; a part not merged yet is None, which blocks."""
    loader = FORMAT_CHECKS.get(pack)
    fmt_module = loader() if loader is not None else None
    marks_module = _marks_module()
    fmt: Any = None
    if fmt_module is not None:
        found = format_findings(fmt_module, examples)
        fmt = lambda name, data, _examples: found(name, data)  # noqa: E731 - the filing check's signature
    marks: Any = None
    if marks_module is not None:
        marks = marks_module.marks_in
    return Checks(format=fmt, marks=marks, cut=None, examples=tuple(examples))


__all__ = ["FORMAT_CHECKS", "format_findings", "pack_checks"]
