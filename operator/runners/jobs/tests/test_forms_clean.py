"""A filled form keeps only the form: the allowlist's own falsifier (2026-12-14).

One firm copy is built carrying one of every kind of extra a served PDF can
hold: a script on a field's parent node, a link to a web address, a link that
runs a script, a stamp, a free-text note, a file attachment, an embedded file,
a document open action, a calculation order, NeedAppearances true, plus the
court's own push buttons. The copy is shown to carry each of them; the filled
form is then walked object by object and carries none. Every value is invented."""

from __future__ import annotations

import re
from typing import Any

import pymupdf
import pytest

import forms_tool
from jobs.drafting.forms import catalog, disc001, firm_blank, form_clean, form_gate
from jobs.drafting.forms import form_fill as pf

COURT = forms_tool.build_catalog().SOURCE.read_bytes()
MARK = "ZQXINVENTEDMARK"
JS = f"<</S/JavaScript/JS(event.value='{MARK}';)>>"
VALUES = {
    "attorney_name": "Avery Q. Testperson", "bar_number": "000000", "firm_name": "Example Firm LLP",
    "street": "100 Invented Way", "city": "Exampleton", "state": "CA", "zip": "90000",
    "telephone": "(555) 010-0000", "attorney_for": "Plaintiff Robin Sample", "county": "EXAMPLE",
    "short_title": "SAMPLE v. PLACEHOLDER CO.", "case_number": "XX-0000000",
    "asking_party": "Plaintiff Robin Sample", "answering_party": "Defendant Placeholder Co.", "set_number": "ONE",
}  # fmt: skip
BOXES = ("1.1", "3.1", "4(a)(1)")
EXTRA_SUBTYPES = ("Link", "Stamp", "FreeText", "FileAttachment", "Popup")


def _every_extra(data: bytes) -> bytes:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[0]
        for w in page.widgets():
            if w.field_type_string == "Text":
                w.field_value = "Old Matter Value"
                w.update()
        text = next(w for w in page.widgets() if w.field_type_string == "Text")
        kind, parent = doc.xref_get_key(text.xref, "Parent")
        assert kind == "xref"
        doc.xref_set_key(int(parent.split()[0]), "AA", f"<</C {JS}/F {JS}>>")  # parent-node calculate and format
        page.insert_link(
            {
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(300, 740, 580, 770),
                "uri": f"https://example.invalid/{MARK}",
            }
        )
        page.insert_link(
            {"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(300, 700, 580, 730), "uri": "https://example.invalid/x"}
        )
        js_link = max(link["xref"] for link in doc.reload_page(page).get_links())
        doc.xref_set_key(js_link, "A", JS)
        page = doc[0]
        page.add_stamp_annot(pymupdf.Rect(300, 600, 500, 650))
        page.add_freetext_annot(pymupdf.Rect(300, 650, 580, 690), MARK)
        page.add_file_annot(pymupdf.Point(50, 50), MARK.encode(), "attached.txt")
        doc.embfile_add("embedded.txt", MARK.encode())
        cat = doc.pdf_catalog()
        doc.xref_set_key(cat, "OpenAction", JS)
        acro = form_clean.acroform(doc)
        assert acro is not None
        doc.xref_set_key(acro, "CO", f"[{text.xref} 0 R]")
        doc.xref_set_key(acro, "NeedAppearances", "true")
        return bytes(doc.tobytes())


def _findings(pdf: bytes) -> list[str]:
    """Every extra kind left in ``pdf``, found by walking every object."""
    out: list[str] = []
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        widgets = {w.xref for p in doc for w in p.widgets()}
        for x in range(1, doc.xref_length()):
            text = doc.xref_object(x, compressed=True)
            for key in ("AA", "JS", "OpenAction", "EmbeddedFiles", "CO", "XFA", "URI", "EF", "FS"):
                if re.search(rf"/{key}(?![A-Za-z])", text):
                    out.append(f"/{key} in object {x}")
            if re.search(r"/A\s*<<[^>]*/S\s*/", text) or re.search(r"/JavaScript(?![A-Za-z])", text):
                out.append(f"an action in object {x}")
            for sub in EXTRA_SUBTYPES:
                if re.search(rf"/Subtype\s*/{sub}(?![A-Za-z])", text):
                    out.append(f"a {sub} in object {x}")
            if MARK in text or (doc.xref_is_stream(x) and MARK.encode() in (doc.xref_stream(x) or b"")):
                out.append(f"the old text in object {x}")
        for page in doc:
            kind, annots = doc.xref_get_key(page.xref, "Annots")
            refs = [int(r) for r in re.findall(r"(\d+)\s+0\s+R", annots)] if kind == "array" else []
            out += [f"page {page.number + 1}: annotation {r} is not a widget" for r in refs if r not in widgets]
            out += [f"page {page.number + 1}: a link" for _ in page.get_links()]
        acro = form_clean.acroform(doc)
        if acro is not None and doc.xref_get_key(acro, "NeedAppearances")[1] != "false":
            out.append("NeedAppearances is not false")
        if doc.embfile_count():
            out.append("an embedded file")
    return out


def _fill(copy: bytes) -> tuple[bytes, Any, Any]:
    cat = catalog.load()
    firm_blank._DERIVED.clear()
    derived = firm_blank.derive(copy, cat, check=True)
    spec = disc001.spec(cat).with_blank(derived.layout)
    planned = pf.plan(spec, derived.layout.sha256, VALUES, BOXES)
    return pf.fill(derived.blank, spec, VALUES, BOXES, no_new_id=True), spec, planned


@pytest.fixture(scope="module")
def loaded() -> bytes:
    return _every_extra(COURT)


def test_the_copy_carries_every_extra_kind(loaded: bytes) -> None:
    """The falsifier: the instrument finds each kind on the copy."""
    found = " ".join(_findings(loaded))
    for kind in ("/AA", "/JS", "/OpenAction", "/EmbeddedFiles", "/CO", "/XFA", "/URI", "a Link", "a Stamp",
                 "a FreeText", "a FileAttachment", "the old text", "NeedAppearances", "an embedded file"):  # fmt: skip
        assert kind in found, kind


def test_the_filled_form_carries_none_of_them(loaded: bytes) -> None:
    pdf, spec, planned = _fill(loaded)
    assert _findings(pdf) == []
    assert form_gate.check(pdf, spec, planned).code == form_gate.OK


def test_the_filled_form_keeps_only_the_layouts_widgets_and_their_field_tree(loaded: bytes) -> None:
    pdf, spec, planned = _fill(loaded)
    lay = spec.layout(planned.blank_sha256)
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        found = [(p.number, w.field_name) for p in doc for w in p.widgets()]
        acro = form_clean.acroform(doc)
        assert acro is not None
        fields = form_clean.parse(doc.xref_get_key(acro, "Fields")[1])
    want = {(f.page, f.name) for f in lay.fields.values()} | {(b.page, b.name) for b in lay.boxes.values()}
    assert sorted(found) == sorted(want)
    assert fields  # the tree still leads to the form's fields


def test_the_court_2024_blank_fills_and_reads_back_exactly() -> None:
    cat = catalog.load()
    spec = disc001.spec(cat)
    planned = pf.plan(spec, cat.sha256, VALUES, BOXES)
    pdf = pf.fill(COURT, spec, VALUES, BOXES, no_new_id=True)
    assert form_gate.check(pdf, spec, planned).code == form_gate.OK
    read = form_gate.read_fields(pdf, spec.layout(cat.sha256))
    assert read.on == frozenset(BOXES)
    assert {k: v for k, v in read.values.items() if v} == VALUES and read.stray == ()
    assert _findings(pdf) == []
    assert pdf == pf.fill(COURT, spec, VALUES, BOXES, no_new_id=True)  # the same bytes every run


@pytest.mark.parametrize(
    "text",
    [
        "<</A <</S/JavaScript/JS(1)>> /K [<</AA <</O 3 0 R>>>> 4 0 R] /T (a \\) (b) c) /H <FEFF00>>>",
        "[<</JS (x)>> /Name#20x 1.5 true null [1 2 0 R]]",
    ],
)
def test_the_object_reader_writes_back_what_it_read_and_cleans_at_any_depth(text: str) -> None:
    v = form_clean.parse(text)
    assert form_clean.parse(form_clean.dump(v)) == v
    cleaned = form_clean.dump(form_clean._clean(v, lambda _x: None))
    assert "/JS" not in cleaned and "/AA" not in cleaned
    if isinstance(v, dict):
        assert v["T"] == "(a \\) (b) c)" and v["H"] == "<FEFF00>"


def test_a_structure_elements_attributes_are_not_an_action() -> None:
    attrs = form_clean.parse("<</S /P /A <</O /Layout /Placement /Block>>>>")
    assert form_clean._clean(attrs, lambda _x: None) == attrs
