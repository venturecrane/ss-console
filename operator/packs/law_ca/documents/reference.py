"""Which of the firm's examples a made document is written to and checked against: one answer for all of them.

WHY (2026-12-10, proof 4 of #4523). Six response drafts came out of the writer double spaced and the format
check held them for not being single spaced "as the same-kind example": the writer had taken its reference
from one set of examples and the check from another. Every reader of a document's reference now asks this
module, once per document: the format writer (format_apply.documents, format_apply.revised through
revise/flow.py), both checks before filing (documents/job.py) and the proof (workrunner_adapters/
format_proof.py). A test fails if any of them reads a reference another way (tests/test_format_reference.py).

THE ANSWER for a document, from the files the job laid out (one attorney's tier per kind of set, workrunner_
adapters/library_choice.py): the readable examples of its own kind of set, else of those that name none, by
the falling order both routes take (subkinds.group_for, library/pick.py). The format check settles its values
from them (format_check.firm_uses); for a kind held to strict.py's rule, the copy library is made from the same
files, so the writer and both checks read one set of files. With no example in the falling order, the format
check reads every example as it did before kinds were read, and a held kind's document is recorded as
``format_no_example_of_its_type`` (``fallbacks``), never held for it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents import format_strict as fs
from packs.law_ca.documents import pleading_grid
from packs.law_ca.documents import subkinds

Read = Callable[[dict[str, Any]], bytes]


@dataclass(frozen=True)
class Reference:
    """What one document is written to and checked against."""

    examples: list[bytes]  # the files themselves
    firm: fc.Firm  # what the format check settles from them
    lib: fs.Library | None  # strict.py's copy library from the same files; None for a kind not held, or none found
    found: bool  # whether the falling order found any example for the document
    tier: str | None = None  # where in the falling order (library/pick.py), e.g. other_set_type


class References:
    """One job's examples, answered per document and kept per kind of set."""

    def __init__(self, examples: Iterable[bytes], held: bool) -> None:
        self.examples = list(examples)
        self.held = held
        self.groups = subkinds.grouped(e for e in self.examples if fs.read(e) is not None)
        self._kept: dict[object, Reference] = {}

    def of(self, data: bytes) -> Reference:
        found = subkinds.group_for(subkinds.of(data), self.groups)
        tier, at = found if found is not None else (None, False)
        if at not in self._kept:
            own = self.groups[at] if found is not None and at is not False else []
            lib = fs.library(own) if self.held and own else None
            firm = lib.firm if lib is not None else fc.firm_uses(own or self.examples)
            self._kept[at] = Reference(own or self.examples, firm, lib, bool(own), tier)
        return self._kept[at]


def _word_files(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [d for d in documents if str(d.get("name", "")).lower().endswith(".docx")]


def findings(documents: list[dict[str, Any]], read: Read, refs: References) -> list[dict[str, Any]]:
    """Both checks on every made Word file, each against its own reference: the format check's findings, for a
    held kind strict.py's rule's, and on pleading paper the grid's (pleading_grid.py)."""
    out: list[dict[str, Any]] = []
    for d in _word_files(documents):
        data, name = read(d), str(d["name"])
        ref = refs.of(data)
        out += fc.findings(name, data, ref.firm) if ref.firm.settled else []
        found = fs.finding(name, data, ref.lib) if ref.lib is not None else None
        if found is not None and structure_differs(data, ref):
            found = {**found, "say": structure_say(data, ref)}  # what the redraft must change: the structure
        out += [found] if found is not None else []
        grid = pleading_grid.finding(name, data, ref.examples)  # on pleading paper: every line on its number
        out += [grid] if grid is not None else []
    return out


#: What a draft whose labels are shown another way than its example's is sent back with (the job's one
#: revision before filing, documents/job.py ``_filed_with_note``): code never converts one into the other.
STRUCTURE_SAY = {
    fc.TYPED_LABELS: (
        "The firm's example types each request's label (such as REQUEST FOR ADMISSION NO. 1:) as a paragraph of "
        "its own, formatted as the example's labels, with the request's text in the paragraph after it; this "
        "draft numbers its requests with Word's list numbering instead. Type each label as its own paragraph, "
        "as the example does, and take every label's and request's formatting from the example."
    ),
    fc.NUMBERED_LABELS: (
        "The firm's example numbers its requests with Word's list numbering, the label (such as REQUEST FOR "
        "ADMISSION NO. 1:) shown by the list on the request's own paragraph; this draft types each label as "
        "words. Number the requests with the example's list numbering, as the example does, and take every "
        "request's formatting from the example."
    ),
}


def structure_differs(data: bytes, ref: Reference) -> bool:
    """Whether a draft shows its labels another way than every example it is held to does."""
    mine = fc.label_structure(data)
    theirs = set().union(*(fc.label_structure(e) for e in ref.examples)) if ref.examples else set()
    return bool(mine and theirs and not mine & theirs)


def structure_say(data: bytes, ref: Reference) -> str:
    theirs = set().union(*(fc.label_structure(e) for e in ref.examples))
    return STRUCTURE_SAY[fc.TYPED_LABELS if fc.TYPED_LABELS in theirs else fc.NUMBERED_LABELS]


def fallbacks(documents: list[dict[str, Any]], read: Read, refs: References) -> list[dict[str, Any]]:
    """Each made Word file of a held kind that no example in the falling order holds: written and checked by the
    format check alone, recorded for the step's result."""
    if not refs.held or not refs.groups:
        return []
    return [
        {"file": str(d["name"]), "code": fs.NO_EXAMPLE_OF_ITS_TYPE}
        for d in _word_files(documents)
        if not refs.of(read(d)).found
    ]


__all__ = ["Reference", "References", "fallbacks", "findings"]
