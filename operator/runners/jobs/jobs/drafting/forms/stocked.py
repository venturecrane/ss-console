"""A firm's own served form-interrogatory sets as the propounding code takes
them, and the hold every step of it returns (2026-12-13).

``Stocked`` is one of the firm's served copies kept in its Document Library
(the ledger's ``court_form`` entry: the copy's bytes, the revision as the ledger
spells it, the kind of case, the kind of party it asked, the attorney key).
``read(stocked)`` reads its checked boxes and caption fields through the
layout derived from the copy itself (``firm_blank``), or None when the copy
cannot be read (it then never counts).

``Hold`` is the answer of a step that cannot decide: a code and the box numbers
or roles it concerns, never a value read from a client's file.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from . import firm_blank
from .catalog import CURRENT, DISC_001, REV_2008, Catalogue, CatalogueError, load_any

#: The ledger's revision spelling -> the catalogue's.
REVISIONS: Mapping[str, str] = {"2024-01-01": CURRENT, "2008-01-01": REV_2008}
#: The catalogue's spelling -> the ledger's.
LEDGER_REVISION: Mapping[str, str] = {v: k for k, v in REVISIONS.items()}
CASE_CLASSES = ("motor_vehicle", "other")
ANSWERING_KINDS = ("person", "company")


@dataclass(frozen=True)
class Stocked:
    pdf: bytes
    revision: str  # as the ledger spells it: "2024-01-01"
    case_class: str  # CASE_CLASSES
    answering_kind: str | None  # ANSWERING_KINDS, or None when not known
    attorney: str | None = None  # the ledger's attorney key, or None


@dataclass(frozen=True)
class Hold:
    code: str
    boxes: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()

    def why(self) -> str:
        """The hold in words: its code and what it names, never a client's value."""
        named = [*(f"box {b}" for b in self.boxes), *(f"the {r} line" for r in self.roles)]
        return self.code + (f": {', '.join(named)}" if named else "")


@dataclass(frozen=True)
class SetRead:
    """One stocked copy, read: its catalogue, its checked boxes, its caption fields."""

    stocked: Stocked
    cat: Catalogue
    on: frozenset[str]
    values: Mapping[str, str] = field(default_factory=dict)


def catalogue_of(revision: str) -> Catalogue | None:
    """The catalogue of a ledger revision ("2024-01-01"), or None when not catalogued."""
    name = REVISIONS.get(revision)
    if name is None:
        return None
    try:
        return load_any(DISC_001, name)
    except CatalogueError:
        return None


def read(stocked: Stocked) -> SetRead | None:
    """The copy's boxes and fields through its own derived layout, or None:
    an uncatalogued revision, a copy that does not print the revision it is
    recorded as, or a copy whose fields cannot be read never counts."""
    cat = catalogue_of(stocked.revision)
    if cat is None or firm_blank.revision(stocked.pdf) != cat.revision:
        return None
    try:
        fields = firm_blank.read_copy(stocked.pdf, cat)
    except firm_blank.FirmBlankError:
        return None
    return SetRead(stocked, cat, fields.on, dict(fields.values))


__all__ = [
    "ANSWERING_KINDS",
    "CASE_CLASSES",
    "LEDGER_REVISION",
    "REVISIONS",
    "Hold",
    "SetRead",
    "Stocked",
    "catalogue_of",
    "read",
]
