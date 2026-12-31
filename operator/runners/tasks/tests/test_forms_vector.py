"""A served form retyped in Word is read from its drawn lines, at $0 (``forms/vector.py``).

The shape (2026-11-30; cause 8 of the 12-02 list): every box and every X is a
vector stroke, but each box sits 10 to 40 pt from where the official form puts
it, by its own amount, so the pixel read registers no page and the set was held
for SMD. The fixture is built to that recipe: the official form's boxes, each
moved by its own offset, labelled by the number to its right, the marked ones
crossed by two thin diagonal strokes. Every value here is invented.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from tasks.drafting.forms import checkbox, read_stage, vector
from tasks.drafting.forms.catalog import load

from test_forms_box_read import WANT, Door, _task, _reply

REV = "Rev. January 1, 2024"
MARKED = {*WANT, "4(a)(1)"}


def _label(key: str) -> str:
    return {"4(a)(1)": "(1)", "4(a)(2)": "(2)"}.get(key, key)


def word_form(tmp: Path, marked: set[str] = MARKED, *, drop: str = "", extra_page: int = -1, slash: str = "",
              vee: str = "") -> Path:  # fmt: skip
    """A DISC-001 retyped in Word: eight form pages and a proof of service page."""
    cat = load()
    doc = pymupdf.open()
    geo = checkbox.geometry(cat)
    for _ in range(8):
        doc.new_page(width=612, height=792)
    for n in range(8):
        page = doc[n]
        page.insert_text((40, 770), f"DISC-001 [{REV}]", fontsize=7)
        page.insert_text((520, 770), f"Page {n + 1} of 8", fontsize=7)
        if n == extra_page:  # a stray box-sized square with no number beside it
            page.draw_rect(pymupdf.Rect(300, 60, 309.4, 69.4), color=(0, 0, 0), width=0.72)
            page.insert_text((312, 68), "Note", fontsize=8)
    for i, (key, box) in enumerate(sorted(geo.items())):
        if key == drop:
            continue
        x0, y0 = box.rect[0], box.rect[1] - (10 + (i * 7) % 31)  # each box moved by its own amount
        r = pymupdf.Rect(x0, y0, x0 + 9.4, y0 + 9.4)
        page = doc[box.page]
        page.draw_rect(r, color=(0, 0, 0), width=0.72)
        page.insert_text((r.x1 + 3, r.y1 - 1.5), _label(key), fontsize=8)
        if key in marked:
            page.draw_line(r.tl, r.br, color=(0, 0, 0), width=0.48)
            page.draw_line(r.bl, r.tr, color=(0, 0, 0), width=0.48)
        elif key == slash:  # one stroke only: not an X
            page.draw_line(r.bl, r.tr, color=(0, 0, 0), width=0.48)
        elif key == vee:  # a check: a short leg down, a long leg up
            low = pymupdf.Point(r.x0 + 3.5, r.y1 - 1)
            page.draw_polyline([pymupdf.Point(r.x0 + 1.2, r.y1 - 3.6), low, pymupdf.Point(r.x1 - 0.5, r.y0 + 0.5)],
                               color=(0, 0, 0), width=0.48)  # fmt: skip
    pos = doc.new_page(width=612, height=792)
    pos.insert_text((72, 72), "PROOF OF SERVICE", fontsize=12)
    out = tmp / "form.pdf"
    doc.save(str(out))
    return out


def _checked(px: checkbox.PixelRead) -> set[str]:
    return set(px.checked())


def test_the_pixel_read_cannot_read_a_word_retyped_form(tmp_path: Path) -> None:
    """The falsifier: the boxes are where the reflow put them, so no page registers."""
    pdf = word_form(tmp_path)
    px = checkbox.pixel_read(checkbox.form_pages(pdf.read_bytes()), cat=load())
    assert px.unreadable_pages == tuple(range(8)) and not px.checked()


def test_the_drawn_lines_read_every_page_and_exactly_the_marked_boxes(tmp_path: Path) -> None:
    px = vector.vector_read(word_form(tmp_path), load())
    assert px.unreadable_pages == () and _checked(px) == MARKED
    assert set(px.ratios) == set(checkbox.geometry(load()))  # every box, once


def test_the_finders_count_and_the_replay_read_the_drawn_lines(tmp_path: Path) -> None:
    """``read_stage.pixel_read`` is what the finder counts with (``served_papers._pixel``)
    and the replay's form-read stage: it now returns the marked numbers."""
    got = read_stage.pixel_read(word_form(tmp_path))
    assert set(got["checked"]) == set(WANT) and got["definition_boxes"] == ["4(a)(1)"]
    assert got["unreadable_pages"] == []


def test_a_page_missing_a_box_is_left_unread_never_guessed(tmp_path: Path) -> None:
    geo = checkbox.geometry(load())
    px = vector.vector_read(word_form(tmp_path, drop="6.4"), load())
    assert px.unreadable_pages == (geo["6.4"].page,)
    same_page = {k for k in MARKED if geo[k].page == geo["6.4"].page}
    assert "6.4" not in px.ratios and _checked(px) == MARKED - same_page  # the whole page is unread


def test_a_page_with_a_box_no_number_names_is_left_unread(tmp_path: Path) -> None:
    px = vector.vector_read(word_form(tmp_path, extra_page=3), load())
    assert px.unreadable_pages == (3,)


def test_one_stroke_in_a_box_leaves_its_page_unread_never_guessed(tmp_path: Path) -> None:
    """One slash is neither an X nor blank: code cannot settle it, the box read does."""
    geo = checkbox.geometry(load())
    px = vector.vector_read(word_form(tmp_path, slash="17.1"), load())
    assert px.unreadable_pages == (geo["17.1"].page,) and "17.1" not in px.ratios


def test_a_check_drawn_as_a_v_is_a_mark(tmp_path: Path) -> None:
    """A check of two strokes, its short leg under half the box (2026-12-02 review)."""
    px = vector.vector_read(word_form(tmp_path, vee="17.1"), load())
    assert px.unreadable_pages == () and _checked(px) == MARKED | {"17.1"}


def test_fill_takes_only_the_pages_the_pixel_read_could_not_register(tmp_path: Path) -> None:
    pdf = word_form(tmp_path)
    cat = load()
    page0 = {k for k, b in checkbox.geometry(cat).items() if b.page == 0}
    registered = checkbox.PixelRead({k: 0.0 for k in page0}, tuple(range(1, 8)))  # page 1 read as all blank
    got = vector.fill(registered, pdf, cat)
    assert got.unreadable_pages == () and all(got.ratios[k] == 0.0 for k in page0)  # page 1 kept as read
    assert _checked(got) == {k for k in MARKED if checkbox.geometry(cat)[k].page != 0}
    assert vector.fill(registered, None, cat) is registered  # no file: unchanged
    assert vector.fill(registered, tmp_path / "missing.pdf", cat) is registered  # unopenable: unchanged


def test_the_read_stage_agrees_from_the_drawn_lines_with_no_picture_read(tmp_path: Path) -> None:
    """The two readers and the drawn-line read agree: the set is read, at no cost
    beyond the two reads it always had, and the box read never runs."""
    pdf = word_form(tmp_path)
    door = Door([_reply(WANT), _reply(WANT)], MARKED)
    got = read_stage.read_served_form(pdf, _task(tmp_path), 0, door, "model-x", encode=lambda _i: b"png")
    assert got == WANT and door.calls == list(read_stage.STAGES)
    (record,) = read_stage.records(tmp_path).values()
    assert record["boxes"] is None and record["pixel"]["unreadable_pages"] == []
    assert record["seen"]["ratios"]["2.1"] == 1.0  # what the $0 reads saw is kept in the record


def test_the_finder_counts_the_form_from_the_drawn_lines_so_it_is_never_held(tmp_path: Path) -> None:
    """``served_papers.form_checked`` counts through the same read: the finder's
    count is the marked numbers, so the set is not held at all."""
    from tasks.drafting import served_papers

    pdf = word_form(tmp_path)
    got = served_papers._pixel(str(pdf), None)
    assert got is not None and set(got[0]) == set(WANT) and got[1] == REV


def test_the_plan_stage_reads_a_word_retyped_form_and_the_set_is_the_operators(tmp_path: Path) -> None:
    """Where the shifted-box hold happened (2026-12-02, main): the plan stage's
    ``read_found`` (``served_plan._find_served``). The drawn-line read is its third
    read, so both readers and it agree and ``served.json`` carries the checks.
    FALSIFIER: without ``vector.fill`` every page is unregistered, the box read
    runs, and this door answers it nothing (the set is held)."""
    import json

    pdf = word_form(tmp_path)
    data, jd = tmp_path / "data", _task(tmp_path)
    data.mkdir()
    (data / "corpus.json").write_text(json.dumps([{"id": "f1", "path": str(pdf)}]))
    door = Door([_reply(WANT), _reply(WANT)], MARKED)
    done = read_stage.read_found(data, jd, door, "model-x", by_operator=True, log=lambda _m: None)
    s = json.loads((jd / "served.json").read_text())["sets"][0]
    assert done == [0] and s["checked"] == WANT and door.calls == list(read_stage.STAGES)


def test_a_partial_read_gives_the_finder_no_count(tmp_path: Path) -> None:
    """A page left unread makes the count partial: the finder takes none, the set
    is held for its count, and the read stage settles every page (2026-12-02 review)."""
    from tasks.drafting import served_papers

    assert served_papers._pixel(str(word_form(tmp_path, drop="6.4")), None) is None


def test_a_model_with_no_rate_holds_the_set_never_crashes_the_task(tmp_path: Path) -> None:
    from tasks.budget import BudgetError
    from tasks.drafting.outcome import DraftingFailed

    def price(_stage: str, _tin: int, _tout: int) -> None:
        raise BudgetError("model 'model-x' has no row")

    door = Door([_reply(WANT), _reply(WANT)], MARKED)
    with pytest.raises(DraftingFailed, match="form_unconfirmed"):
        read_stage.read_served_form(word_form(tmp_path), _task(tmp_path), 0, door, "model-x",
                                    encode=lambda _i: b"png", price=price)  # fmt: skip
    assert door.calls == []  # nothing paid
