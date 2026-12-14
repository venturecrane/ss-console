"""The court's own button captions, flattened into a served copy, are the
court's, not an added mark (2026-12-14). Every copy here is the court's own
blank with an invented change; nothing comes from a firm's file.

The court's blank draws a few lines through push buttons rather than in its
page: the court link at the foot of page 1, and Print, Save and Clear on page
8. Acrobat can save a copy with a button's appearance burned into the page, so
the copy prints a line the court's page (widgets removed) does not, and the
exact printed check refused the firm's 16 acrobat copies. A line with the same
text as one of those captions, at its place, is removed like a margin mark;
the exact check stays the gate. The same text elsewhere, or other text at the
caption's place, is refused."""

from __future__ import annotations

from typing import Any

import pymupdf
import pytest

import forms_tool
from jobs.drafting.forms import catalog, disc001, firm_blank, form_gate
from jobs.drafting.forms import form_fill as pf

COURT = forms_tool.build_catalog().SOURCE.read_bytes()
VALUES = {"attorney_name": "Avery Q. Testperson", "case_number": "XX-0000000", "set_number": "ONE"}
BOXES = ("1.1", "4(a)(1)")


def _flatten(page_no: int, caption_of: Any = None, shift: float = 0.0) -> Any:
    """Each push button on the page deleted and its caption printed in the page
    at the button's place (``shift`` points to the left), in a size that fills
    the button's width: what Acrobat's flattening does. ``caption_of`` maps a
    caption to the text printed instead."""

    def flatten(doc: pymupdf.Document) -> None:
        page = doc[page_no]
        for w in [w for w in page.widgets() if w.field_type_string == "Button" and w.button_caption]:
            r, caption = w.rect, w.button_caption
            text = caption_of(caption) if caption_of else caption
            size = r.width / pymupdf.get_text_length(caption, fontname="helv", fontsize=1)
            page.delete_widget(w)
            page.insert_text((r.x0 - shift, r.y1 - 0.2 * size), text, fontsize=size)

    return flatten


def _edit(fn: Any) -> bytes:
    with pymupdf.open(stream=COURT, filetype="pdf") as doc:
        fn(doc)
        return bytes(doc.tobytes())


def _derive(copy: bytes) -> firm_blank.Derived:
    firm_blank._DERIVED.clear()
    return firm_blank.derive(copy, catalog.load(), check=True)


def _text(data: bytes, page_no: int) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return " ".join(doc[page_no].get_text().split())


def test_the_catalogue_holds_the_courts_widget_lines() -> None:
    cat = catalog.load()
    assert [[[t, list(r)] for t, r in page] for page in cat.page_widget_lines] == pf.widget_lines(COURT)
    with pymupdf.open(stream=COURT, filetype="pdf") as doc:
        link = next(w for w in doc[0].widgets() if w.field_type_string == "Button")
        (text, rect), *_ = cat.page_widget_lines[0]
        assert text == link.button_caption and all(abs(a - b) <= 1.5 for a, b in zip(rect, link.rect))


@pytest.mark.parametrize("page_no", [0, 7], ids=["the court link, page 1", "Print and Save, page 8"])
def test_a_flattened_court_caption_at_its_place_is_removed_and_the_copy_derives(page_no: int) -> None:
    copy = _edit(_flatten(page_no))
    with pytest.raises(ValueError, match="printed pages are not the court form's"):  # the falsifier
        firm_blank.layout_of(firm_blank.clear(copy), catalog.load())
    derived = _derive(copy)
    cat = catalog.load()
    for caption, _rect in cat.page_widget_lines[page_no]:
        assert caption not in _text(derived.blank, page_no)
    spec = disc001.spec(cat).with_blank(derived.layout)
    pdf = pf.fill(derived.blank, spec, VALUES, BOXES, no_new_id=True)
    assert form_gate.check(pdf, spec, pf.plan(spec, derived.layout.sha256, VALUES, BOXES)).code == form_gate.OK


def test_a_court_caption_moved_from_its_place_is_refused() -> None:
    copy = _edit(_flatten(0, shift=40.0))
    with pytest.raises(firm_blank.FirmBlankError, match=r"printed pages are not the court form's \(pages \[1\]\)"):
        _derive(copy)


def test_other_text_at_a_court_captions_place_is_refused() -> None:
    copy = _edit(_flatten(0, caption_of=lambda c: "zqx.invented.example"))
    with pytest.raises(firm_blank.FirmBlankError, match=r"printed pages are not the court form's \(pages \[1\]\)"):
        _derive(copy)
