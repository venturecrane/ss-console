"""What a PDF holds and does not show is found, whoever hid it and however; an ordinary paper has nothing. Every value is
invented (pdf_shapes.py)."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import numpy as np
import pdf_shapes as made
import pymupdf
import pytest
from pdf_shapes import PLACE, SECRET, bar, drawn, saved, scanned, struck, typed
from PIL import Image, ImageDraw
from tasks.matter import shown


def kinds(data: bytes) -> set[str]:
    return {k for found in shown.held(data)["pages"].values() for k in found}


def turned(doc: Any, by: int = 90) -> Any:
    doc[-1].set_rotation(by)
    return doc


def tiled(overlap: int = 0) -> Any:
    """A scan kept in strips, as some scanners do."""
    im, doc = made.picture(), pymupdf.open()
    page = doc.new_page(width=612, height=792)
    for y in range(0, 2200, 275):
        end = min(y + 275 + overlap, 2200)
        strip = im.crop((0, y, 1700, end))
        page.insert_image((0, y / made.DOTS, 612, end / made.DOTS), stream=made.packed(strip))
    return doc


def layered() -> Any:
    """A scan kept as a pale ground, which holds a ghost of its letters, and ink laid over it through a soft mask."""
    dark = np.asarray(made.picture()) < 128
    ground = Image.fromarray(np.where(dark, 200, 240).astype(np.uint8)).resize((425, 550))
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(page.rect, stream=made.packed(ground))
    ink, mask = Image.new("RGB", (1700, 2200), (20, 20, 60)), Image.fromarray(dark.astype(np.uint8) * 255)
    page.insert_image(page.rect, stream=made.packed(ink, "PNG"), mask=made.packed(mask, "PNG"))
    return doc


def wrapped() -> Any:
    """A page drawn whole as one form, as a merge or a fax service leaves it."""
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.show_pdf_page(page.rect, scanned(), 0)
    return doc


SCANS: dict[str, Callable[[], Any]] = {
    "scan": lambda: scanned(ocr=""),
    "scan with its words": scanned,
    "turned": lambda: turned(scanned(ocr="")),
    "upside down with its words": lambda: turned(scanned(), 180),
    "one bit": lambda: scanned(made.picture(mode="1"), "PNG", ocr=""),
    "colour": lambda: scanned(made.picture(mode="RGB"), ocr=""),
    "strips": tiled,
    "strips that overlap": lambda: tiled(6),
    "soft mask": layered,
    "wrapped in a form": wrapped,
}
COVERS: dict[str, Callable[[Any], object]] = {
    "black bar": bar,
    "white box": lambda p: bar(p, colour=1),
    "bar with a word on it": lambda p: bar(p, label="REDACTED"),
    "white box with a word on it": lambda p: bar(p, colour=1, label="REDACTED"),
    "filled annotation": made.annotated,
    "pasted picture": made.patch,
    "pasted picture with a word on it": lambda p: made.patch(p, "REDACTED"),
    "all but the last digits": lambda p: bar(p, PLACE + (0, 0, -45, 0)),
    "through the middle": lambda p: p.draw_rect((95, 146, 200, 152), color=(0, 0, 0), fill=(0, 0, 0)),
}


def at(page: Any, box: Any) -> Any:
    """``box`` of the page as shown, in the page's own coordinates."""
    return (pymupdf.Rect(box) * page.derotation_matrix).normalize()


@pytest.mark.parametrize("cover", COVERS)
@pytest.mark.parametrize("scan", SCANS)
def test_a_cover_over_a_picture_is_found_whatever_the_picture_and_the_cover(scan: str, cover: str) -> None:
    data = drawn(SCANS[scan](), COVERS[cover])
    assert "picture" in kinds(data)


@pytest.mark.parametrize("cover", COVERS)
def test_a_cover_over_words_is_found_and_where_it_is(cover: str) -> None:
    got = shown.held(drawn(typed(3), COVERS[cover]))["pages"]
    assert list(got) == [3] and set(got[3]) == {"words"}
    x0, y0, x1, y1 = got[3]["words"][0]
    assert abs(y0 * 792 - PLACE.y0) < 8 and abs(x0 * 612 - PLACE.x0) < 15 and x1 > x0 and y1 > y0


@pytest.mark.parametrize("share", [0.4, 0.5, 0.6])
@pytest.mark.parametrize("ocr", ["", SECRET], ids=["", "with its words"])
def test_the_fault_a_strip_too_narrow_under_a_bar_that_looks_right(share: float, ocr: str) -> None:
    """2026-12-31: the page looked right, and the picture kept the tops and bottoms of the digits."""
    data = drawn(scanned(struck(made.picture(), share), ocr=ocr), bar)
    assert "picture" in kinds(data)


@pytest.mark.parametrize("ink", [217, 230], ids=["15% of black", "10% of black"])
@pytest.mark.parametrize("colour", [0, 1], ids=["black bar", "white box"])
def test_faint_ink_left_under_a_cover_is_found(ink: int, colour: int) -> None:
    data = drawn(scanned(made.picture(ink=ink), ocr=""), lambda p: bar(p, colour=colour))
    assert "picture" in kinds(data)


def test_a_picture_painted_properly_passes_and_its_words_left_behind_do_not() -> None:
    assert kinds(saved(scanned(struck(made.picture()), ocr=""))) == set()
    assert kinds(drawn(scanned(struck(made.picture()), ocr=""), bar)) == set(), "the bar it is under hides nothing"
    assert kinds(saved(scanned(struck(made.picture())))) == {"words"}
    assert kinds(drawn(scanned(struck(made.picture())), lambda p: bar(p, label="REDACTED"))) == {"words"}


def _twice(page: Any) -> None:
    for x in (72, 72.3):
        page.insert_text((x, 600), "A HEADING MADE BOLD", fontsize=14)


def _stamped_and_read(page: Any) -> None:
    page.insert_text((300, 700), "EX 0001234", fontsize=12)
    page.insert_text((300, 700), "EX 0OO1234", fontsize=12, render_mode=3)


def _sticker(page: Any) -> None:
    page.draw_rect((400, 700, 520, 760), color=(0, 0, 0), fill=(1, 1, 0))
    page.insert_text((410, 730), "EXHIBIT A-1", fontsize=14)


def _signature(page: Any) -> None:
    im = Image.new("RGBA", (400, 120), (200, 190, 180, 0))
    ImageDraw.Draw(im).text((10, 10), "Pat Example", font=made.font(60), fill=(0, 0, 90, 255))
    page.insert_image((100, 600, 260, 650), stream=made.packed(im, "PNG"))


def _photograph(page: Any) -> None:
    dots = np.random.default_rng(2).normal(128, 40, (300, 500)).clip(0, 255).astype(np.uint8)
    page.insert_image((72, 560, 400, 760), stream=made.packed(Image.fromarray(dots).convert("RGB")))
    page.insert_text((90, 700), "A caption written on it", fontsize=16, color=(1, 1, 1))


@pytest.mark.parametrize("scan", [*SCANS, "typed", "typed and turned"])
def test_an_ordinary_page_has_nothing(scan: str) -> None:
    more = {"typed": lambda: typed(2), "typed and turned": lambda: turned(typed(2))}
    got = shown.held(saved((SCANS | more)[scan]()))
    assert got["pages"] == {} and got["left"] == {}


@pytest.mark.parametrize(
    "do",
    [
        _twice,
        _stamped_and_read,
        _sticker,
        _signature,
        _photograph,
        lambda p: p.add_highlight_annot(PLACE),
        lambda p: p.add_strikeout_annot(PLACE),
        lambda p: p.draw_rect(PLACE, color=(0.8,) * 3, fill=(0.8,) * 3, overlay=False),
        lambda p: p.insert_text((100, 400), "DRAFT", fontsize=90, color=(0.7,) * 3, fill_opacity=0.4),
        lambda p: p.insert_text((400, 150), "EX 000001", fontsize=10),
        lambda p: p.insert_text((72, 720), "pale words", fontsize=9, color=(0.9,) * 3),
    ],
)
@pytest.mark.parametrize("on", [scanned, typed])
def test_what_is_ordinarily_put_on_a_page_is_no_cover(on: Callable[[], Any], do: Callable[[Any], object]) -> None:
    assert kinds(drawn(on(), do)) == set()


@pytest.mark.parametrize("filled", [True, False])
def test_a_court_forms_hint_under_its_field_is_no_cover(filled: bool) -> None:
    assert kinds(saved(made.form(filled))) == {"field"}


def test_a_dark_field_over_words_is_a_cover() -> None:
    def cover(page: Any) -> None:
        w = pymupdf.Widget()
        w.field_name, w.field_type, w.rect = "x", pymupdf.PDF_WIDGET_TYPE_TEXT, PLACE + (-2, -2, 2, 2)
        w.fill_color = (0, 0, 0)
        page.add_widget(w)

    assert kinds(drawn(typed(), cover)) == {"words"}


def _cropped(page: Any) -> None:
    page.insert_image((100, 600, 260, 650), stream=made.packed(made.picture().crop((0, 300, 1200, 700))))
    x = page.get_contents()[-1]
    page.parent.update_stream(x, page.parent.xref_stream(x).replace(b"q\n", b"q\n100 142 80 50 re W n\n", 1))


def _layer(page: Any) -> None:
    page.insert_text((300, 150), "Words in a layer", oc=page.parent.add_ocg("L", on=False))


@pytest.mark.parametrize(
    ("on", "do", "kind"),
    [
        (typed, _cropped, "cropped"),
        (typed, _layer, "layer"),
        (typed, lambda p: p.add_text_annot((300, 300), SECRET), "note"),
        (scanned, lambda p: p.set_cropbox((0, 300, 612, 792)), "outside"),
        (typed, lambda p: p.insert_text((72, 700), "tiny words", fontsize=0.5), "tiny"),
    ],
)
def test_what_lies_beside_a_page_is_listed_and_is_no_cover(on: Any, do: Any, kind: str) -> None:
    assert kinds(drawn(on(), do)) == {kind}


# -- the file ---------------------------------------------------------------------------------------------------------


def _removed(how: Callable[[Any], object], **save: Any) -> bytes:
    doc = typed(1)
    doc.insert_pdf(typed(2, "nothing"))
    how(doc)
    return saved(doc, **{"garbage": 0, "deflate": False} | save)


@pytest.mark.parametrize("how", [lambda d: d.delete_page(0), lambda d: d.select([1, 2])])
def test_a_page_taken_out_and_still_in_the_file_is_found(how: Callable[[Any], object]) -> None:
    data = _removed(how)
    assert SECRET.encode().hex().encode() in data.lower() or SECRET.encode() in data
    assert shown.held(data)["left"]["loose"] > 0
    assert shown.held(_removed(how, garbage=3))["left"] == {}


def test_a_page_taken_out_that_a_note_still_points_at_is_found() -> None:
    doc = typed(2)
    gone, kept = doc[1].xref, doc[0].xref
    doc.xref_set_key(kept, "Before", f"{gone} 0 R")
    doc.delete_page(1)
    doc.xref_set_key(doc[0].xref, "Before", f"{gone} 0 R")
    assert shown.held(saved(doc))["left"] == {"removed": 1}


def test_an_earlier_revision_is_found(tmp_path: Any) -> None:
    path = tmp_path / "a.pdf"
    path.write_bytes(saved(scanned(ocr="")))
    with pymupdf.open(path) as doc:
        bar(doc[0])
        doc.saveIncr()
    assert shown.held(path.read_bytes())["left"]["revisions"] == 1


def test_a_picture_every_page_could_draw_and_none_does_is_found() -> None:
    """One list of pictures shared by all the pages, as scanners write it, and one page taken out."""
    doc, own = pymupdf.open(), []
    for n in range(3):
        page = doc.new_page(width=612, height=792)
        page.insert_image(page.rect, stream=made.packed(made.picture(f"900-12-345{n}")))
        im, x = page.get_images()[0], page.get_contents()[-1]
        own.append(f"/P{n} {im[0]} 0 R")
        doc.update_stream(x, doc.xref_stream(x).replace(im[7].encode(), f"P{n}".encode()))
    shared = doc.get_new_xref()
    doc.update_object(shared, f"<</XObject<<{' '.join(own)}>>>>")
    for page in doc:
        doc.xref_set_key(page.xref, "Resources", f"{shared} 0 R")
    doc = pymupdf.open("pdf", doc.tobytes(garbage=3))
    assert shown.held(doc.tobytes())["left"] == {}
    doc.delete_page(1)
    assert shown.held(saved(doc))["left"] == {"undrawn": 1}


def test_a_reference_written_in_words_reaches_nothing() -> None:
    """FALSIFIER: read "7 0 R" inside a string as a reference, and what only it names counts as reached."""
    doc = typed(1)
    x = doc.get_new_xref()
    doc.update_object(x, f"<</Held ({SECRET})>>")
    doc.set_metadata({"title": f"see {x} 0 R"})
    assert shown.held(saved(doc, garbage=0))["left"] == {"loose": 1}


def test_the_command_says_counts_and_pages_and_not_a_word_of_the_file(tmp_path: Any, capsys: Any) -> None:
    good, bad = tmp_path / f"{SECRET}.pdf", tmp_path / "no.pdf"
    doc = typed(2)
    doc.set_metadata({"title": SECRET})
    good.write_bytes(drawn(doc, bar))
    bad.write_bytes(b"no pdf")
    was = good.read_bytes()
    assert shown.main(["list", str(bad), str(good)]) == 0
    said = capsys.readouterr().out
    assert "file 1: not looked at" in said and re.search(r"file 2: 2 pages", said)
    assert "COVERED words (words), page (places): 2 (1)" in said and "about title" in said
    assert SECRET not in said and good.read_bytes() == was and len(list(tmp_path.iterdir())) == 2
