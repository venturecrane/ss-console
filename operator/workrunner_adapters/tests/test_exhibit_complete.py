"""What leaves an exhibit and what stays, through ``row_tools exhibit`` and ``row_tools check``: pictures become pages,
a file that is wholly a copy leaves by name, a page held twice and a look-alike stay named, the firm's own page rule is applied, and an exhibit a document names
is printed beside the files. Real files (pymupdf, Pillow, pillow-heif: the jobs venv's), a stand-in seat; every name,
date and id is invented.

FALSIFIER (1c287e130, run on the same files): an iPhone's HEIC and an email failed the build unnamed, a two-page TIFF
lost its second page, a photograph made a 31 by 41 inch page, a file that was part of another stayed, and no repeated page was named, a firm's page rule was never read, and nothing said a named exhibit was not among the files."""

from __future__ import annotations

import io
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
pytest.importorskip("jobs.drafting.exhibits", reason="the jobs runner is the jobs venv's")
pillow_heif = pytest.importorskip("pillow_heif", reason="the HEIC reader is the jobs venv's")

from PIL import Image, ImageChops, ImageDraw, ImageOps, ImageStat  # noqa: E402 - the jobs venv's, imported after the skips

from workrunner_adapters import drafting_levers, exhibit_check as xc, exhibit_names, row_tools  # noqa: E402 - imported after the skips
from workrunner_adapters.tests import test_exhibit_tool as kit  # noqa: E402 - imported after the skips

MINE, THEIRS, ROW, _built, _check, _write_pdf = kit.MINE, kit.THEIRS, kit.ROW, kit._built, kit._check, kit._write_pdf
home = kit.home  # the fixture
pillow_heif.register_heif_opener()
LETTERS = [{"letter": "A", "title": "MEDICAL RECORDS", "categories": ["medical_records"]}]


class Seat(kit.Seat):
    """The seat of test_exhibit_tool, with the firm's own drafting settings."""

    def __init__(self, scope: dict[str, Any] | None = None, firm: str = "Invented Law LLP") -> None:
        super().__init__()
        self.scope, self.firm = scope, firm

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "drafting_levers":
            return {"ok": True, "levers": None, "response_scope": self.scope, "firm_name": self.firm}
        return super().__call__(op, args)


def _files(home: Path) -> Path:
    return home / row_tools.CASE_FILES / "files"


def _run(home: Path, *args: str, seat: Any = None) -> str:
    return row_tools.run("exhibit", seat or Seat(), home, ROW, list(args))


def _photo(size: tuple[int, int] = (4000, 3000), seed: int = 0) -> Any:
    """A picture whose top-left corner is red, so which way is up can be read off the page."""
    im = Image.new("RGB", size, (90, 140, 200 - seed))
    ImageDraw.Draw(im).rectangle((0, 0, size[0] // 4, size[1] // 4), fill=(250, 0, 0))
    return im


def _page(pdf: Path, n: int) -> tuple[Any, Any]:
    with pymupdf.open(str(pdf)) as doc:
        return doc[n - 1].rect, doc[n - 1].get_pixmap(dpi=50, alpha=False)


def _red(pix: Any, x: float, y: float) -> bool:
    r, g, b = pix.pixel(int(pix.width * x), int(pix.height * y))[:3]
    return r > 200 and g < 70 and b < 70


# -- pictures ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("ending", ["jpg", "png", "heic", "webp", ""])
def test_a_picture_file_is_one_whole_letter_page(home, ending) -> None:
    path = _files(home) / f"p-1 Scene{'.' if ending else ''}{ending}"
    _photo().save(path, {"jpg": "JPEG", "": "JPEG", "heic": "HEIF"}.get(ending) or ending.upper())
    assert _run(home, "other", "D", "p-1") == "2 pages"
    rect, pix = _page(_built(home, "D"), 2)
    assert (rect.width, rect.height) == (792, 612)  # turned to the picture's shape
    assert _red(pix, 0.1, 0.12) and not _red(pix, 0.9, 0.88)
    assert pix.pixel(2, 2)[:3] == (255, 255, 255)  # the margin: no edge is cut off


def test_a_sideways_photograph_stands_upright(home) -> None:
    """A phone saves the sensor's picture and a mark saying how to turn it: 6 is a quarter turn clockwise."""
    mark = Image.Exif()
    mark[0x0112] = 6
    _photo().save(_files(home) / "p-1 Scene.jpg", exif=mark)
    assert _run(home, "other", "D", "p-1") == "2 pages"
    rect, pix = _page(_built(home, "D"), 2)
    assert (rect.width, rect.height) == (612, 792)
    assert _red(pix, 0.85, 0.1) and not _red(pix, 0.15, 0.1)  # the red corner turned to the top right


def _pictures(pdf: Path, n: int) -> list[tuple[int, int]]:
    with pymupdf.open(str(pdf)) as doc:
        return [(i["width"], i["height"]) for i in doc[n - 1].get_image_info()]


def test_a_photograph_keeps_every_pixel_and_its_own_bytes(home) -> None:
    Image.effect_noise((4000, 3000), 60).save(_files(home) / "p-1 Photo.jpg", quality=90)
    own = (_files(home) / "p-1 Photo.jpg").read_bytes()
    assert _run(home, "other", "D", "p-1") == "2 pages"
    with pymupdf.open(str(_built(home, "D"))) as doc:
        (image,) = doc[1].get_images()
        assert image[2:4] == (4000, 3000) and doc.xref_stream_raw(image[0]) == own


@pytest.mark.parametrize("ending", ["jpg", "png", "tif", "heic"])
def test_one_picture_makes_the_same_bytes_every_time(tmp_path, ending) -> None:
    """A page that was read and paid for is found again by its file's bytes."""
    from jobs.drafting import exhibit_image  # pyright: ignore[reportMissingImports] - the jobs runner

    path = tmp_path / f"a.{ending}"
    _photo((800, 600)).save(path)
    made = [exhibit_image.as_pdf(tmp_path / str(n), "a", path) for n in (1, 2)]
    assert made[0].read_bytes() == made[1].read_bytes()


def test_a_fax_is_drawn_in_its_own_proportions(home) -> None:
    """204 dots an inch across and 98 down: a square on the paper is twice as wide as it is tall in the file."""
    fax = Image.new("1", (1728, 1078), 1)
    ImageDraw.Draw(fax).rectangle((204, 98, 204 * 3, 98 * 3), fill=0)
    fax.save(_files(home) / "t-1 Fax.tif", dpi=(204, 98), compression="group4")
    assert _run(home, "other", "D", "t-1") == "2 pages"
    with pymupdf.open(str(_built(home, "D"))) as doc:
        box = doc[1].get_image_info()[0]["bbox"]
        assert tuple(doc[1].rect[2:]) == (612, 792)
    assert (box[3] - box[1]) / (box[2] - box[0]) == pytest.approx(11 / 8.47, abs=0.01)


@pytest.mark.parametrize("ending", ["png", "jpg"])
def test_a_long_screenshot_is_cut_into_readable_pages_that_overlap(home, ending) -> None:
    long = Image.new("RGB", (1170, 12000), "white")
    for y in range(0, 12000, 50):  # each band its own colour: where a page starts and ends can be read off it
        ImageDraw.Draw(long).rectangle((0, y, 1170, y + 49), fill=(y // 50, 255 - y // 50, 128))
    long.save(
        _files(home) / f"s-1 Messages.{ending}", **({"quality": 100, "subsampling": 0} if ending == "jpg" else {})
    )
    assert _run(home, "other", "D", "s-1") == "7 pages"
    spans = []
    with pymupdf.open(str(_built(home, "D"))) as doc:
        for page in list(doc)[1:]:
            (info,) = page.get_image_info()
            assert info["width"] == 1170 and info["bbox"][2] - info["bbox"][0] == pytest.approx(360)  # five inches
            pix = pymupdf.Pixmap(doc, page.get_images()[0][0])
            spans.append((round(pix.pixel(500, 5)[0]), round(pix.pixel(500, pix.height - 5)[0])))
    assert spans[0][0] <= 1 and spans[-1][1] == pytest.approx(239, abs=1)  # the first band and the last
    if ending == "png":  # a JPEG's colours are a shade off: too close to tell two bands apart
        assert all(b[0] < a[1] for a, b in zip(spans, spans[1:], strict=False))  # each starts before the last ended


def test_a_picture_too_large_to_open_is_refused_by_name(home, capsys, monkeypatch) -> None:
    from jobs.drafting import exhibit_image  # pyright: ignore[reportMissingImports] - the jobs runner

    monkeypatch.setattr(exhibit_image, "MAX_PIXELS", 100_000)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", Image.MAX_IMAGE_PIXELS)  # opening sets PIL's own: put it back
    _photo((800, 600)).save(_files(home) / "p-1 Huge.png")
    assert _run(home, "other", "D", "p-1") == "cannot_open 1"
    assert "CANNOT OPEN p-1" in capsys.readouterr().out


def test_the_first_of_a_moving_picture_is_kept_and_said(home, capsys) -> None:
    frames = [_photo((300, 200), k) for k in (0, 60, 120)]
    frames[0].save(_files(home) / "g-1 Crash.gif", save_all=True, append_images=frames[1:], duration=90)
    assert _run(home, "other", "D", "g-1") == "2 pages"
    assert "MOVING PICTURE g-1 page 1" in capsys.readouterr().out


def test_a_picture_cut_off_part_way_is_kept_and_said(home, capsys) -> None:
    path = _files(home) / "p-1 Cut.jpg"
    Image.effect_noise((800, 600), 60).save(path)
    path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])
    assert _run(home, "other", "D", "p-1") == "2 pages"
    assert "DAMAGED p-1 page 1: only part of it could be read" in capsys.readouterr().out


# -- no page leaves without a line --------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["records", "other"])
def test_a_pdf_named_as_a_picture_gives_every_page(home, capsys, kind) -> None:
    _write_pdf(_files(home) / "j-1 Scan.jpg", MINE)
    assert _run(home, kind, "A", "j-1") == "4 pages"
    assert "PAGES j-1: 3 in the file, 3 in the exhibit, 0 left out" in capsys.readouterr().out
    (home / "r.txt").write_text("Read.")
    assert row_tools.run("save", Seat(), home, ROW, ["j-1", "3", str(home / "r.txt")]) == "saved 1"


def test_a_picture_named_pdf_is_a_picture(home) -> None:
    _photo().save(_files(home) / "j-1 Scene.pdf", "JPEG")
    assert _run(home, "other", "D", "j-1") == "2 pages"
    assert _red(_page(_built(home, "D"), 2)[1], 0.1, 0.12)


def test_every_page_of_a_tiff_pillow_cannot_read_still_comes(home, capsys) -> None:
    deep = [Image.new("I;16", (800, 1000), v) for v in (60000, 30000, 10000)]
    deep[0].save(_files(home) / "t-1 Xray.tif", save_all=True, append_images=deep[1:])
    assert _run(home, "other", "D", "t-1") == "4 pages"
    grays = [_page(_built(home, "D"), n)[1].pixel(200, 270)[0] for n in (2, 3, 4)]
    assert grays == pytest.approx([234, 117, 39], abs=2)


def _tiff_with_a_damaged_page(path: Path) -> None:
    """Three pages, the second one's picture unreadable."""
    three = [_photo((800, 1000), k) for k in (0, 50, 90)]
    three[0].save(path, save_all=True, append_images=three[1:], compression="jpeg")
    with Image.open(path) as im:
        im.seek(1)
        at = im.tag_v2[273][0]
    raw = bytearray(path.read_bytes())
    raw[at : at + 400] = bytes(400)
    path.write_bytes(raw)


def test_one_damaged_page_of_a_tiff_is_named_and_the_next_still_comes(home, capsys) -> None:
    _tiff_with_a_damaged_page(_files(home) / "t-1 Scanned.tif")
    assert _run(home, "other", "D", "t-1") == "3 pages"
    said = capsys.readouterr().out
    assert "LEFT OUT t-1 pages 2 damaged" in said
    assert "PAGES t-1: 3 in the file, 2 in the exhibit, 1 left out" in said
    assert _page(_built(home, "D"), 3)[1].pixel(300, 400)[2] == pytest.approx(110, abs=3)  # the third, not the second


def _damaged(message: str, home: Path, pdf: Path) -> list[tuple[str, int]]:
    found = kit._check(home, pdf, "Exhibit D.pdf", message)["findings"]
    return [(f["reference"], f["page"]) for f in found if f["code"] == "damaged_page_left_out"]


def test_a_page_left_out_as_damaged_is_a_finding_until_the_reply_names_its_file(home, tmp_path) -> None:
    """FALSIFIER (7f15dc5ee): it was only printed at the build, and the exhibit was filed a page short unsaid."""
    path = _files(home) / "t-1 Scanned.tif"
    _tiff_with_a_damaged_page(path)
    assert _run(home, "other", "D", "t-1") == "3 pages"
    filed = tmp_path / "Exhibit D.pdf"  # the lead may file a copy from another folder
    shutil.copy(_built(home, "D"), filed)
    assert _damaged("", home, filed) == _damaged("Exhibit D is attached.", home, filed) == [("Scanned.tif", 2)]
    assert _damaged("Exhibit D is attached. Page 2 of Scanned.tif is damaged and not in it.", home, filed) == []
    _photo().save(_files(home) / "p-1 Scene.jpg")
    assert _run(home, "other", "D", "p-1") == "2 pages"
    assert _damaged("Exhibit D is attached.", home, _built(home, "D")) == []  # nothing is missing from this one
    assert _damaged("Exhibit D is attached.", home, filed) == [("Scanned.tif", 2)]  # the earlier build, filed


def test_an_exhibit_whose_pages_do_not_add_up_is_not_built(home, monkeypatch) -> None:
    from jobs.drafting import exhibits  # pyright: ignore[reportMissingImports] - the jobs runner

    real = exhibits.read_pages
    monkeypatch.setattr(exhibits, "read_pages", lambda *a, **k: real(*a, **k)[:-1])
    assert _run(home, "records", "A", "f-r1") == "pages_do_not_add_up f-r1: 3 in the file, 2 in the exhibit, 0 left out"
    assert not list((home / xc.EXHIBITS / "A").glob("*.pdf"))


def test_a_pdf_carrying_files_says_so(home, capsys) -> None:
    _portfolio(_files(home) / "e-1 Mail.pdf", b"one")
    assert _run(home, "other", "D", "e-1") == "2 pages"
    assert "HOLDS FILES e-1: 1 attached inside it" in capsys.readouterr().out


def _portfolio(path: Path, body: bytes) -> None:
    with pymupdf.open() as doc:
        doc.new_page().insert_text((50, 72), "Open this portfolio in a reader that shows its files, invented.\n" * 6)
        doc.embfile_add("letter.pdf", body)
        doc.save(str(path))


def test_every_page_of_a_tiff_is_kept_and_a_phones_depth_map_is_not(home) -> None:
    one, two = _photo((800, 1000)), _photo((800, 1000), 90)
    one.save(_files(home) / "t-1 Scanned.tif", save_all=True, append_images=[two])
    assert _run(home, "other", "D", "t-1") == "3 pages"
    one.save(_files(home) / "t-2 Phone.jpg", "MPO", save_all=True, append_images=[two])
    assert _run(home, "other", "D", "t-2") == "2 pages"
    reading = home / "r.txt"
    reading.write_text("The second page of the scan.")
    assert row_tools.run("save", Seat(), home, ROW, ["t-1", "2", str(reading)]) == "saved 1"
    assert row_tools.run("save", Seat(), home, ROW, ["t-1", "3", str(reading)]) == "no_such_page"


def test_a_see_through_screenshot_is_drawn_on_white(home) -> None:
    im = Image.new("RGBA", (900, 600), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((400, 250, 500, 350), fill=(250, 0, 0, 255))
    im.save(_files(home) / "s-1 Screen.png")
    assert _run(home, "other", "D", "s-1") == "2 pages"
    _rect, pix = _page(_built(home, "D"), 2)
    assert pix.pixel(int(pix.width * 0.25), int(pix.height * 0.5))[:3] == (255, 255, 255) and _red(pix, 0.5, 0.5)


@pytest.mark.parametrize("kind", ["other", "records"])
def test_a_file_no_page_can_be_made_from_is_refused_by_its_id(home, capsys, kind) -> None:
    (_files(home) / "e-1 Photos.eml").write_text("Subject: photos\n\nInvented.")
    (_files(home) / "e-2 Cut short.pdf").write_bytes(b"%PDF-1.7 invented, cut short")
    assert _run(home, kind, "D", "f-r1", "e-1", "e-2") == "cannot_open 2"
    said = capsys.readouterr().out
    assert "CANNOT OPEN e-1" in said and "CANNOT OPEN e-2" in said
    assert not list((home / xc.EXHIBITS / "D").glob("*.pdf"))


def test_a_heic_with_no_reader_says_what_to_do(home, capsys, monkeypatch) -> None:
    """A workspace whose Python is from before the pin."""
    from jobs.drafting import exhibit_image  # pyright: ignore[reportMissingImports] - the jobs runner

    _photo().save(_files(home) / "p-1 Scene", "HEIF")  # no file ending: known by its bytes
    _photo().save(_files(home) / "p-2 Scene.jpg")
    real = exhibit_image._by_pillow
    monkeypatch.setattr(exhibit_image, "_by_pillow", lambda p: [] if p.name.startswith("p-1") else real(p))
    monkeypatch.setattr(exhibit_image.importlib.util, "find_spec", lambda _name: None)
    assert _run(home, "other", "D", "p-1", "p-2") == "cannot_open 1"
    said = capsys.readouterr().out
    assert "CANNOT OPEN p-1: an iPhone photograph (HEIC)" in said and "say in the reply" in said
    assert _run(home, "other", "D", "p-2") == "2 pages"


# -- identical files are one file ---------------------------------------------------------------------------------


def _scan_of(texts: list[str], path: Path) -> None:
    """Each page a picture of its words, with no text layer."""
    with pymupdf.open() as out:
        for text in texts:
            with pymupdf.open() as typed:
                typed.new_page().insert_text((50, 72), text, fontsize=10)
                picture = typed[0].get_pixmap(dpi=100).tobytes("png")
            page = out.new_page()
            page.insert_image(page.rect, stream=picture)
        out.save(str(path))


def _resave(src: Path, dst: Path) -> None:
    with pymupdf.open(str(src)) as doc:
        doc.set_metadata({"title": "saved again, invented"})
        doc.save(str(dst), garbage=4, deflate=True, deflate_images=True)
    assert src.read_bytes() != dst.read_bytes()


def _read(home: Path, fid: str, texts: list[str]) -> None:
    for n, text in enumerate(texts, 1):
        (home / "r.txt").write_text(text)
        assert row_tools.run("save", Seat(), home, ROW, [fid, str(n), str(home / "r.txt")]) == "saved 1"


@pytest.mark.parametrize("again", [shutil.copy, _resave])
@pytest.mark.parametrize("read", ["o-1", "o-2"])
@pytest.mark.parametrize("order", [["o-1", "o-2"], ["o-2", "o-1"]])
def test_another_persons_scan_saved_twice_and_read_once_stays_out(home, capsys, again, read, order) -> None:
    """FALSIFIER (60aadfb2a): the copy no one had read was put back in, two pages of another person's chart."""
    _scan_of(THEIRS, _files(home) / "o-1 Chart.pdf")
    again(_files(home) / "o-1 Chart.pdf", _files(home) / "o-2 Chart copy.pdf")
    _read(home, read, THEIRS)
    assert _run(home, "records", "A", "f-r1", *order) == "4 pages"
    said = capsys.readouterr().out
    assert f"LEFT OUT {order[1]}: the same file as {order[0]}, 2 page(s)" in said
    assert f"LEFT OUT {order[0]} pages 1-2 other" in said
    assert _run(home, "other", "D", *order) == "other_persons_page 2"


def test_copies_read_two_ways_are_another_persons_when_either_reading_says_so(home) -> None:
    _scan_of(THEIRS, _files(home) / "o-1 Chart.pdf")
    shutil.copy(_files(home) / "o-1 Chart.pdf", _files(home) / "o-2 Chart copy.pdf")
    _read(home, "o-1", ["An office visit, invented.", "A second office visit, invented."])
    _read(home, "o-2", THEIRS)
    assert _run(home, "records", "A", "f-r1", "o-1", "o-2") == "4 pages"
    assert _run(home, "other", "D", "o-1", "o-2") == "other_persons_page 2"


def test_the_clients_scan_saved_twice_and_read_once_is_in_once_with_its_reading(home) -> None:
    _scan_of(MINE, _files(home) / "s-1 Chart.pdf")
    shutil.copy(_files(home) / "s-1 Chart.pdf", _files(home) / "s-2 Chart.pdf")
    _read(home, "s-2", MINE)
    assert _run(home, "records", "A", "s-1", "s-2") == "4 pages"
    assert _check(home, _built(home, "A"), "Exhibit A.pdf")["findings"] == []


@pytest.mark.parametrize("picks", [["f-r1:without=2", "c-1"], ["f-r1", "c-1:without=2"]])
def test_a_page_left_out_of_one_copy_is_left_out_of_the_file(home, capsys, picks) -> None:
    shutil.copy(_files(home) / "f-r1 Valley Clinic Records.pdf", _files(home) / "c-1 Again.pdf")
    assert _run(home, "records", "A", *picks) == "3 pages"
    said = capsys.readouterr().out
    assert "LEFT OUT f-r1 pages 2 by_lead" in said and "STILL IN" not in said


@pytest.mark.parametrize("kind", ["records", "other"])
def test_two_portfolios_with_one_stock_page_are_two_files(home, capsys, kind) -> None:
    for n, body in ((1, b"one"), (2, b"two"), (3, b"one")):
        _portfolio(_files(home) / f"e-{n} Mail.pdf", body)
    assert _run(home, kind, "D", "e-1", "e-2") == "3 pages"
    assert "LEFT OUT" not in capsys.readouterr().out
    assert _run(home, kind, "D", "e-1", "e-3") == "2 pages"


def test_a_comment_makes_another_page(home, capsys) -> None:
    for n, words in ((1, "As dictated."), (2, "The patient denies this.")):
        with pymupdf.open(str(_files(home) / "f-r1 Valley Clinic Records.pdf")) as doc:
            page = doc[0]
            note = page.add_highlight_annot(pymupdf.Rect(50, 60, 200, 80))
            note.set_info(content=words)
            note.update()
            doc.save(str(_files(home) / f"h-{n} Chart.pdf"))
    assert _run(home, "records", "A", "h-1", "h-2") == "7 pages"
    assert "LEFT OUT" not in capsys.readouterr().out


def test_the_second_copy_of_a_files_bytes_is_never_opened(home, monkeypatch) -> None:
    shutil.copy(_files(home) / "f-r1 Valley Clinic Records.pdf", _files(home) / "c-1 Again.pdf")
    opened: list[str] = []
    real = pymupdf.open
    monkeypatch.setattr(pymupdf, "open", lambda *a, **k: (opened.append(str(a[:1])), real(*a, **k))[1])
    assert _run(home, "records", "A", "f-r1", "c-1") == "4 pages"
    assert any("f-r1" in x for x in opened) and not any("c-1" in x for x in opened)


# -- the same page twice ------------------------------------------------------------------------------------------


BACK = (
    "TERMS PRINTED ON THE BACK OF EVERY INVENTED STATEMENT\nPayment is due on receipt. Call the office with questions."
)


@pytest.mark.parametrize("kind", ["records", "other"])
@pytest.mark.parametrize(
    ("pages", "line"),
    [
        (MINE[1:], "c-1 pages 1-2: exact copy of f-r1 pages 2-3"),
        ([MINE[0], MINE[2]], "c-1 pages 1: exact copy of f-r1 pages 1\nLEFT OUT c-1 pages 2: exact copy of f-r1 pages 3"),
    ],
)  # fmt: skip
@pytest.mark.parametrize("order", [["f-r1", "c-1"], ["c-1", "f-r1"]])
def test_a_file_wholly_in_another_leaves_named_beside_its_pages(home, capsys, kind, pages, line, order) -> None:
    """Whichever is given first, the longer file stays."""
    _write_pdf(_files(home) / "c-1 Again.pdf", pages)
    assert _run(home, kind, "A", *order) == "4 pages"
    assert f"LEFT OUT {line}\n" in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["records", "other"])
@pytest.mark.parametrize(
    ("pages", "end", "line"),
    [
        (["A cover letter, invented.", MINE[2]], "6 pages", "c-1 pages 2 and f-r1 pages 3"),
        (["Page one, invented."] * 2, "6 pages", "c-1 pages 2 and c-1 pages 1"),
        ([MINE[1], MINE[0]], "6 pages", "c-1 pages 1 and f-r1 pages 2"),  # the same pages in another order
    ],
)
def test_a_page_held_twice_stays_and_is_named(home, capsys, kind, pages, end, line) -> None:
    _write_pdf(_files(home) / "c-1 Other.pdf", pages)
    assert _run(home, kind, "A", "f-r1", "c-1") == end
    said = capsys.readouterr().out
    assert "LEFT OUT" not in said and f"SAME PAGE {line}: exact copies, both kept" in said


def test_two_bills_with_the_same_printed_back_both_stay_whole(home, capsys) -> None:
    """The firm's own hand-corrected sets keep such a page: without it the second bill is missing its back."""
    front = (
        "VALLEY CLINIC ITEMIZED STATEMENT {0}\nPatient: Avery Testerman   DOB: 03/14/1981\nOffice visit: $2{0}0.00\n"
    )
    for n in (1, 2):
        _write_pdf(_files(home) / f"b-{n} Bill.pdf", [front.format(n), BACK])
    assert _run(home, "bills", "B", "b-1", "b-2") == "5 pages"
    said = capsys.readouterr().out
    assert "LEFT OUT" not in said and "SAME PAGE b-2 pages 2 and b-1 pages 2" in said


def test_a_photograph_saved_twice_under_two_kinds_of_name_leaves_once(home, capsys) -> None:
    _photo().save(_files(home) / "p-1 Scene.jpg")
    shutil.copy(_files(home) / "p-1 Scene.jpg", _files(home) / "p-2 Scene (1)")
    _photo(seed=4).save(_files(home) / "p-3 Scene.jpg")  # the next frame: nearly the same colour, another picture
    assert _run(home, "other", "D", "p-1", "p-2", "p-3") == "3 pages"
    assert "LEFT OUT p-2: the same file as p-1, 1 page(s)" in capsys.readouterr().out


def _signed(path: Path, text: str) -> None:
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 72), text, fontsize=10)
        page.draw_bezier((80, 400), (120, 360), (160, 440), (200, 395))  # a pen stroke, no words
        doc.save(str(path))


def test_a_signed_and_an_unsigned_copy_are_both_kept_and_named(home, capsys) -> None:
    text = "ACKNOWLEDGMENT OF RECEIPT\nInvented paper, the same words in both copies.\nSigned: ____________"
    _write_pdf(_files(home) / "u-1 Paper.pdf", [text])
    _signed(_files(home) / "u-2 Paper signed.pdf", text)
    assert _run(home, "other", "D", "u-1", "u-2") == "3 pages"
    said = capsys.readouterr().out
    assert "LEFT OUT" not in said
    assert "LOOKS ALIKE u-2 pages 1 and u-1 pages 1" in said


def test_two_bills_that_differ_in_one_digit_are_both_kept(home, capsys) -> None:
    form = "VALLEY CLINIC ITEMIZED STATEMENT\nPatient: Avery Testerman   DOB: 03/14/1981\nOffice visit: $2{}0.00\n"
    _write_pdf(_files(home) / "b-1 Bills.pdf", [form.format(1), form.format(7)])
    assert _run(home, "bills", "B", "b-1") == "3 pages"
    assert "LEFT OUT" not in capsys.readouterr().out


def test_a_rescan_is_kept_and_named(home, capsys) -> None:
    """The same three sheets scanned twice: no words on either, and no two pixels sure to agree."""
    for fid, quality in (("s-1", 92), ("s-2", 40)):
        with pymupdf.open() as out:
            for n in range(3):
                im = Image.new("RGB", (850, 1100), "white")
                for k in range(5):
                    x, y = (n * 260 + k * 170) % 650, (n * 330 + k * 210) % 850
                    ImageDraw.Draw(im).rectangle((x, y, x + 150, y + 160), fill=(30 + 20 * k,) * 3)
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=quality)
                page = out.new_page()
                page.insert_image(page.rect, stream=buf.getvalue())
            out.save(str(_files(home) / f"{fid} Scan.pdf"))
    assert _run(home, "other", "D", "s-1", "s-2") == "7 pages"
    said = capsys.readouterr().out
    assert "LEFT OUT" not in said and "LOOKS ALIKE s-2 pages 1-3 and s-1 pages 1-3" in said


def test_two_pages_whose_pictures_cannot_be_drawn_are_never_called_copies(home, capsys) -> None:
    """Both draw as the same words over nothing: only what their files hold tells them apart."""
    for n, tail in enumerate((b"one", b"two"), 1):
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 72), "VALLEY CLINIC, INVENTED. IMAGE ATTACHED BELOW, SEE FILM.\n" * 6, fontsize=14)
            buf = io.BytesIO()
            _photo((60, 40)).save(buf, "PNG")
            xref = page.insert_image(pymupdf.Rect(50, 300, 300, 500), stream=buf.getvalue())
            doc.xref_set_key(xref, "Filter", "/DCTDecode")
            doc.update_stream(xref, b"\xff\xd8 not a picture " + tail, compress=False)
            doc.xref_set_key(xref, "Filter", "/DCTDecode")
            doc.save(str(_files(home) / f"x-{n} Film.pdf"))
    assert _run(home, "other", "D", "x-1", "x-2") == "3 pages"
    assert "LEFT OUT" not in capsys.readouterr().out


def test_a_page_left_out_of_one_file_and_still_in_another_is_said(home, capsys) -> None:
    _write_pdf(_files(home) / "c-1 Extract.pdf", ["A cover letter, invented.", MINE[1]])
    assert _run(home, "records", "A", "f-r1:without=2", "c-1") == "5 pages"
    assert "STILL IN c-1 pages 2: exact copy of f-r1 pages 2, which you left out" in capsys.readouterr().out


def test_a_page_left_out_as_another_persons_never_takes_a_kept_copy_with_it(home, capsys) -> None:
    """The same unnamed sheet in another person's chart, saved twice, and then in the client's own: it stays."""
    sheet = "EXERCISE SHEET 4, INVENTED\nMRN: {}\nTen repetitions, twice a day, as shown in the drawings overleaf."
    theirs = [THEIRS[0] + "MRN: ZZ-44170\n", sheet.format("ZZ-44170")]
    _write_pdf(_files(home) / "o-1 Chart.pdf", theirs)
    shutil.copy(_files(home) / "o-1 Chart.pdf", _files(home) / "o-2 Chart.pdf")
    _write_pdf(_files(home) / "m-1 Chart.pdf", [*MINE, theirs[1]])
    end = _run(home, "records", "A", "o-1", "o-2", "m-1")
    said = capsys.readouterr().out
    assert "LEFT OUT o-1 pages 1-2 other" in said and "LEFT OUT o-2: the same file as o-1" in said
    assert end == "5 pages" and "exact copy" not in said


def test_a_page_in_two_exhibits_is_named_and_kept_in_both(home, capsys) -> None:
    _write_pdf(_files(home) / "c-1 Extract.pdf", [MINE[1]])
    assert _run(home, "records", "A", "f-r1") == "4 pages"
    assert _run(home, "other", "E", "c-1") == "2 pages"
    assert "ALSO IN EXHIBIT A: c-1 pages 1 (there f-r1 pages 2); kept in both" in capsys.readouterr().out


# -- the firm's own rules -----------------------------------------------------------------------------------------

SHEET = "OFFICE ROUTING SLIP 7 (invented)\nOpened by the front desk.\n"


@pytest.mark.parametrize("kind", ["records", "other"])
def test_the_firms_own_page_rule_is_applied_and_named(home, capsys, kind) -> None:
    _write_pdf(_files(home) / "m-1 Chart.pdf", [MINE[0], SHEET])
    rule = {"class": "cover", "lines": 2, "title_line": "OFFICE ROUTING SLIP 7 (invented)"}
    assert _run(home, kind, "A", "m-1", seat=Seat({"exhibits": {"letters": LETTERS, "pages": [rule]}})) == "2 pages"
    said = capsys.readouterr().out
    assert "FIRM PAGE RULES 1\n" in said and "LEFT OUT m-1 pages 2 firm_rule:cover" in said


@pytest.mark.parametrize("scope", [None, {}, {"exhibits": {"letters": LETTERS}}])
def test_with_no_page_rule_the_page_is_kept(home, capsys, scope) -> None:
    _write_pdf(_files(home) / "m-1 Chart.pdf", [MINE[0], SHEET])
    assert _run(home, "records", "A", "m-1", seat=Seat(scope)) == "3 pages"
    said = capsys.readouterr().out
    assert "LEFT OUT" not in said and "REVIEW m-1 pages 2" in said
    assert "FIRM PAGE RULES none set: none applied" in said


def test_settings_the_seat_could_not_read_are_said(home, capsys) -> None:
    class Unread(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            got = super().__call__(op, args)
            return {**got, "from": "FileNotFoundError"} if op == "drafting_levers" else got

    assert _run(home, "records", "A", "f-r1", seat=Unread()) == "4 pages"
    assert "FIRM PAGE RULES not read" in capsys.readouterr().out


def test_an_invoice_billed_to_the_firm_is_kept_and_named_as_one(home, capsys) -> None:
    _write_pdf(_files(home) / "m-1 Chart.pdf", [MINE[0], "INVOICE 12\nBill to: Invented Law\nCopies: $14.00"])
    assert _run(home, "records", "A", "m-1") == "3 pages"
    assert "REVIEW m-1 pages 2 invoice" in capsys.readouterr().out


def test_a_file_the_firm_never_puts_in_an_exhibit_is_said(home, capsys) -> None:
    _write_pdf(_files(home) / "n-1 Adjuster note.pdf", ["A note, invented."])
    never = [{"reason": "an insurance letter", "names": ["adjuster"]}]
    assert (
        _run(home, "other", "D", "n-1", "f-r1", seat=Seat({"exhibits": {"letters": LETTERS, "never": never}}))
        == "5 pages"
    )
    said = capsys.readouterr().out
    assert "FIRM RULE n-1: never an exhibit (an insurance letter)" in said and "FIRM RULE f-r1" not in said


def test_the_seats_program_answers_the_firms_name_and_its_page_rules(tmp_path: Path, capsys, monkeypatch) -> None:
    """The program the seat runs, run here on an invented firm file."""
    from jobs.drafting import firm, levers  # pyright: ignore[reportMissingImports] - the jobs runner

    data = {
        "firm": {"slug": "x", "display_name": "Invented Law LLP"},
        "response_scope": {"exhibits": {"letters": LETTERS}},
    }
    monkeypatch.setattr(firm, "load", lambda _p: type("F", (), {"data": data})())
    monkeypatch.setattr(levers, "of", lambda _d: {})
    monkeypatch.setattr("sys.argv", ["-c", "@@"])
    exec(drafting_levers.LEVERS_SCRIPT, {})  # noqa: S102 - the program itself is what is tested
    got = json.loads(capsys.readouterr().out.partition("@@")[2])
    assert got["firm_name"] == "Invented Law LLP" and got["response_scope"] == data["response_scope"]


# -- the exhibits a document names --------------------------------------------------------------------------------


def _word(path: Path, text: str) -> Path:
    from docx import Document

    doc = Document()
    doc.add_paragraph(text)
    doc.save(str(path))
    return path


class Ruled(Seat):
    """A seat with the firm's table of exhibits and its recorded rules."""

    signer = True

    RULES = (
        "The firm's recorded rules.\n\n1. [layout] (recorded for invented_paper) Number every page.\n"
        "2. [wording] (recorded for invented_paper)\n   2a. Photographs are produced as Exhibit C.\n   2b. Say so once.\n"
        "3. [wording] (recorded for invented_paper) Spell the court's name in full.\n"
    )

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "rules":
            Path(args["dest"]).write_text(self.RULES)
            return {"ok": True, "rules": 0, "unread": []}
        if op == "lead_attorney" and self.signer:
            return {"ok": True, "whose": {}}
        return super().__call__(op, args)


def _checked(home: Path, files: list[tuple[Path, str]], message: str, seat: Any, capsys) -> tuple[str, str]:
    result = home / "result.json"
    body = {"form": "new_document", "files": [{"path": str(p), "name": n} for p, n in files], "message": message}
    result.write_text(json.dumps(body))
    capsys.readouterr()
    row_tools.run("check", seat, home, ROW, [str(result)])
    return capsys.readouterr().out, (home / exhibit_names.OUT).read_text()


def test_check_lays_each_place_an_exhibit_is_named_beside_the_files_and_the_firms_rules(home, tmp_path, capsys) -> None:
    """The real case: the firm's rule puts photographs under one letter and the set had them under another."""
    letters = [*LETTERS, {"letter": "C", "title": "PHOTOGRAPHS", "categories": ["photographs"]}]
    seat = Ruled({"exhibits": {"letters": letters}})
    _photo().save(_files(home) / "p-1 Scene.jpg")
    assert _run(home, "other", "D", "p-1", seat=seat) == "2 pages"
    assert (
        "FIRM'S EXHIBITS, FOR A PRODUCTION OF DOCUMENTS IN DISCOVERY: A MEDICAL RECORDS (medical_records); C PHOTOGRAPHS (photographs)"
        in capsys.readouterr().out
    )
    said = (
        "Responding party produces the photographs attached as Exhibit D. Responding party produces the photographs"
        " attached as Exhibit D. See Exh. 4 to the deposition, and Ex. B-2. EXHIBIT IS ATTACHED."
    )
    doc = _word(tmp_path / "Responses.docx", said)
    out, text = _checked(home, [(doc, "Responses.docx")], "Responses.docx is attached.", seat, capsys)
    assert f"EXHIBITS NAMED 5 places in 1 documents, 1 files: read {home / exhibit_names.OUT}" in out
    assert "deposition" not in out  # the documents' words are in the file, never printed
    assert "  1 x  Exh. 4 to the deposition, and Ex. B-2. EXHIBIT IS ATTACHED." in text
    assert "  1 x  Ex. B-2. EXHIBIT IS ATTACHED." in text
    assert "FILES IN THIS RESULT:\n  Responses.docx" in text
    assert f"BUILT FOR THIS ROW, NOT IN THIS RESULT:\n  {_built(home, 'D')}" in text
    assert (
        "THE FIRM'S EXHIBIT LETTERS, FOR A PRODUCTION OF DOCUMENTS IN DISCOVERY: A MEDICAL RECORDS (medical_records); C PHOTOGRAPHS (photographs)"
        in text
    )
    assert "2a. Photographs are produced as Exhibit C.\n   2b. Say so once." in text
    assert "Number every page" not in text and "court's name" not in text
    assert "xhibit" not in json.dumps(json.loads((home / "check.json").read_text())["findings"])


@pytest.mark.parametrize("mark", ["1", "12", "B"])
def test_the_firms_letters_are_said_to_be_a_productions_and_any_other_mark_builds(home, tmp_path, capsys, mark) -> None:
    """A demand's exhibits are numbered as its signer numbers them: the letters never read as every paper's rule."""
    seat = Ruled({"exhibits": {"letters": LETTERS}})
    assert _run(home, "records", mark, "f-r1", seat=seat) == "4 pages"
    said = capsys.readouterr().out
    assert f"FIRM'S EXHIBITS, {exhibit_names.LETTERS_FOR}: " in said and exhibit_names.OTHER_PAPERS in said
    assert _built(home, mark).name == f"Exhibit {mark}.pdf"
    cover = pymupdf.open(_built(home, mark))[0]
    box = cover.search_for(f"EXHIBIT {mark}")[0]
    # A one-letter title has always stood 25pt left of centre; a longer mark's title stands at the same place.
    assert abs((box.x0 + box.x1) / 2 - (cover.rect.width / 2 - 25)) < 6
    doc = _word(tmp_path / "Paper.docx", f"See Exhibit {mark}.")
    _out, text = _checked(
        home, [(doc, "Paper.docx"), (_built(home, mark), f"Exhibit {mark}.pdf")], "Attached.", seat, capsys
    )
    assert f"THE FIRM'S EXHIBIT LETTERS, {exhibit_names.LETTERS_FOR}: " in text
    assert f"  {exhibit_names.OTHER_PAPERS}\n" in text and "NOT IN THIS RESULT" not in text


def test_a_built_exhibit_filed_from_another_path_is_in_the_result(home, tmp_path, capsys) -> None:
    assert _run(home, "records", "A", "f-r1") == "4 pages"
    moved = tmp_path / "Exhibit A - Records.pdf"
    shutil.copy(_built(home, "A"), moved)
    out, text = _checked(home, [(moved, moved.name)], "Exhibit A - Records.pdf is attached.", Ruled({}), capsys)
    assert "NOT IN THIS RESULT" not in out + text
    assert "THE FIRM'S EXHIBIT LETTERS, FOR A PRODUCTION OF DOCUMENTS IN DISCOVERY: none set" in text


def test_a_signer_the_seat_could_not_read_is_said_beside_the_firm_wide_rules(home, tmp_path, capsys) -> None:
    seat = Ruled({})
    seat.signer = False
    doc = _word(tmp_path / "Letter.docx", "Nothing is produced.")
    _out, text = _checked(home, [(doc, "Letter.docx")], "Letter.docx is attached.", seat, capsys)
    assert "2a. Photographs are produced as Exhibit C." in text and exhibit_names.SIGNER_UNREAD in text


def test_rules_the_seat_could_not_read_are_said(home, tmp_path, capsys) -> None:
    doc = _word(tmp_path / "Letter.docx", "Nothing is produced.")
    _out, text = _checked(home, [(doc, "Letter.docx")], "Letter.docx is attached.", kit.Seat(), capsys)
    assert f"EXHIBIT LETTERS, {exhibit_names.LETTERS_FOR}: could not be read: run check again" in text
    assert "SPEAK OF EXHIBITS:\n  could not be read: run check again" in text


def test_each_place_is_its_own_piece_of_text_once_with_its_count() -> None:
    text = (
        "As Exhibit A-1.\nAs Exhibit A-1.\n"
        + "x " * 40
        + "Exhibits \u201cF\u201d through \u201cH\u201d, and Exhibit No. 1001"
    )
    got = dict(exhibit_names.places(text))
    assert got["Exhibits \u201cF\u201d through \u201cH\u201d, and Exhibit No. 1001"] == 1
    assert got["Exhibit No. 1001"] == 1 and sum(got.values()) == 4
    assert exhibit_names.places("exhibited, example, exh, ex parte") == []
    assert exhibit_names.places("Exhibit A. " * 3 + "y" * 80)[0][1] == 1


def test_another_persons_page_still_refuses_beside_a_copy(home) -> None:
    _write_pdf(_files(home) / "o-1 Mixed.pdf", [MINE[0], THEIRS[0], THEIRS[0]])
    assert _run(home, "other", "D", "f-r1", "o-1") == "other_persons_page 2"


#: How an upright picture is stored so that each turn mark (EXIF and TIFF tag 274) shows it upright again.
_STORED = {
    1: None,
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_90,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_270,
}


def _marked(path: Path, upright: Image.Image, kind: str, mark: int, **how: Any) -> None:
    """``upright`` saved turned, with the mark that turns it back."""
    how |= {"quality": 95} if kind == "JPEG" else {}
    if kind == "TIFF":
        how["tiffinfo"] = {0x0112: mark}
    else:
        exif = Image.Exif()
        exif[0x0112] = mark
        how["exif"] = exif
    turned = upright if _STORED[mark] is None else upright.transpose(_STORED[mark])
    turned.save(path, kind, **how)


def _drawn(pdf: Path) -> list[Image.Image]:
    with pymupdf.open(str(pdf)) as doc:
        shots = [page.get_pixmap(dpi=50) for page in doc][1:]  # the cover aside
    return [Image.frombytes("RGB", (s.width, s.height), bytes(s.samples)) for s in shots]


def _same_picture(one: list[Image.Image], two: list[Image.Image]) -> bool:
    return [p.size for p in one] == [p.size for p in two] and all(
        max(ImageStat.Stat(ImageChops.difference(a, b)).mean) < 3 for a, b in zip(one, two, strict=True)
    )


@pytest.mark.parametrize("size", [(800, 600), (300, 2400), (2400, 300)], ids=["ordinary", "tall", "wide"])
@pytest.mark.parametrize("kind", ["JPEG", "PNG", "TIFF"])
def test_a_picture_is_upright_and_unstretched_whatever_its_turn_mark(home, kind, size) -> None:
    """FALSIFIER (7f15dc5ee): Pillow gives a TIFF's size already turned and it was turned again, so a TIFF marked 5 to
    8 came out stretched, or cut into a smear with black blocks."""
    w, h = size
    upright = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(upright)
    draw.rectangle((0, 0, w // 3, h // 4), fill=(220, 0, 0))
    draw.rectangle((2 * w // 3, 0, w, h // 4), fill=(0, 160, 0))
    draw.ellipse((w // 4, h // 2, w // 2, 3 * h // 4), fill=(0, 0, 220))
    files = _files(home)
    upright.save(files / "u-1 Upright.png")
    count = _run(home, "other", "U", "u-1")
    want = _drawn(kit._built(home, "U"))
    for mark in _STORED:
        _marked(files / f"m-{mark} Marked.{kind.lower()}", upright, kind, mark)
        assert _run(home, "other", "M", f"m-{mark}") == count, mark
        assert _same_picture(_drawn(kit._built(home, "M")), want), mark


@pytest.mark.parametrize("mark", [1, 6])
def test_a_fax_tiff_with_uneven_dots_keeps_its_shape_when_turned(home, mark) -> None:
    """A fax has twice the dots across than down; on its side the two swap with the picture."""
    files = _files(home)
    page = Image.new("RGB", (1700, 1100), "white")  # a letter page, 200 dots across and 100 down
    ImageDraw.Draw(page).rectangle((200, 100, 600, 300), fill="black")  # two inches square
    _marked(files / f"x-{mark} Fax.tif", page, "TIFF", mark, dpi=(200, 100) if mark == 1 else (100, 200))
    assert _run(home, "other", "F", f"x-{mark}") == "2 pages"
    (shot,) = _drawn(kit._built(home, "F"))
    left, top, right, bottom = ImageOps.invert(shot.convert("L")).point(lambda v: 255 if v > 128 else 0).getbbox()
    assert abs((right - left) - (bottom - top)) <= 2


# -- what exhibit's output says of its own lines (once a sentence of the lead's brief, 2026-12-23) -------------------


def test_exhibit_says_what_to_do_with_a_left_out_or_review_line_and_nothing_on_a_clean_build(home, capsys) -> None:
    """FALSIFIER: drop the LEFT_OUT or OPEN_PAGE print, or print either on a build that left nothing out."""
    from workrunner_adapters import tool_says

    assert _run(home, "records", "A", "f-r1") == "4 pages"
    clean = capsys.readouterr().out.splitlines()
    assert tool_says.LEFT_OUT not in clean and tool_says.OPEN_PAGE not in clean
    assert tool_says.OTHER_PAPERS in clean  # with no letters table too: a paper is marked as its signer marks it
    assert _run(home, "records", "A", "f-r1:without=2") == "3 pages"
    assert tool_says.LEFT_OUT in capsys.readouterr().out.splitlines()
    _write_pdf(_files(home) / "m-1 Chart.pdf", [MINE[0], SHEET])
    assert _run(home, "records", "A", "m-1") == "3 pages"
    said = capsys.readouterr().out.splitlines()
    assert any(x.startswith("REVIEW m-1") for x in said) and said.count(tool_says.OPEN_PAGE) == 1


def test_a_bills_exhibit_says_once_where_each_bill_it_lacks_goes(home, capsys) -> None:
    """FALSIFIER: drop the BILLS print, or print it on a bills exhibit that lacks none."""
    from workrunner_adapters import tool_says

    assert _run(home, "bills", "B", "f-b1") == "2 pages"
    said = capsys.readouterr().out.splitlines()
    assert f"{tool_says.BILL_MARK} f-b2" in said and said.count(tool_says.BILLS) == 1
    assert _run(home, "bills", "B", "f-b1", "f-b2") != "usage"
    assert tool_says.BILLS not in capsys.readouterr().out.splitlines()


def test_check_heads_exhibits_txt_with_what_to_settle_on_each_line(home, tmp_path, capsys) -> None:
    """FALSIFIER: start exhibits.txt with anything but EXHIBITS_HEAD."""
    from workrunner_adapters import tool_says

    assert _run(home, "records", "A", "f-r1") == "4 pages"
    doc = _word(tmp_path / "Paper.docx", "See Exhibit A.")
    _out, text = _checked(
        home, [(doc, "Paper.docx"), (_built(home, "A"), "Exhibit A.pdf")], "Attached.", Seat(), capsys
    )
    assert text.startswith(tool_says.EXHIBITS_HEAD)
