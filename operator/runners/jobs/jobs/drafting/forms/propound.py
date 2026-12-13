"""Form interrogatories sent out by the Operator: one filled DISC-001 per order
line, on the firm's own copy of the form, by code (2026-12-13).

``fill_sets(plan_lines, stocked, matter)`` answers, per line, either a filled
PDF or a hold:

0. a stocked copy on the revision the filler fills (Rev. January 1, 2024), or
   ``form_current_copy_missing``: an earlier revision's copy is box evidence only,
   never the blank a set is filled on;
1. the boxes the firm's own stocked sets check for this kind of case and this
   kind of answering party (``pattern``);
2. the set number, counted from the matter's own files (``set_count``);
3. the caption, the attorney block copied from the firm's own copy for the
   responsible attorney (``caption``);
4. the fill, on the blank derived at run time from that same firm copy
   (``firm_blank``), with the file's /ID kept so the same inputs give the same
   bytes on every run (``form_fill.fill(no_new_id=True)``), marked as the
   Operator's own in its properties (``operator_made``: never stocked as the
   firm's);
5. the gate (``form_gate.check``): both reads and the control must say ``ok``,
   else the line holds as ``form_fill_mismatch``.

No model call, no network. A hold's words name codes, boxes and roles, never a
value of the client's (``Hold.why``).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Sequence

from . import caption, disc001, firm_blank, form_fill, form_gate, pattern, set_count
from .catalog import fillable, load
from .stocked import Hold, Stocked, read

MISMATCH = form_gate.MISMATCH
#: No stocked copy on the revision the filler fills (Rev. January 1, 2024): an
#: earlier revision's copy is evidence for the boxes only, never a blank.
NO_CURRENT_COPY = "form_current_copy_missing"
#: What the Operator writes in the properties of every set it fills.
OPERATOR_CREATOR = "SMD Operator"
_OPERATOR = re.compile(r"(?i)\bSMD\b|\boperator\b")


@dataclass(frozen=True)
class PlanLine:
    """One order line: the answering party as the line prints it, and its kind."""

    to_party: str
    answering_kind: str | None  # "person", "company", or None when not known


@dataclass(frozen=True)
class MatterInputs:
    case_class: str | None  # "motor_vehicle" or "other"
    caption: caption.CaptionInputs
    matter_files: tuple[bytes, ...]  # the matter's own PDFs, read for earlier sets


@dataclass(frozen=True)
class Filled:
    pdf: bytes
    name: str  # the file name it is filed under
    set_number: int
    boxes: tuple[str, ...]


def operator_made(pdf: bytes) -> bool:
    """The file's properties name the Operator (or SMD) as its maker."""
    try:
        with form_fill.open_pdf(pdf) as doc:
            meta = doc.metadata or {}
    except Exception:  # noqa: BLE001 - an unreadable file is not proven ours; other checks refuse it
        return False
    return any(_OPERATOR.search(str(meta.get(k) or "")) for k in ("creator", "producer", "author"))


def file_name(set_number: int, party: str) -> str:
    word = set_count.written(set_number, "title")
    return f"Form Interrogatories, Set {word} - {' '.join(party.split()).rstrip('. ')}.pdf"


def blank_copy(stocked: Sequence[Stocked], attorney: str) -> Stocked | None:
    """The firm copy a new set is filled on: a fillable copy the responsible
    attorney's name is printed on, the first by digest (the same one every run)."""
    mine = [
        r.stocked
        for r in (read(s) for s in stocked)
        if r is not None and fillable(r.cat) and caption.same_name(r.values.get("attorney_name", ""), attorney)
    ]
    return min(mine, key=lambda s: hashlib.sha256(s.pdf).hexdigest()) if mine else None


def fill_one(line: PlanLine, stocked: Sequence[Stocked], matter: MatterInputs) -> Filled | Hold:
    cur = load()
    if not any(r is not None and fillable(r.cat) for r in map(read, stocked)):
        return Hold(NO_CURRENT_COPY)
    boxes = pattern.choose(stocked, matter.case_class, line.answering_kind, cur)
    if isinstance(boxes, Hold):
        return boxes
    number = set_count.count(matter.matter_files, matter.caption.clients, line.to_party, stocked)
    if isinstance(number, Hold):
        return number
    values = caption.caption(stocked, matter.caption, line.to_party, number.text)
    if isinstance(values, Hold):
        return values
    source = blank_copy(stocked, matter.caption.attorney)
    if source is None:
        return Hold(caption.MISSING_ATTORNEY, roles=("attorney_name",))
    try:
        derived = firm_blank.derive(source.pdf, cur)
        spec = disc001.spec(cur).with_blank(derived.layout)
        planned = form_fill.plan(spec, derived.layout.sha256, values, boxes.boxes)
        pdf = form_fill.fill(derived.blank, spec, values, boxes.boxes, no_new_id=True, creator=OPERATOR_CREATOR)
    except (firm_blank.FirmBlankError, form_fill.FillError):
        return Hold(MISMATCH)
    if not form_gate.check(pdf, spec, planned).ok:
        return Hold(MISMATCH)
    return Filled(pdf, file_name(number.number, line.to_party), number.number, planned.boxes)


def fill_sets(plan_lines: Sequence[PlanLine], stocked: Sequence[Stocked], matter: MatterInputs) -> list[Filled | Hold]:
    """Per order line, in order: the filled set, or the hold that names why not."""
    return [fill_one(line, stocked, matter) for line in plan_lines]


__all__ = [
    "MISMATCH",
    "NO_CURRENT_COPY",
    "OPERATOR_CREATOR",
    "Filled",
    "MatterInputs",
    "PlanLine",
    "blank_copy",
    "file_name",
    "fill_one",
    "fill_sets",
    "operator_made",
]
