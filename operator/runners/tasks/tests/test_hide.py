"""A detail hidden in a PDF is nowhere in the file that is made, whatever the page was and however the place was given; and
what cannot be done right is not done. Each finished file is attacked as a stranger would. Every value is invented."""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pdf_shapes as made
import pymupdf
import pytest
from pdf_shapes import DOTS, PLACE, SCANS, SECRET, saved, scanned, struck, turned, typed
from PIL import Image, ImageDraw
from tasks.matter import hidden, hide

WHY = "the court's rule on personal identifiers"


class Done:
    def __init__(self, home: Path, ok: bool, said: str) -> None:
        self.home, self.ok, self.said, self.data = home, ok, said, b""
        if ok:
            self.data = (home / "hidden" / "Exhibits.pdf").read_bytes()
            self.record = hidden.record_of(home, self.data)


def share(box: Any, page: Any = None) -> list[float]:
    """``box`` of an unturned page as shares of the page as it is shown."""
    rect = pymupdf.Rect(0, 0, 612, 792) if page is None else page.rect
    r = pymupdf.Rect(box) if page is None else (pymupdf.Rect(box) * page.rotation_matrix).normalize()
    return [r.x0 / rect.width, r.y0 / rect.height, r.x1 / rect.width, r.y1 / rect.height]


def do(home: Path, data: bytes, pages: Any) -> Done:
    (home / "Exhibits.pdf").write_bytes(data)
    (home / "places.json").write_text(pages if isinstance(pages, str) else json.dumps({"pages": pages}))
    said = list[str]()
    ok = hide.hide(home, home / "Exhibits.pdf", home / "places.json", said.append)
    return Done(home, ok, "\n".join(said))


def attacked(data: bytes, secret: str = SECRET) -> list[str]:
    """Every way the secret can still be had from the file's bytes."""
    ways = [
        secret.encode(),
        secret.encode("utf-16-be"),
        secret.encode().hex().encode(),
        secret.encode().hex().upper().encode(),
    ]
    out = ["raw bytes"] if any(w in data for w in ways) else []
    ends = [n for n in range(len(data)) if data.startswith(b"%%EOF", n)]
    for end in ends:  # each earlier revision, opened by itself
        with pymupdf.open("pdf", data[: end + 5]) as doc:
            for x in range(1, doc.xref_length()):
                held = (doc.xref_stream(x) or b"") + (doc.xref_object(x) or "").encode()
                out += [f"object {x}"] if any(w in held for w in ways) else []
            out += [f"text of page {p.number + 1}" for p in doc if secret in p.get_text()]
            out += ["details"] if secret in f"{doc.metadata} {doc.get_xml_metadata()} {doc.get_toc()}" else []
    return out + (["earlier revisions"] if len(ends) > 1 else [])


def pictures(data: bytes) -> list[np.ndarray]:
    """Every picture object in the file, drawn by a page or not."""
    out = []
    with pymupdf.open("pdf", data) as doc:
        for x in range(1, doc.xref_length()):
            if doc.xref_get_key(x, "Subtype")[1] == "/Image":
                im = Image.open(io.BytesIO(doc.extract_image(x)["image"]))
                out.append(np.asarray(im.convert("L")))
    return out


def middle(box: Any, by: float = 0.25) -> pymupdf.Rect:
    r = pymupdf.Rect(box)
    return pymupdf.Rect(r.x0, r.y0 + r.height * by, r.x1, r.y1 - r.height * by)


def grainy() -> Any:
    """A tired scanner: grain, specks, tinted paper, packed hard."""
    rng = np.random.default_rng(3)
    a = np.asarray(made.picture(ink=40)).astype(float) * 0.88 + 8 + rng.normal(0, 5, (2200, 1700))
    a[rng.random(a.shape) < 0.0005] = 60
    out = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(out, "JPEG", quality=55)
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(page.rect, stream=out.getvalue())
    return doc


PAGES: dict[str, Callable[[], Any]] = SCANS | {
    "typed": typed,
    "typed and turned": lambda: turned(typed(), 270),
    "grainy": grainy,
    "faint": lambda: scanned(made.picture(ink=228), ocr=""),
    "on a dark ground": lambda: scanned(made.picture().point(lambda v: 255 - v), ocr=""),
}


@pytest.mark.parametrize("small", [0.0, 0.2, 0.42], ids=["the place", "too small", "a thread"])
@pytest.mark.parametrize("name", PAGES)
def test_the_detail_is_nowhere_in_the_file(name: str, small: float, tmp_path: Path) -> None:
    doc = PAGES[name]()
    doc.set_metadata({"title": f"Intake {SECRET}"})
    box = share(middle(PLACE, small), doc[-1])
    # What is left of the place is measured on the same page with nothing written there.
    got = do(tmp_path, saved(doc), {"1": [{"box": box, "why": WHY}]})
    assert got.ok, got.said
    assert attacked(got.data) == []
    [picture] = pictures(got.data)
    h, w = picture.shape
    x0, y0, x1, y1 = (round(v * s) for v, s in zip(box, (w, h, w, h), strict=True))
    pad = 14
    around = picture[max(y0 - pad, 0) : y1 + pad, max(x0 - pad, 0) : x1 + pad].astype(int)
    [place] = got.record["pages"]["1"]["places"]
    left, top, right, bottom = place["hidden"]
    assert not picture[top:bottom, left:right].any()
    if name != "on a dark ground":
        paper, out = np.median(picture), around.copy()
        out[max(top - max(y0 - pad, 0), 0) : bottom - max(y0 - pad, 0), max(left - max(x0 - pad, 0), 0) : right - max(x0 - pad, 0)] = paper  # fmt: skip
        long = slice(10, -10) if h > w else slice(None)
        assert np.count_nonzero(np.abs(out[:, long] - paper) > 60) < 12, "a letter of it is left beside the place"


def test_the_other_pages_keep_their_words_links_and_labels(tmp_path: Path) -> None:
    doc = typed(4)
    doc[0].insert_link(
        {"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(72, 160, 200, 175), "page": 3, "to": pymupdf.Point(0, 0)}
    )
    doc[1].insert_link(
        {"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 160, 200, 175), "uri": "https://example.com/"}
    )
    doc.set_toc([[1, "Exhibit A", 1], [2, "Letter", 2], [1, "Exhibit B", 4]])
    doc.set_page_labels([{"startpage": 0, "prefix": "A-", "style": "D", "firstpagenum": 1}])
    was = doc[0].get_text(), doc[1].get_pixmap().samples
    got = do(tmp_path, saved(doc), {"4": [{"find": SECRET, "why": WHY}]})
    with pymupdf.open("pdf", got.data) as new:
        assert (new[0].get_text(), new[1].get_pixmap().samples) == was and new[3].get_text() == ""
        assert new.get_toc() == [[1, "Exhibit A", 1], [2, "Letter", 2], [1, "Exhibit B", 4]]
        assert new.get_page_labels()[0]["prefix"] == "A-"
        assert new[0].get_links()[0]["page"] == 3 and new[1].get_links()[0]["uri"] == "https://example.com/"
        assert new[3].rect == pymupdf.Rect(0, 0, 612, 792)
    assert attacked(got.data) == [] and "Exhibit B" in got.said


def test_links_of_a_turned_page_stay_where_they_are(tmp_path: Path) -> None:
    doc = typed(2)
    doc[0].insert_link(
        {"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 160, 200, 175), "uri": "https://example.com/"}
    )
    doc[0].set_rotation(90)
    data = saved(doc)
    got = do(tmp_path, data, {"2": []})
    with pymupdf.open("pdf", data) as was, pymupdf.open("pdf", got.data) as new:
        assert new[0].get_links()[0]["from"] == was[0].get_links()[0]["from"]


def test_the_record_says_what_was_done_and_never_what_was_hidden(tmp_path: Path) -> None:
    got = do(tmp_path, saved(typed(2)), {"2": [{"find": SECRET, "why": WHY}], "1": []})
    record = got.record
    assert record["proof"] == "ok" and record["source"] == "Exhibits.pdf"
    assert record["source_sha256"] == hashlib.sha256((tmp_path / "Exhibits.pdf").read_bytes()).hexdigest()
    [place] = record["pages"]["2"]["places"]
    assert place["asked"] == "found by its words" and place["why"] == WHY and Path(place["close_up"]).is_file()
    assert record["pages"]["1"]["places"] == []
    assert SECRET not in json.dumps(record) + got.said
    assert np.asarray(Image.open(place["close_up"])).min() == 0


def test_a_second_place_hidden_later_keeps_the_first(tmp_path: Path) -> None:
    first = do(tmp_path, saved(typed(3)), {"3": [{"find": SECRET, "why": WHY}]})
    again = do(
        tmp_path,
        first.data,
        {"3": [{"box": [0.1, 0.24, 0.4, 0.26], "why": WHY}], "1": [{"find": "line 2 of", "why": WHY}]},
    )
    assert again.ok, again.said
    pages = again.record["pages"]
    assert [len(pages[n]["places"]) for n in ("1", "3")] == [1, 2] and attacked(again.data) == []
    assert pages["3"]["places"][0]["hidden"] == first.record["pages"]["3"]["places"][0]["hidden"]


def test_a_forms_answer_goes_and_the_others_still_print(tmp_path: Path) -> None:
    doc = made.form()
    got = do(tmp_path, saved(doc), {"1": [{"find": "An invented answer, 3", "why": WHY}]})
    assert got.ok and "fill-in fields" in got.said
    two = made.form()
    two.insert_pdf(typed(1))
    got = do(tmp_path, saved(two), {"2": [{"find": SECRET, "why": WHY}]})
    with pymupdf.open("pdf", got.data) as new:
        assert "An invented answer, 3" in new[0].get_text() and not list(new[0].widgets())
    assert attacked(got.data) == []


def test_colour_stays_where_the_page_has_it_and_not_where_it_has_none(tmp_path: Path) -> None:
    def spaces(doc: Any) -> int:
        with pymupdf.open("pdf", do(tmp_path, saved(doc), {"1": []}).data) as new:
            return int(new.extract_image(new[0].get_images()[0][0])["colorspace"])

    blue = typed()
    blue[0].insert_text((300, 600), "signed in blue", color=(0.1, 0.1, 0.8))
    assert spaces(typed()) == 1 and spaces(scanned(made.picture(mode="RGB"))) == 1 and spaces(blue) == 3


def test_the_same_words_elsewhere_are_named_by_page_and_never_said(tmp_path: Path) -> None:
    doc = typed(2)
    doc[0].insert_text((300, 700), f"footer {SECRET}")
    doc.set_toc([[1, f"No. {SECRET}", 1]])
    got = do(tmp_path, saved(doc), {"2": [{"find": SECRET, "why": WHY}]})
    assert "still on page 1," in got.said and "a bookmark" in got.said


# -- the size is worked out from the line --------------------------------------------------------------------------------

LINES = {"above": 100.0, "hidden": 116.0, "below": 132.0}  # each line's baseline, a line of print apart


def close(kind: str, words: str) -> bytes:
    """Three close lines of an invented page, typed or scanned, all as long."""
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    for name, y in LINES.items():
        page.insert_text((72, y), words if name == "hidden" else "The line of others, jug quay", fontsize=12)
    if kind == "typed":
        return saved(doc)
    pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    doc.close()
    return saved(scanned(Image.frombytes("L", (pix.w, pix.h), pix.samples), ocr=""))


@pytest.mark.parametrize("tall", [1.0, 3.0, 6.0, 11.0])
@pytest.mark.parametrize("off", [-3.0, 0.0, 2.0], ids=["high", "middle", "low"])
@pytest.mark.parametrize("words", ["fig jay", "900-12-3456", "iiiii", "\u00c9l\u00e8ve \u00fc\u00f6", "a:b;c=d"])
@pytest.mark.parametrize("kind", ["typed", "scanned"])
def test_a_place_too_short_is_made_the_whole_height_of_its_line_and_no_more(
    kind: str, words: str, off: float, tall: float, tmp_path: Path
) -> None:
    """A bar too low for its line leaves parts of the letters showing beside it."""
    x0, x1, y = 71.0, 72 + pymupdf.get_text_length(words, fontsize=12) + 1, LINES["hidden"] - 3.5 + off
    got = do(tmp_path, close(kind, words), {"1": [{"box": share((x0, y - tall / 2, x1, y + tall / 2)), "why": WHY}]})
    assert got.ok, got.said
    [place] = got.record["pages"]["1"]["places"]
    left, top, right, bottom = place["hidden"]
    [picture] = pictures(got.data)
    assert not picture[top:bottom, left:right].any()
    beside = picture.copy()
    beside[top:bottom, left:right] = 255  # and what is left round the place is paper
    rows = slice(round((LINES["hidden"] - 11.5) * DOTS), round((LINES["hidden"] + 3.5) * DOTS))
    assert beside[rows, round(x0 * DOTS) : round(x1 * DOTS)].min() > 200, "a part of the line shows beside the place"
    (tmp_path / "others").mkdir()
    [others] = pictures(do(tmp_path / "others", close(kind, ""), {"1": []}).data)
    assert others[top:bottom, left:right].min() > 200, "the line above or below is touched"


@pytest.mark.parametrize("size", [7, 10, 16, 24])
@pytest.mark.parametrize("lean", [0.0, 0.6, -0.6], ids=["straight", "leaning", "leaning back"])
def test_print_of_any_size_on_a_page_scanned_a_little_askew(size: int, lean: float, tmp_path: Path) -> None:
    """A thread through the middle of the words is asked for; none of their dots is left beside the place."""
    im, words = Image.new("L", (1700, 2200), 255), "Riley fig, 900"
    ImageDraw.Draw(im).text((400, 1000), words, font=made.font(size * DOTS), fill=0)
    im = im.rotate(lean, resample=Image.Resampling.BICUBIC, fillcolor=255)
    rows, columns = np.nonzero(np.asarray(im) < 128)
    y, x0, x1 = float(rows.mean()), columns.min() - 3, columns.max() + 4
    box = [x0 / 1700, (y - 4) / 2200, x1 / 1700, (y + 4) / 2200]
    got = do(tmp_path, saved(scanned(im, ocr="")), {"1": [{"box": box, "why": WHY}]})
    assert got.ok, got.said
    left, top, right, bottom = got.record["pages"]["1"]["places"][0]["hidden"]
    rest = pictures(got.data)[0].copy()
    rest[top:bottom, left:right] = 255
    assert rest.min() > 200


@pytest.mark.parametrize("share_of", [0.3, 0.5, 0.7])
def test_a_bar_already_painted_too_low_for_its_line_is_put_right(share_of: float, tmp_path: Path) -> None:
    """A bar in the picture itself, the tops and feet of the digits beside it."""
    data = saved(scanned(struck(made.picture(), share_of), ocr=""))
    half = PLACE.height * share_of / 2
    middle_y = (PLACE.y0 + PLACE.y1) / 2 + 0.5
    box = share((PLACE.x0 - 3, middle_y - half, PLACE.x1 + 3, middle_y + half))
    got = do(tmp_path, data, {"1": [{"box": box, "why": WHY}]})
    assert got.ok, got.said
    left, top, right, bottom = got.record["pages"]["1"]["places"][0]["hidden"]
    rest = pictures(got.data)[0].copy()
    rest[top:bottom, left:right] = 255
    assert rest[round(136 * DOTS) : round(160 * DOTS), round(98 * DOTS) : round(200 * DOTS)].min() > 200


def test_what_is_to_stay_of_a_number_stays(tmp_path: Path) -> None:
    """FALSIFIER: grow to the whole word, and the last four digits, which a rule may let show, go too."""
    data = saved(typed())
    got = do(tmp_path, data, {"1": [{"find": SECRET[:7], "why": WHY}]})
    left, top, right, bottom = got.record["pages"]["1"]["places"][0]["hidden"]
    end = (PLACE.x0 + pymupdf.get_text_length(SECRET, fontsize=12)) * DOTS
    assert right < end - 40 and (pictures(got.data)[0][top:bottom, right : round(end)] < 100).sum() > 100


def test_a_place_where_nothing_is_written_is_painted_as_asked(tmp_path: Path) -> None:
    got = do(tmp_path, saved(scanned()), {"1": [{"box": [0.6, 0.8, 0.8, 0.82], "why": WHY}]})
    assert got.ok, got.said
    x0, y0, x1, y1 = got.record["pages"]["1"]["places"][0]["hidden"]
    assert abs(x0 - 1020) < 8 and abs(y0 - 1760) < 8 and abs(x1 - 1360) < 8 and abs(y1 - 1804) < 8


def test_each_close_up_holds_its_place_whole_with_the_lines_about_it(tmp_path: Path) -> None:
    places = [{"box": share(PLACE), "why": WHY}, {"box": [0.12, 0.31, 0.3, 0.32], "why": WHY}]
    got = do(tmp_path, saved(scanned()), {"1": places})
    [picture] = pictures(got.data)
    kept = got.record["pages"]["1"]["places"]
    assert len({p["close_up"] for p in kept}) == 2
    assert len({p["printed"] for p in kept} | {p["close_up"] for p in kept}) == 4
    for near, p in ((np.asarray(Image.open(p[at]).convert("L")), p) for p in kept for at in ("close_up", "printed")):
        x0, y0, x1, y1 = p["hidden"]
        assert near.shape[0] >= 3 * (y1 - y0) and near.shape[1] >= (x1 - x0) + min(x0, 400)
        up = y0 - max(y0 - max(2 * (y1 - y0), 60), 0)
        left = min(x0, 400)
        assert near[up + 2 : up + y1 - y0 - 2, left + 2 : left + x1 - x0 - 2].max() < 40, "the place is there, whole"
        for at in (up - 4, up + y1 - y0 + 4):  # and just past it is what the page has there
            row = picture[y0 - up + at, max(x0 - 400, 0) : max(x0 - 400, 0) + near.shape[1]].astype(int)
            assert min(np.mean(np.abs(near[at + d, : row.size] - row) > 90) for d in (-1, 0, 1)) < 0.02


def test_the_new_file_is_another_and_the_paper_it_was_made_from_is_as_it_was(tmp_path: Path) -> None:
    data = saved(typed(2))
    got = do(tmp_path, data, {"2": [{"find": SECRET, "why": WHY}]})
    assert (tmp_path / "Exhibits.pdf").read_bytes() == data != got.data and got.data.count(b"startxref") == 1


# -- a bar somebody else put on top --------------------------------------------------------------------------------------

BARS = ["a drawing", "a picture", "a note"]
BENEATH: dict[str, Callable[[], Any]] = {n: f for n, f in SCANS.items() if "turned" not in n and "upside" not in n}


def looked(home: Path, data: bytes, places: Any) -> tuple[str, dict[str, list[np.ndarray]]]:
    (home / "Exhibits.pdf").write_bytes(data)
    (home / "places.json").write_text(json.dumps({"pages": places}))
    said = list[str]()
    assert hidden.look(home, home / "Exhibits.pdf", home / "places.json", said.append), said
    assert (home / "Exhibits.pdf").read_bytes() == data
    out: dict[str, list[np.ndarray]] = {"prints": [], "holds": []}
    for at in sorted((home / "close-ups").iterdir()):
        out["prints" if "as it prints" in at.name else "holds"].append(np.asarray(Image.open(at).convert("L")))
    return "\n".join(said), out


def alike(a: np.ndarray, b: np.ndarray) -> bool:
    small = [np.asarray(Image.fromarray(v).resize((160, 60), Image.Resampling.BOX)).astype(int) for v in (a, b)]
    return bool(np.abs(small[0] - small[1]).mean() < 4 and small[0].std() > 10)


def written_in(view: np.ndarray, at: Any = PLACE) -> int:
    """How often a row across the middle of the place turns from paper to ink: digits do many times, a bar never."""
    h, w = view.shape
    clip = (pymupdf.Rect(at) + (-144, -max(2 * at.height, 22), 144, max(2 * at.height, 22))) & (0, 0, 612, 792)
    row = round((at.y0 + 0.5 * at.height - clip.y0) / clip.height * h)
    x0, x1 = (round((x - clip.x0) / clip.width * w) for x in (at.x0 - 2, at.x1 - 4))
    return int(np.count_nonzero(np.diff((view[row, x0:x1] < 128).astype(int))))


@pytest.mark.parametrize("by", BARS)
@pytest.mark.parametrize("name", BENEATH)
def test_a_number_whole_under_a_bar_on_top_is_seen_in_the_file_and_not_in_the_print(
    name: str, by: str, tmp_path: Path
) -> None:
    """A picture of the page, and a bar laid over it as a thing of its own."""
    said, got = looked(tmp_path, saved(made.covered(BENEATH[name](), by)), {"1": [{"box": share(PLACE)}]})
    assert [written_in(v) for v in got["prints"]] == [0]
    assert max(written_in(v) for v in got["holds"]) >= 8, "the number under the bar can be read"
    assert SECRET not in said


@pytest.mark.parametrize("by", BARS)
@pytest.mark.parametrize("name", BENEATH)
def test_a_page_with_a_bar_on_top_comes_out_as_the_one_painted_picture(name: str, by: str, tmp_path: Path) -> None:
    got = do(tmp_path, saved(made.covered(BENEATH[name](), by)), {"1": [{"box": share(PLACE), "why": WHY}]})
    assert got.ok, got.said
    with pymupdf.open("pdf", got.data) as new:
        page = new[0]
        assert [kind for kind, _box in page.get_bboxlog()] == ["fill-image"] and len(page.get_images(full=True)) == 1
        assert not page.get_drawings() and not page.get_text().strip() and not list(page.annots())
    [picture] = pictures(got.data)  # of every picture in the file, drawn or not
    left, top, right, bottom = got.record["pages"]["1"]["places"][0]["hidden"]
    assert not picture[top:bottom, left:right].any() and attacked(got.data) == []
    (tmp_path / "after").mkdir()
    said, seen = looked(tmp_path / "after", got.data, {"1": [{"box": share(PLACE)}]})
    assert [written_in(v) for v in seen["prints"] + seen["holds"]] == [0, 0] and "copied out" not in said


@pytest.mark.parametrize("by", [0, 90, 180, 270])
def test_a_place_of_a_turned_page_is_looked_at_as_the_page_is_shown(by: int, tmp_path: Path) -> None:
    doc = turned(scanned(ocr=""), by)
    box = share(PLACE, doc[0])
    _said, got = looked(tmp_path, saved(doc), {"1": [{"box": box}]})
    [prints], [holds] = got["prints"], got["holds"]
    assert alike(prints, holds) and not alike(prints, holds[::-1])


def test_a_page_cut_to_its_middle_is_looked_at_where_it_is_shown(tmp_path: Path) -> None:
    doc = scanned(ocr="")
    doc[0].set_cropbox(pymupdf.Rect(50, 90, 560, 700))
    r = pymupdf.Rect(PLACE) - (50, 90, 50, 90)
    _said, got = looked(tmp_path, saved(doc), {"1": [{"box": [r.x0 / 510, r.y0 / 610, r.x1 / 510, r.y1 / 610]}]})
    [prints], [holds] = got["prints"], got["holds"]
    assert alike(prints, holds)


def test_words_under_a_bar_are_said_to_be_there_and_never_what_they_are(tmp_path: Path) -> None:
    said, got = looked(tmp_path, saved(made.covered(typed())), {"1": [{"box": share(PLACE)}]})
    assert "copied out" in said and "No picture" in said and SECRET not in said and not got["holds"]


def test_a_place_asked_to_be_looked_at_wrongly_is_said(tmp_path: Path) -> None:
    (tmp_path / "a.pdf").write_bytes(saved(typed()))
    (tmp_path / "p.json").write_text('{"pages": {"4": []}}')
    said = list[str]()
    assert not hidden.look(tmp_path, tmp_path / "a.pdf", tmp_path / "p.json", said.append) and "no page 4" in said[0]


def strokes() -> Any:
    """The number drawn as lines and nothing else: no text, no picture."""
    doc = typed(secret="")
    for n in range(8):
        x = PLACE.x0 + 10 * n
        doc[0].draw_polyline([(x, 142), (x + 6, 142), (x, 147), (x + 6, 147), (x, 153)], width=1.2)
    return doc


HELD: dict[str, Callable[[], Any]] = {
    "text": typed,
    "text under a bar": lambda: made.covered(typed()),
    "lines": strokes,
    "a picture": lambda: scanned(ocr=""),
    "a picture with its words": scanned,
}


@pytest.mark.parametrize("name", HELD)
def test_whatever_the_page_held_there_only_the_painted_picture_is_left(name: str, tmp_path: Path) -> None:
    before = HELD[name]()
    assert (SECRET in before[0].get_text()) == (name not in ("lines", "a picture"))
    first = typed()
    first.insert_pdf(before)  # and the page before it is not touched
    got = do(tmp_path, saved(first), {"2": [{"box": share(PLACE), "why": WHY}]})
    assert got.ok, got.said
    with pymupdf.open("pdf", got.data) as new:
        assert SECRET in new[0].get_text() and not new[0].get_images()
        assert new[1].get_text().strip() == "" and not new[1].get_drawings() and not new[1].search_for(SECRET[-4:])
        assert [kind for kind, _box in new[1].get_bboxlog()] == ["fill-image"]
        new.delete_page(0)
        alone = bytes(new.tobytes(garbage=3))
    assert attacked(alone) == [] and len(pictures(got.data)) == 1
    [place] = got.record["pages"]["2"]["places"]
    for at in ("printed", "close_up"):
        assert written_in(np.asarray(Image.open(place[at]).convert("L"))) == 0


# -- what is not done ---------------------------------------------------------------------------------------------------


def beside(text: str) -> Any:
    """A scan with ink that crosses the place's edge for far longer than a letter: a line drawn by hand, a stamp."""
    im = made.picture()
    ImageDraw.Draw(im).line([(300, 250), (330, 420), (300, 560), (340, 700)], fill=0, width=5)
    return scanned(im, ocr=text)


def test_a_place_that_cuts_something_is_refused_with_a_way_out(tmp_path: Path) -> None:
    box = share(PLACE)
    got = do(tmp_path, saved(beside("")), {"1": [{"box": box, "why": WHY}]})
    assert not got.ok and "cut by its edge" in got.said and '"cuts"' in got.said
    assert not (tmp_path / "hidden").exists()
    got = do(tmp_path, saved(beside("")), {"1": [{"box": box, "why": WHY, "cuts": "a line drawn by hand"}]})
    assert got.ok and got.record["pages"]["1"]["places"][0]["cuts"] == "a line drawn by hand"


@pytest.mark.parametrize(
    ("pages", "said"),
    [
        ("not json", "not as asked for"),
        ({}, "names no page"),
        ({"9": []}, "there is no page 9"),
        ({"1": [{"why": WHY}]}, '"box" or the words'),
        ({"1": [{"box": [0.1, 0.1, 0.2, 0.2]}]}, "reason"),
        ({"1": [{"box": [100, 140, 190, 156], "why": WHY}]}, "from 0 to 1"),
        ({"1": [{"box": [0.2, 0.2, 0.1, 0.3], "why": WHY}]}, "from 0 to 1"),
        ({"1": [{"find": "900-99-9999", "why": WHY}]}, "not in the page's text"),
        ({"1": [{"find": SECRET, "why": f"hide {SECRET}"}]}, "never the detail"),
    ],
)
def test_what_is_asked_wrongly_makes_nothing_and_says_how_to_ask(pages: Any, said: str, tmp_path: Path) -> None:
    got = do(tmp_path, saved(typed()), pages)
    assert not got.ok and said in got.said and SECRET not in got.said and not (tmp_path / "hidden").exists()


def test_words_kept_away_from_their_picture_are_not_taken_for_the_place(tmp_path: Path) -> None:
    doc = scanned(ocr="")
    doc[0].insert_text((400, 60), SECRET, fontsize=12, render_mode=3)
    got = do(tmp_path, saved(doc), {"1": [{"find": SECRET, "why": WHY}]})
    assert not got.ok and "Give a box" in got.said


def test_a_locked_file_and_one_that_is_no_pdf_are_refused(tmp_path: Path) -> None:
    locked = bytes(typed().tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y"))
    for data in (locked, b"no pdf at all", made.packed(made.picture(), "PNG")):
        assert "does not open" in do(tmp_path, data, {"1": []}).said


# -- the proof can fail ---------------------------------------------------------------------------------------------------


def _again(data: bytes, do: Callable[[Any], object]) -> bytes:
    with pymupdf.open("pdf", data) as doc:
        do(doc)
        return bytes(doc.tobytes(garbage=3))


def _white_corner(doc: Any) -> None:
    x = doc[0].get_images()[0][0]
    pix = pymupdf.Pixmap(doc, x)
    pix.set_rect(pymupdf.IRect(300, 400, 303, 403), (255,))
    doc[0].replace_image(x, pixmap=pix)


@pytest.mark.parametrize(
    "spoil",
    [
        lambda d: d[0].insert_text((100, 153), SECRET, render_mode=3),
        lambda d: d[0].draw_rect((90, 130, 200, 160), fill=(0, 0, 0)),
        lambda d: d[0].add_text_annot((300, 300), SECRET),
        lambda d: d[0].insert_image((0, 0, 50, 50), stream=made.packed(made.picture())),
        _white_corner,
    ],
)
def test_the_proof_fails_on_a_file_spoiled_after(spoil: Any, tmp_path: Path) -> None:
    got = do(tmp_path, saved(scanned()), {"1": [{"box": share(PLACE), "why": WHY}]})
    assert hide.unproven(got.data, got.record) == []
    assert hide.unproven(_again(got.data, spoil), got.record)


def test_the_proof_fails_on_a_place_that_cuts_the_digits(tmp_path: Path, monkeypatch: Any) -> None:
    """FALSIFIER: leave the place as it was asked, a strip through the digits, and nothing may be made."""
    monkeypatch.setattr(hide, "grown", lambda _ink, box, _line: (box, True))
    got = do(tmp_path, saved(scanned()), {"1": [{"box": share(middle(PLACE, 0.3)), "why": WHY}]})
    assert not got.ok and "cuts a letter" in got.said and not (tmp_path / "hidden").exists()
