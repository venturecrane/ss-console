"""A filled form keeps only the form: the allowlist's own falsifier (2026-12-14).

One firm copy is built carrying one of every kind of extra a served PDF can
hold: a script on a field's parent node, a link to a web address, a link that
runs a script, a stamp, a free-text note, a file attachment, an embedded file,
a document open action, a calculation order, NeedAppearances true, the court's
own push buttons; and old-matter text in a bookmark title, named destinations,
page labels, a page's attached file, thumbnail and private data, an undrawn
picture in the page's resources, a kept widget's pressed and rollover looks,
a field's default, rich-text value and tooltip, a font in the form's
resources, and the document's properties and XMP. The copy is shown to carry
each of them; the filled form is then walked object by object and carries
none. Text in a hidden layer is refused at derive. Every value is invented."""

from __future__ import annotations

import dataclasses
import re
from typing import Any

import pymupdf
import pytest

import forms_tool
from tasks.drafting.forms import catalog, disc001, firm_blank, form_clean, form_gate, form_keep
from tasks.drafting.forms import form_fill as pf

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
KEYS_NEVER_KEPT = (
    "AA", "JS", "OpenAction", "EmbeddedFiles", "CO", "XFA", "URI", "EF", "FS", "DV", "RV", "TU", "Thumb",
    "PieceInfo", "AF", "Outlines", "PageLabels", "Dests", "Perms",
)  # fmt: skip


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
        _old_text_everywhere(doc, page, text.xref, acro)
        return bytes(doc.tobytes())


def _stream(doc: pymupdf.Document, data: bytes, keys: str = "") -> int:
    x = doc.get_new_xref()
    doc.update_object(x, f"<<{keys}>>")
    doc.update_stream(x, data, new=True)
    return x


def _old_text_everywhere(doc: pymupdf.Document, page: pymupdf.Page, field: int, acro: int) -> None:
    """Old-matter text in every place a served copy can hold it that is not a
    widget, an annotation or an action."""
    doc.xref_set_key(field, "RV", f"(<body><p>{MARK}</p></body>)")
    doc.xref_set_key(field, "DV", f"({MARK} default)")
    doc.xref_set_key(field, "TU", f"({MARK} tooltip)")
    look = _stream(doc, f"BT /Helv 9 Tf 2 2 Td ({MARK}) Tj ET".encode(), "/Type/XObject/Subtype/Form/BBox[0 0 200 20]")
    doc.xref_set_key(field, "AP/D", f"{look} 0 R")
    doc.xref_set_key(field, "AP/R", f"{look} 0 R")
    doc.set_toc([[1, f"{MARK} Old Client v. Other Co.", 1]])
    dests = doc.get_new_xref()
    doc.update_object(dests, f"<</Names[({MARK} dest)[{page.xref} 0 R/Fit]]>>")
    kind, names = doc.xref_get_key(doc.pdf_catalog(), "Names")
    if kind == "xref":
        doc.xref_set_key(int(names.split()[0]), "Dests", f"{dests} 0 R")
    else:
        doc.xref_set_key(doc.pdf_catalog(), "Names", f"<</Dests {dests} 0 R>>")
    doc.xref_set_key(doc.pdf_catalog(), "PageLabels", f"<</Nums[0<</P({MARK} )/S/D>>]>>")
    attached = _stream(doc, MARK.encode(), "/Type/EmbeddedFile")
    spec = doc.get_new_xref()
    doc.update_object(spec, f"<</Type/Filespec/F(old.txt)/UF(old.txt)/EF<</F {attached} 0 R>>/AFRelationship/Data>>")
    doc.xref_set_key(page.xref, "AF", f"[{spec} 0 R]")
    thumb = _stream(doc, MARK.encode(), "/Width 1/Height 1")
    doc.xref_set_key(page.xref, "Thumb", f"{thumb} 0 R")
    doc.xref_set_key(page.xref, "PieceInfo", f"<</Old<</Private({MARK})/LastModified(D:2020)>>>>")
    unused = _stream(
        doc, f"BT /Helv 9 Tf 10 10 Td ({MARK}) Tj ET".encode(), "/Type/XObject/Subtype/Form/BBox[0 0 200 50]"
    )
    kind, res = doc.xref_get_key(page.xref, "Resources")
    holder, path = (int(res.split()[0]), "XObject") if kind == "xref" else (page.xref, "Resources/XObject")
    if doc.xref_get_key(holder, path)[0] == "dict":
        doc.xref_set_key(holder, f"{path}/OldX", f"{unused} 0 R")
    else:
        doc.xref_set_key(holder, path, f"<</OldX {unused} 0 R>>")
    proc = _stream(doc, f"% {MARK}\n0 0 d0".encode())
    font = doc.get_new_xref()
    doc.update_object(
        font,
        f"<</Type/Font/Subtype/Type3/FontBBox[0 0 1 1]/FontMatrix[1 0 0 1 0 0]/CharProcs<</a {proc} 0 R>>"
        "/Encoding<</Differences[97/a]>>/FirstChar 97/LastChar 97/Widths[1]>>",
    )
    doc.xref_set_key(acro, "DR/Font/OldF", f"{font} 0 R")
    doc.set_metadata({"title": f"{MARK} Old v. Other"})
    doc.set_xml_metadata(f"<x:xmpmeta xmlns:x='adobe:ns:meta/'><r>{MARK}</r></x:xmpmeta>")
    kind, info = doc.xref_get_key(-1, "Info")
    if kind == "xref":
        doc.xref_set_key(int(info.split()[0]), "OldCase", f"({MARK})")


def _findings(pdf: bytes) -> list[str]:
    """Every extra kind left in ``pdf``, found by walking every object."""
    out: list[str] = []
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        widgets = {w.xref for p in doc for w in p.widgets()}
        for x in range(1, doc.xref_length()):
            text = doc.xref_object(x, compressed=True)
            for key in KEYS_NEVER_KEPT:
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
        out += _looks_and_properties(doc)
    return out


def _looks_and_properties(doc: pymupdf.Document) -> list[str]:
    out: list[str] = []
    for page in doc:
        for w in page.widgets():
            kind, ap = doc.xref_get_key(w.xref, "AP")
            keys = set(form_clean.parse(ap)) if kind == "dict" else set()
            if keys - {"N"}:
                out.append(f"an AP state other than /N on {w.xref}")
        drawn = set(re.findall(r"/([^\s/\[\]()<>{}%]+)\s+Do\b", page.read_contents().decode("latin-1")))
        kind, xobjects = doc.xref_get_key(page.xref, "Resources/XObject")
        if kind == "dict":
            out += [f"page {page.number + 1}: undrawn {n}" for n in form_clean.parse(xobjects) if n not in drawn]
    if doc.xref_get_key(-1, "Info")[0] != "null":
        out.append("document information")
    if (doc.get_xml_metadata() or "").strip():
        out.append("XMP")
    return out


def _fill(copy: bytes) -> tuple[bytes, Any, Any]:
    cat = catalog.load()
    firm_blank._DERIVED.clear()
    derived = firm_blank.derive(copy, cat, check=True)
    spec = disc001.spec(cat).with_blank(derived.layout)
    planned = pf.plan(spec, derived.layout.sha256, VALUES, BOXES)
    return pf.fill(derived.blank, spec, VALUES, BOXES, no_new_id=True), spec, planned


def _fill_past_derive(copy: bytes) -> tuple[bytes, Any, Any]:
    """Fill a copy that derive refuses for its pictures (``D_extra_image``, or
    ``D_button_region`` where one sits in a court button's place), to
    test what the fill keeps of pictures on its own: the copy cleared as derive
    clears it, on the layout derived from the court's own blank (the same field
    names), so only the pictures differ."""
    cat = catalog.load()
    firm_blank._DERIVED.clear()
    with pytest.raises(firm_blank.FirmBlankError, match="D_extra_image|D_button_region"):
        firm_blank.derive(copy, cat, check=True)
    blank = firm_blank.clear(copy)
    lay = dataclasses.replace(firm_blank.derive(COURT, cat, check=True).layout, sha256=pf.sha256(blank))
    spec = disc001.spec(cat).with_blank(lay)
    planned = pf.plan(spec, lay.sha256, VALUES, BOXES)
    return pf.fill(blank, spec, VALUES, BOXES, no_new_id=True), spec, planned


@pytest.fixture(scope="module")
def loaded() -> bytes:
    return _every_extra(COURT)


def test_the_copy_carries_every_extra_kind(loaded: bytes) -> None:
    """The falsifier: the instrument finds each kind on the copy."""
    found = " ".join(_findings(loaded))
    kinds = [f"/{k} in" for k in KEYS_NEVER_KEPT if k not in ("Perms", "EF", "FS")]
    kinds += ["a Link", "a Stamp", "a FreeText", "a FileAttachment", "the old text", "NeedAppearances"]
    kinds += ["an embedded file", "an AP state other than /N", "undrawn OldX", "document information", "XMP"]
    for kind in kinds:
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


def test_text_in_a_hidden_layer_is_refused_at_derive() -> None:
    """Text in an optional-content layer that is off is still in the file: it
    counts as printed, so a copy carrying it is not the court's printed form."""
    with pymupdf.open(stream=COURT, filetype="pdf") as doc:
        # In the page's body: hidden text in a margin is removed like any margin mark (firm_blank.remove_margin_marks).
        doc[0].insert_text((50, 400), f"{MARK} hidden", fontsize=6, oc=doc.add_ocg("Old", on=False))
        hidden = bytes(doc.tobytes())
    firm_blank._DERIVED.clear()
    with pytest.raises(firm_blank.FirmBlankError, match=r"printed pages are not the court form's \(pages \[1\]\)"):
        firm_blank.derive(hidden, catalog.load(), check=True)


# -- shared resources and what the pages draw ----------------------------------------


def _png() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
    pix.set_rect(pix.irect, (20, 40, 160))
    return pix.tobytes("png")


def _shared_images(data: bytes) -> bytes:
    """Pages 1 and 8 each draw their own picture through ONE shared XObject dictionary."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        shared = doc.get_new_xref()
        doc.update_object(shared, "<<>>")
        for i in (0, 7):
            page = doc[i]
            xref = page.insert_image(pymupdf.Rect(500, 20, 530, 50), stream=_png())
            name = next(im[7] for im in page.get_images(full=True) if im[0] == xref)
            doc.xref_set_key(shared, f"{name}p{i}", f"{xref} 0 R")
            for cx in page.get_contents():
                body = doc.xref_stream(cx) or b""
                if f"/{name} Do".encode() in body:
                    doc.update_stream(cx, body.replace(f"/{name} Do".encode(), f"/{name}p{i} Do".encode()))
            doc.xref_set_key(page.xref, "Resources/XObject", f"{shared} 0 R")
        return bytes(doc.tobytes())


def _drawn_through_forms(data: bytes) -> bytes:
    """Pages 2 and 3 drawn through form XObjects listed in one shared dictionary."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        shared = doc.get_new_xref()
        doc.update_object(shared, "<<>>")
        for i in (1, 2):
            page = doc[i]
            _kind, res = doc.xref_get_key(page.xref, "Resources")
            form = doc.get_new_xref()
            doc.update_object(form, "<<>>")
            doc.update_stream(form, page.read_contents())
            r = page.rect
            for key, value in (("Type", "/XObject"), ("Subtype", "/Form"), ("BBox", f"[{r.x0} {r.y0} {r.x1} {r.y1}]")):
                doc.xref_set_key(form, key, value)
            doc.xref_set_key(form, "Resources", res)
            doc.xref_set_key(shared, f"Fm{i}", f"{form} 0 R")
            doc.xref_set_key(page.xref, "Resources/XObject", f"{shared} 0 R")
            content = doc.get_new_xref()
            doc.update_object(content, "<<>>")
            doc.update_stream(content, f"q /Fm{i} Do Q".encode())
            doc.xref_set_key(page.xref, "Contents", f"{content} 0 R")
        return bytes(doc.tobytes())


def test_a_dictionary_two_pages_share_keeps_what_both_draw() -> None:
    copy = _shared_images(COURT)
    with pymupdf.open(stream=copy, filetype="pdf") as doc:
        assert all(doc[i].get_image_info() for i in (0, 7))  # the falsifier: both pages draw a picture
    pdf, spec, planned = _fill_past_derive(copy)
    assert form_gate.check(pdf, spec, planned).code == form_gate.OK
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        assert all(doc[i].get_image_info() for i in (0, 7))
    assert form_keep.unresolved_draws(pdf) == []


def test_pages_drawn_through_shared_form_objects_fill_and_print_the_same() -> None:
    plain, _, _ = _fill(COURT)
    pdf, spec, planned = _fill(_drawn_through_forms(COURT))
    assert form_gate.check(pdf, spec, planned).code == form_gate.OK
    assert form_keep.unresolved_draws(pdf) == []
    with pymupdf.open(stream=plain, filetype="pdf") as a, pymupdf.open(stream=pdf, filetype="pdf") as b:
        for i in (1, 2):
            assert sorted(a[i].get_text().split()) == sorted(b[i].get_text().split())


def test_a_page_that_draws_what_the_file_does_not_carry_is_refused() -> None:
    with pymupdf.open(stream=COURT, filetype="pdf") as doc:
        page = doc[3]
        content = doc.get_new_xref()
        doc.update_object(content, "<<>>")
        doc.update_stream(content, b"q /Missing Do Q")
        kind, contents = doc.xref_get_key(page.xref, "Contents")
        refs = contents if kind == "array" else f"[{contents}]"
        doc.xref_set_key(page.xref, "Contents", refs[:-1] + f" {content} 0 R]")
        dangling = bytes(doc.tobytes())
    assert form_keep.unresolved_draws(dangling) == ["page 4 draws /Missing, which the file does not carry"]
    cat = catalog.load()
    firm_blank._DERIVED.clear()
    derived = firm_blank.derive(dangling, cat, check=True)
    with pytest.raises(pf.FillError, match="page 4 draws /Missing"):
        pf.fill(derived.blank, disc001.spec(cat).with_blank(derived.layout), VALUES, BOXES, no_new_id=True)


def _colour(pdf: bytes, i: int) -> tuple[int, ...]:
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        pm = doc[i].get_pixmap(clip=pymupdf.Rect(505, 745, 525, 765), dpi=72, annots=False)
        return tuple(pm.pixel(pm.width // 2, pm.height // 2))


def _one_form_two_pages(data: bytes) -> bytes:
    """One form XObject with no resources of its own, drawn from pages 1 and 8,
    each page mapping the name it draws (/ImA) to a picture of its own colour."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        form = doc.get_new_xref()
        doc.update_object(form, "<</Type/XObject/Subtype/Form/BBox[0 0 30 30]>>")
        doc.update_stream(form, b"q 30 0 0 30 0 0 cm /ImA Do Q")
        for i, colour in ((0, BLUE), (7, RED)):
            page = doc[i]
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
            pix.set_rect(pix.irect, colour)
            image = page.insert_image(pymupdf.Rect(0, 0, 1, 1), stream=pix.tobytes("png"))
            kind, res = doc.xref_get_key(page.xref, "Resources")
            holder, path = (page.xref, "Resources/XObject") if kind == "dict" else (int(res.split()[0]), "XObject")
            doc.xref_set_key(holder, f"{path}/ImA", f"{image} 0 R")
            doc.xref_set_key(holder, f"{path}/F", f"{form} 0 R")
            draw = doc.get_new_xref()
            doc.update_object(draw, "<<>>")
            doc.update_stream(draw, b"q 1 0 0 1 500 20 cm /F Do Q")
            refs = " ".join(f"{c} 0 R" for c in page.get_contents())
            doc.xref_set_key(page.xref, "Contents", f"[{refs} {draw} 0 R]")
        return bytes(doc.tobytes())


BLUE, RED = (20, 40, 160), (160, 40, 20)


def test_a_form_without_resources_drawn_from_two_pages_keeps_each_pages_picture() -> None:
    copy = _one_form_two_pages(COURT)
    assert (_colour(copy, 0), _colour(copy, 7)) == (BLUE, RED)  # the falsifier: each page shows its own
    pdf, spec, planned = _fill_past_derive(copy)
    assert form_gate.check(pdf, spec, planned).code == form_gate.OK
    assert (_colour(pdf, 0), _colour(pdf, 7)) == (BLUE, RED)
    assert form_keep.unresolved_draws(pdf) == [] and form_keep.render_misses(pdf) == []


def test_the_render_check_refuses_what_the_walk_misses(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fault in the walk cannot hide itself: with the walk's own check blind,
    MuPDF drawing the pages still finds the missing picture."""
    with pymupdf.open(stream=COURT, filetype="pdf") as doc:
        page = doc[3]
        content = doc.get_new_xref()
        doc.update_object(content, "<<>>")
        doc.update_stream(content, b"q /Missing Do Q")
        kind, contents = doc.xref_get_key(page.xref, "Contents")
        refs = contents if kind == "array" else f"[{contents}]"
        doc.xref_set_key(page.xref, "Contents", refs[:-1] + f" {content} 0 R]")
        dangling = bytes(doc.tobytes())
    assert form_keep.render_misses(dangling) == ["page 4: syntax error: cannot find XObject resource 'Missing'"]
    assert form_keep.render_misses(COURT) == []
    monkeypatch.setattr(form_keep, "unresolved_draws", lambda _pdf: [])
    cat = catalog.load()
    firm_blank._DERIVED.clear()
    derived = firm_blank.derive(dangling, cat, check=True)
    with pytest.raises(pf.FillError, match="page 4: .*cannot find XObject resource 'Missing'"):
        pf.fill(derived.blank, disc001.spec(cat).with_blank(derived.layout), VALUES, BOXES, no_new_id=True)
