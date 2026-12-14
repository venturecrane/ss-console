"""DISC-001, the propounding party's form interrogatories, as a ``FormSpec``.

The first spec the filler and the gate take. Its blanks, page text and boxes
come from the catalogue (``catalog.load``); its own plan rules are the ones
the printed form sets: exactly one Sec. 4(a) definition box, at least one
interrogatory, and a typed INCIDENT definition with box 4(a)(2) and only with
it. The date and signature-name lines are never typed: the firm serves them
empty (16 of its 16 sets on this revision, measured 2026-12-03) and the
attorney signs and dates. The gate's pixel read is ``checkbox.pixel_read``
against the catalogue's printed boxes.
"""

from __future__ import annotations

from typing import Mapping

from . import checkbox
from .catalog import ROLES, Catalogue, load
from .form_spec import FormSpec, PixelSeen

DEFINE_YOURS = "4(a)(2)"  # the definition box whose INCIDENT definition is typed in
NEVER_TYPED = frozenset({"date", "signature_name"})
MULTILINE = frozenset({"definition_text"})


def rules(cat: Catalogue, values: Mapping[str, str], boxes: tuple[str, ...]) -> list[str]:
    """The printed form's own rules for a plan, one sentence per problem."""
    out: list[str] = []
    defs = [b for b in boxes if b in cat.definition_boxes]
    if len(defs) != 1:
        out.append(
            f"exactly one of the form's definition boxes {sorted(cat.definition_boxes)} is checked, not {len(defs)}"
        )
    if not any(cat.has(b) for b in boxes):
        out.append("no interrogatory is checked")
    if (DEFINE_YOURS in boxes) != bool(values.get("definition_text")):
        out.append(f"a typed INCIDENT definition goes with box {DEFINE_YOURS} and only with it")
    return out


def read_pixels(cat: Catalogue, pdf: bytes, baseline: bytes | None = None) -> PixelSeen:
    """The boxes a filled DISC-001's rendered pages show checked: the ink a mark
    adds inside each box over the same box on ``baseline`` (the blank the copy
    derives to; else none, the court's own blank prints nothing inside a box),
    at ``checkbox.ADDED_MIN``. A faint mark (Acrobat's own /True check) reads
    checked; a firm's heavier frame, on its blank too, does not."""
    base = checkbox.form_pages(baseline) if baseline is not None else None
    pr = checkbox.pixel_read(checkbox.form_pages(pdf), checkbox.geometry(cat), cat, baseline=base)
    return PixelSeen(pr.checked(checkbox.ADDED_MIN), tuple(pr.unreadable_pages))


def spec(cat: Catalogue | None = None, baseline: bytes | None = None) -> FormSpec:
    """The form's spec; ``baseline``: the blank its pixel read measures marks over (``read_pixels``)."""
    cat = cat or load()
    return FormSpec(
        form=f"{cat.form} [{cat.revision}]",
        blanks=cat.blanks,
        page_text_sha256=cat.page_text_sha256,
        box_keys=cat.box_keys,
        roles=ROLES,
        never_typed=NEVER_TYPED,
        multiline=MULTILINE,
        rules=lambda values, boxes: rules(cat, values, boxes),
        read_pixels=lambda pdf: read_pixels(cat, pdf, baseline),
    )
