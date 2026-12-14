"""A firm's blank DISC-001 and its layout, derived at run time from one of its
own served copies (2026-12-13).

The firm serves the court's form interrogatories on its own fillable copy of
the form, a different build from the court's blank (``blank_layout.py``). A new
set is filled on the firm's own copy, so the firm's served copy is stocked in
its Document Library and, each time a set is made, its blank and layout are
derived here, beside the stocked copy, never committed (nothing keyed to a
firm's file goes into git):

* ``clear(copy)``: every field emptied, every checkbox off, every push button
  (its caption and image could carry the served matter's text), every link,
  and every action or script at any depth deleted (``form_clean``), the XFA copy, every annotation that is not a form
  field, every embedded file and the document metadata removed, unreferenced
  objects collected: no value of the served matter survives;
* ``layout_of(blank, cat)``: the cleared copy's printed pages must be the
  catalogued form's, page by page; then each field's role from the label
  printed beside it and each checkbox's number from the printed box it sits
  in. A revision the filler does not fill takes a box-only layout;
* ``derive(copy, cat)``: both, from a FILLED copy as well as an empty one.
  The layout is always read from the cleared copy, with its labels read from
  pages whose widgets are removed: a filled copy's typed values (and a note
  typed on it) are part of its text layer, and were read as labels or as
  printed text until 2026-12-13, so a filled firm copy was refused;
* ``read_copy(copy, cat)``: the filled copy's boxes and caption fields, read
  through that derived layout (``form_gate.read_fields``);
* ``revision(copy)``: the revision the copy's FORM pages print (a proof of
  service on another page prints its own footer, never counted), read in
  either spacing ("January 1, 2008" or "January 1,2008"); None when the form
  pages print none, or more than one.

Pure code over bytes; no model call, no network. A copy that cannot be read is
refused with a sentence that names pages, roles and boxes, never a value.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ...matter import pdf as matter_pdf
from . import blank_layout, checkbox, form_clean, form_fill
from .catalog import OPTIONAL_ROLES, READ_ROLES, ROLES, Catalogue, fillable
from .form_gate import FieldRead, read_fields
from .form_spec import Layout, SpecError, parse_layout

#: A DISC-001 revision line as printed, in either spacing after the comma.
_REVISION = re.compile(r"DISC-001\s*\[\s*Rev\.\s*([A-Z][a-z]+)\s+(\d{1,2})\s*,\s*(\d{4})\s*\]")


class FirmBlankError(ValueError):
    """The copy is not a firm copy of a catalogued form this code can read."""


@dataclass(frozen=True)
class Derived:
    """A firm copy's derived blank (bytes) and that blank's layout."""

    blank: bytes
    layout: Layout


def revision(copy: bytes) -> str | None:
    """ "Rev. January 1, 2024" (normalised) as the copy's DISC-001 form pages
    print it; None when they print none, more than one, or the copy is not a PDF."""
    try:
        texts = matter_pdf.page_texts(copy)
    except Exception:  # noqa: BLE001 - an unreadable file prints no revision
        return None
    found = {
        f"Rev. {m.group(1)} {int(m.group(2))}, {m.group(3)}"
        for t in texts
        if checkbox.form_page(t) is not None
        for m in _REVISION.finditer(t)
    }
    return next(iter(found)) if len(found) == 1 else None


def _clear_page(page: Any) -> None:
    for annot in list(page.annots()):
        page.delete_annot(annot)
    for w in page.widgets():
        if form_fill.is_value_field(w):
            form_fill.set_widget(w, False if form_fill.is_checkbox(w) else "")


def clear(copy: bytes) -> bytes:
    """The copy with every field cleared and every trace of the served matter
    (push buttons, actions, XFA data, annotations, attachments, metadata) removed."""
    with form_fill.open_pdf(copy) as doc:
        form_fill.remove_push_buttons(doc)
        form_clean.drop_links(doc)
        form_clean.strip_active(doc)
        for page in doc:
            _clear_page(page)
        for name in list(doc.embfile_names()):
            doc.embfile_del(name)
        doc.set_metadata({})
        doc.del_xml_metadata()
        return form_fill.save(doc, no_new_id=True)  # the same copy derives the same blank, every run


def printed_boxes(cat: Catalogue) -> dict[str, tuple[int, list[float]]]:
    """key -> (page, printed box rectangle): the interrogatories, then Sec. 4(a)."""
    out = {i.number: (i.box.page, list(i.box.rect)) for i in cat.interrogatories}
    out.update({k: (b.page, list(b.rect)) for k, b in cat.definition_boxes.items()})
    return out


def layout_of(blank: bytes, cat: Catalogue) -> dict[str, Any]:
    """A firm blank's layout as catalogue data: its printed pages must be the
    form's, page by page, before any field is mapped. Raises ``ValueError``."""
    texts = form_fill.printed_text_sha256(blank)
    differ = [i + 1 for i, (a, b) in enumerate(zip(texts, cat.page_text_sha256)) if a != b]
    if len(texts) != cat.pages or differ:
        raise ValueError(f"the blank's printed pages are not the court form's (pages {differ or 'count'}); refused")
    with form_fill.open_pdf(blank) as doc, form_fill.open_pdf(form_fill.printed_only(blank)) as labels:
        return blank_layout.layout(doc, "firm", printed_boxes(cat), labels_doc=labels, boxes_only=not fillable(cat))


#: Copies already derived in this process, by what decides the answer (a job
#: reads one stocked copy for its boxes, its caption and its blank).
_DERIVED: dict[tuple[Any, ...], Derived] = {}
_DERIVED_MAX = 64


def derive(copy: bytes, cat: Catalogue, *, check: bool = True) -> Derived:
    """The blank and layout of a firm copy, filled or empty, or ``FirmBlankError``.
    ``check`` (for a fill) also runs the blank check on the derived blank."""
    key = (form_fill.sha256(copy), cat.form, cat.revision, cat.sha256, cat.page_text_sha256, cat.box_keys, check)
    hit = _DERIVED.get(key)
    if hit is None:
        hit = _derive(copy, cat, check)
        if len(_DERIVED) >= _DERIVED_MAX:
            _DERIVED.clear()
        _DERIVED[key] = hit
    return hit


def _derive(copy: bytes, cat: Catalogue, check: bool) -> Derived:
    try:
        blank = clear(copy)
        raw = layout_of(blank, cat)
        fills = fillable(cat)
        lay = parse_layout(
            form_fill.sha256(blank),
            raw,
            roles=ROLES if fills else READ_ROLES,
            optional=OPTIONAL_ROLES,
            keys=cat.box_keys,
            read_only=not fills,
        )
    except (ValueError, LookupError, SpecError) as exc:
        raise FirmBlankError(str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - a copy that does not open is one named refusal
        raise FirmBlankError(f"the copy does not open as a fillable PDF ({type(exc).__name__})") from None
    if check and fillable(cat):
        problems = form_fill.check_blank(blank, _spec_for(cat).with_blank(lay))
        if problems:
            raise FirmBlankError("; ".join(problems))
    return Derived(blank, lay)


def _spec_for(cat: Catalogue) -> Any:
    from . import disc001

    return disc001.spec(cat)


def read_copy(copy: bytes, cat: Catalogue) -> FieldRead:
    """The copy's own boxes and caption fields, read through its derived layout."""
    return read_fields(copy, derive(copy, cat, check=False).layout)


__all__ = ["Derived", "FirmBlankError", "clear", "derive", "layout_of", "printed_boxes", "read_copy", "revision"]
