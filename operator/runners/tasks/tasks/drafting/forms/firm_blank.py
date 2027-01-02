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
* ``remove_margin_marks(blank, cat)``: a text line wholly in a page's top or
  bottom band, touching neither the court's own printed lines nor a field (a
  filing system's header or footer stamp), removed where it is drawn, read
  with every page upright, before the printed check;
* ``extra_images(blank, cat)``: the pages that draw a picture the court's own
  blank does not draw there; ``layout_of`` refuses such a copy
  (``D_extra_image``): a picture stamp is never removed, and never kept;
* ``derive(copy, cat)``: both, from a FILLED copy as well as an empty one,
  on the cleared copy made upright (crop box = media box, rotation 0,
  ``form_fill.upright``): the space the catalogue is built in, so a copy
  Acrobat saved with a crop box or a rotation reads like any other.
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

from document_deliverables.matter_file.papers import pdf as matter_pdf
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


#: A mark in a margin sits at least this far outside the court's own printed text.
MARGIN_CLEAR_PT = 1.0
#: A flattened court caption sits within this many points of the court's own place, on every edge.
CAPTION_PLACE_PT = 2.0
#: A caption's redaction is inset this far, so it never reaches a court line it touches.
CAPTION_INSET_PT = 0.5


def _button_of(r: Any, buttons: tuple[tuple[tuple[float, ...], bool], ...]) -> Any:
    """The court's clear push button whose rectangle holds ``r``'s centre, or None."""
    import pymupdf

    centre = (pymupdf.Rect(r).tl + pymupdf.Rect(r).br) / 2
    return next((pymupdf.Rect(b) for b, clear in buttons if clear and centre in pymupdf.Rect(b)), None)


def _flattened_captions(page: Any, captions: tuple[tuple[str, tuple[float, ...]], ...]) -> list[Any]:
    """The rectangles, inset, of the page's text lines that are the court's own
    widget captions flattened into the page: the same text as a caption the
    court's blank draws through a widget, at that caption's place. Acrobat
    saves a copy so: the court link at the foot of page 1 becomes page text
    (2026-12-14, the firm's 16 acrobat copies). ``page`` is upright with its
    widgets removed."""
    import pymupdf

    out = []
    for t, b in matter_pdf.text_lines(page):
        r = pymupdf.Rect(b)
        text = " ".join(t.split())
        if any(text == ct and all(abs(a - c) <= CAPTION_PLACE_PT for a, c in zip(r, cr)) for ct, cr in captions):
            out.append(r + (CAPTION_INSET_PT, CAPTION_INSET_PT, -CAPTION_INSET_PT, -CAPTION_INSET_PT))
    return out


def _margin_marks(page: Any, court: tuple[tuple[float, ...], ...], fields: list[Any]) -> list[Any]:
    """The rectangles of the page's text lines that lie wholly in its top or
    bottom band (``form_fill.BAND_PT``) and touch neither the court's own
    printed lines there (``court``, each grown by ``MARGIN_CLEAR_PT``) nor any
    field. ``page`` is upright (``form_fill.upright``) with its widgets removed
    (a widget's appearance is not the page's own text); ``fields`` are in the
    same space."""
    import pymupdf

    h = page.rect.height
    keep_off = [pymupdf.Rect(c) + (-MARGIN_CLEAR_PT, -MARGIN_CLEAR_PT, MARGIN_CLEAR_PT, MARGIN_CLEAR_PT) for c in court]
    rects = [pymupdf.Rect(b) for t, b in matter_pdf.text_lines(page) if t.strip()]
    return [
        r
        for r in rects
        if (r.y1 <= form_fill.BAND_PT or r.y0 >= h - form_fill.BAND_PT)
        and not any(r.intersects(c) for c in keep_off)
        and not any(r.intersects(f) for f in fields)
    ]


def remove_margin_marks(blank: bytes, cat: Catalogue) -> bytes:
    """The blank with every mark in a page's top or bottom band removed: a
    filing or document-management header or footer a firm's system stamps on
    its served copy, which can carry the served matter's name or number
    (2026-12-14). A mark is a text line wholly in the band that touches none
    of the court's own printed lines there (the catalogue's
    ``page_band_lines``) and no field. It may share a row with the court's
    text (the court prints "DISC-001" at the top right; a header runs along
    the same top edge).

    Every rectangle is read and redacted in one space: the page upright (crop
    box = media box, rotation 0, ``form_fill.upright``), the space the
    catalogue is built in. A firm's copy may carry a crop box or a rotation
    (Acrobat sets both), and read in its own space a mark sat at other
    coordinates and a redaction landed on the court's text; each page's crop
    box and rotation are put back after.

    The mark's text is removed where it is drawn (a redaction of its own
    rectangle: the court's text, the fields and every picture untouched; a
    picture's removal can reach every other place it is drawn), so it is gone
    from the blank and from every set filled on it. The printed check then
    runs on the cleaned pages and must match the court's form exactly: a mark
    that is not in a band, touches a field or the court's text, or cannot be
    removed cleanly, leaves the copy refused. Unchanged bytes when there is none.

    The court's own button captions flattened into the page (``page_widget_lines``:
    the same text at the same place) are removed the same way, anywhere on the
    page: they are the court's, drawn by a widget on its blank and burned into
    the page by Acrobat; the derived blank carries no button and so no caption."""
    import pymupdf

    if len(cat.page_band_lines) != cat.pages:
        return blank
    with form_fill.open_pdf(blank) as doc:
        if doc.page_count != cat.pages:
            return blank
        boxes = [(page.cropbox, page.rotation) for page in doc]
    upright = form_fill.upright(blank)
    with form_fill.open_pdf(upright) as doc, form_fill.open_pdf(form_fill.printed_only(upright)) as printed:
        found = False
        captions = cat.page_widget_lines if len(cat.page_widget_lines) == cat.pages else ((),) * cat.pages
        buttons = cat.page_push_buttons if len(cat.page_push_buttons) == cat.pages else ((),) * cat.pages
        for page, seen, court, own, pushes in zip(doc, printed, cat.page_band_lines, captions, buttons):
            flat = _flattened_captions(seen, own)
            marks = _margin_marks(seen, court, [w.rect for w in page.widgets()]) + flat
            for r in marks:
                page.add_redact_annot(r, fill=False)
            if marks:
                found = True
                page.apply_redactions(
                    images=pymupdf.PDF_REDACT_IMAGE_NONE,
                    graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                    text=pymupdf.PDF_REDACT_TEXT_REMOVE,
                )
            # A flattened caption's whole button (its background and border too), where the court's page is clear.
            whole = {tuple(b) for b in (_button_of(r, pushes) for r in flat) if b is not None}
            for b in sorted(whole):
                page.add_redact_annot(pymupdf.Rect(b), fill=False)
            if whole:
                page.apply_redactions(
                    images=pymupdf.PDF_REDACT_IMAGE_NONE,
                    graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                    text=pymupdf.PDF_REDACT_TEXT_REMOVE,
                )
        if not found:
            return blank
        for page, (crop, rotation) in zip(doc, boxes):
            page.set_cropbox(crop)
            page.set_rotation(rotation)
        return form_fill.save(doc, no_new_id=True)


def printed_boxes(cat: Catalogue) -> dict[str, tuple[int, list[float]]]:
    """key -> (page, printed box rectangle): the interrogatories, then Sec. 4(a)."""
    out = {i.number: (i.box.page, list(i.box.rect)) for i in cat.interrogatories}
    out.update({k: (b.page, list(b.rect)) for k, b in cat.definition_boxes.items()})
    return out


def marked_boxes(blank: bytes, cat: Catalogue) -> list[str]:
    """The boxes (keys, form order) whose inside shows ink on the blank, every
    field cleared: a mark drawn in the firm copy's page (a pen or Fill & Sign X,
    no field behind it) that no clearing removes, and that every set filled on
    the blank would print on an interrogatory nobody asked. A page that does not
    register is named by every box on it: never assumed empty. The court's own
    empty box reads no ink (``checkbox.MARK_MIN``)."""
    pr = checkbox.pixel_read(checkbox.form_pages(blank), checkbox.geometry(cat), cat)
    geo = checkbox.geometry(cat)
    bad = set(pr.unreadable_pages)
    marked = set(pr.checked(checkbox.MARK_MIN)) | {k for k, b in geo.items() if b.page in bad}
    return [k for k in cat.box_keys if k in marked]


def drawn_in_button_regions(blank: bytes, cat: Catalogue) -> list[int]:
    """The pages (1-based) whose blank, drawn without its widgets, is not blank
    inside a push button the court's page draws nothing under (``page_push_buttons``,
    clear): a flattened button's background or border, or a stamp drawn there,
    that the printed text check cannot see. Anti-aliasing is allowed
    (``form_fill.BLANK_SHARE``)."""
    if len(cat.page_push_buttons) != cat.pages:
        return []
    out = []
    with form_fill.open_pdf(form_fill.upright(blank)) as doc:
        for i, (page, buttons) in enumerate(zip(doc, cat.page_push_buttons)):
            if any(clear and form_fill.non_blank_share(page, b) > form_fill.BLANK_SHARE for b, clear in buttons):
                out.append(i + 1)
    return out


#: Two pictures are the same place within this many points on every edge.
IMAGE_TOLERANCE_PT = 1.0


def extra_images(blank: bytes, cat: Catalogue) -> list[int]:
    """The pages (1-based) that draw a picture the court's own blank does not
    draw at that place: a "received" or "filed" stamp or a scanned logo can
    carry the served matter's details, and a picture is never removed (its
    removal can reach every other place it is drawn), so the copy is refused.
    Every page when the catalogue holds no picture record (refused, never assumed)."""
    found = form_fill.page_images(blank)
    if len(cat.page_images) != cat.pages:
        return list(range(1, len(found) + 1))
    out = []
    for i, rects in enumerate(found):
        court = list(cat.page_images[i]) if i < cat.pages else []
        for r in rects:
            hit = next(
                (c for c in court if all(abs(a - b) <= IMAGE_TOLERANCE_PT for a, b in zip(r, c, strict=True))), None
            )
            if hit is None:
                out.append(i + 1)
                break
            court.remove(hit)
    return out


def layout_of(blank: bytes, cat: Catalogue) -> dict[str, Any]:
    """A firm blank's layout as catalogue data: its printed pages must be the
    form's, page by page, before any field is mapped. Raises ``ValueError``."""
    texts = form_fill.printed_text_sha256(blank)
    differ = [i + 1 for i, (a, b) in enumerate(zip(texts, cat.page_text_sha256)) if a != b]
    if len(texts) != cat.pages or differ:
        raise ValueError(f"the blank's printed pages are not the court form's (pages {differ or 'count'}); refused")
    marked = marked_boxes(blank, cat)
    if marked:
        raise ValueError(f"the blank shows a mark inside a box (D_box_marked:{marked}); refused")
    drawn = drawn_in_button_regions(blank, cat)
    if drawn:
        raise ValueError(
            f"the blank draws something where the court's blank has only a button (D_button_region:{drawn}); refused"
        )
    extra = extra_images(blank, cat)
    if extra:
        raise ValueError(
            f"the blank draws a picture the court form does not draw there (D_extra_image:{extra}); refused"
        )
    with form_fill.open_pdf(blank) as doc, form_fill.open_pdf(form_fill.printed_only(blank)) as labels:
        return blank_layout.layout(doc, "firm", printed_boxes(cat), labels_doc=labels, boxes_only=not fillable(cat))


#: Copies already derived in this process, by what decides the answer (a task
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
        blank = remove_margin_marks(form_fill.upright(clear(copy)), cat)  # one space: crop box = media box, no rotation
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


__all__ = [
    "Derived", "FirmBlankError", "clear", "derive", "extra_images", "layout_of", "printed_boxes", "read_copy",
    "remove_margin_marks", "revision",
]  # fmt: skip
