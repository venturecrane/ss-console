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
   bytes on every run (``form_fill.fill(no_new_id=True)``), and no mark of
   ours anywhere in its properties (a firm's document is the firm's);
5. the gate (``form_gate.check``): both reads and the control must say ``ok``,
   else the line holds as ``form_fill_mismatch``.

No model call, no network. A hold's words name codes, boxes and roles, never a
value of the client's (``Hold.why``).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Sequence

from records_contract import file_names

from . import caption, disc001, firm_blank, form_fill, form_gate, pattern, set_count
from .catalog import fillable, load
from .form_spec import Layout
from .stocked import Hold, Stocked, read

MISMATCH = form_gate.MISMATCH
#: No stocked copy on the revision the filler fills (Rev. January 1, 2024): an
#: earlier revision's copy is evidence for the boxes only, never a blank.
NO_CURRENT_COPY = "form_current_copy_missing"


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
    fingerprint: str = ""  # ``fill_fingerprint``: the filing records it as FINGERPRINT_KEY


#: The key a filing record keeps a filed form's ``fill_fingerprint`` under
#: (``library_setup/filed_records.py`` reads it).
FINGERPRINT_KEY = "form_fingerprint"
#: The lines the attorney fills in after we file: never part of the fingerprint.
SIGNED_ROLES = disc001.NEVER_TYPED


def fill_fingerprint(pdf: bytes, layout: Layout) -> str:
    """A sha256 over what a filled form says, except the lines the attorney adds
    by hand (the date and the signature line): every other role's text (spacing
    normalised) and the boxes on, in order. Our filled copy and the copy served
    after the attorney dates and signs it have the same fingerprint, though not
    the same bytes. ``layout`` is the copy's own (``firm_blank.derive``); only its
    roles and box keys count, never its blank's digest."""
    read = form_gate.read_fields(pdf, layout)
    values = {r: " ".join(str(read.values.get(r, "")).split()) for r in sorted(layout.fields) if r not in SIGNED_ROLES}
    body = json.dumps({"values": values, "on": sorted(read.on)}, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def marked_as_ours(pdf: bytes) -> bool:
    """The file's properties carry a mark of ours (``form_fill.marks_in_properties``,
    by ``records_contract.file_marks``): a file we made before marks were scrubbed,
    or one a writer of ours marked. A set the Operator fills now carries none, so
    whether a copy was the Operator's is decided by where it came from, not here."""
    try:
        with form_fill.open_pdf(pdf) as doc:
            return bool(form_fill.marks_in_properties(doc))
    except Exception:  # noqa: BLE001 - an unreadable file is not proven ours; other checks refuse it
        return False


def file_name(set_number: int, party: str) -> str:
    word = set_count.written(set_number, "title")
    # The party as a part of a file name (records_contract.file_names): "d/b/a" never makes the name a path.
    return f"Form Interrogatories, Set {word} - {file_names.part(party)}.pdf"


def blank_copy(stocked: Sequence[Stocked], attorney: str) -> Stocked | None:
    """The firm copy a new set is filled on: a fillable copy the responsible
    attorney's name is printed on, the first by digest (the same one every run)."""
    mine = [
        r.stocked
        for r in (read(s) for s in stocked)
        if r is not None and fillable(r.cat) and caption.same_attorney(r.values.get("attorney_name", ""), attorney)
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
        spec = disc001.spec(cur, baseline=derived.blank).with_blank(derived.layout)
        planned = form_fill.plan(spec, derived.layout.sha256, values, boxes.boxes)
        pdf = form_fill.fill(derived.blank, spec, values, boxes.boxes, no_new_id=True)
    except (firm_blank.FirmBlankError, form_fill.FillError):
        return Hold(MISMATCH)
    if not form_gate.check(pdf, spec, planned).ok:
        return Hold(MISMATCH)
    return Filled(
        pdf,
        file_name(number.number, line.to_party),
        number.number,
        planned.boxes,
        fill_fingerprint(pdf, derived.layout),
    )


def fill_sets(plan_lines: Sequence[PlanLine], stocked: Sequence[Stocked], matter: MatterInputs) -> list[Filled | Hold]:
    """Per order line, in order: the filled set, or the hold that names why not."""
    return [fill_one(line, stocked, matter) for line in plan_lines]


__all__ = [
    "FINGERPRINT_KEY",
    "MISMATCH",
    "NO_CURRENT_COPY",
    "Filled",
    "MatterInputs",
    "PlanLine",
    "blank_copy",
    "file_name",
    "fill_one",
    "fill_fingerprint",
    "fill_sets",
    "marked_as_ours",
]
