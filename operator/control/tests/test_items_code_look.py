"""How the files look: the example's layout, the tables on the pages and the firm's cover. All invented."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from control import checklist_run as cr
from control import code_items
from control.items import code_look
from control.tests.test_items_code_result import ROW, Desk
from control.tests.test_items_code_result import desk as desk
from control.tests.test_items_code_words import table
from control.tests.test_supervisor import docx


def pdf(*pages: Sequence[str], size: float = 12, at: tuple[float, float] = (72, 100), rule: bool = False) -> bytes:
    """A PDF of these pages, each its lines."""
    import pymupdf

    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page(width=612, height=792)
        for n, line in enumerate(lines):
            page.insert_text((at[0], at[1] + n * 40), line, fontsize=size)
        if rule:
            page.draw_line((72, 700), (540, 700))
    return doc.tobytes()


# -- layout ----------------------------------------------------------------------------------------------------


def para(text: str, font: str = "Georgia", half_points: int = 24, more: str = "") -> str:
    look = f'<w:rPr><w:rFonts w:ascii="{font}"/><w:sz w:val="{half_points}"/></w:rPr>'
    return f"<w:p><w:pPr>{more}</w:pPr><w:r>{look}<w:t>{text}</w:t></w:r></w:p>"


def sheet(left: int = 1440) -> str:
    return f'<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:bottom="1440" w:left="{left}" w:right="1440"/></w:sectPr>'


def laid(desk: Desk, mine: str) -> None:
    path = desk.lay("library/letters/examples/one.docx", docx(raw=para("The sloop is red.") + sheet()))
    said = str(path.relative_to(desk.home))
    desk.file("Boat letter.docx", docx(raw=mine), {"examples": [said], "starting": said})


def test_a_letter_laid_as_the_example_is(desk: Desk) -> None:
    laid(desk, para("The boat is grey.") + para("So are the oars.") + sheet())
    assert desk.ok(code_items.layout)


@pytest.mark.parametrize("mine", [para("Grey.", "Papyrus") + sheet(), para("Grey.") + sheet(720), para("Grey.", half_points=20) + sheet()])  # fmt: skip
def test_letters_or_a_page_the_example_has_not(desk: Desk, mine: str) -> None:
    laid(desk, mine)
    assert desk.wrong(code_items.layout) == ["Boat letter.docx"]


def test_what_code_cannot_settle_is_passed_on(desk: Desk) -> None:
    laid(desk, para("The boat is grey.") + para("In the middle.", more='<w:jc w:val="center"/>') + sheet())
    (found,) = desk.says(code_items.layout)
    assert (found.status, found.code, found.place) == ("not_verified", "code_cannot_settle", "P2")
    assert "center" in found.why


def test_no_example_and_an_example_not_said(desk: Desk) -> None:
    desk.file("Boat letter.docx", docx("The boat is grey."))
    assert [f.code for f in desk.says(code_items.layout)] == ["empty_shelf"]
    laid(desk, para("The boat is grey.") + sheet())
    del desk.built["files"][1]["starting"]
    desk.built["files"].pop(0)
    desk.result["files"].pop(0)
    assert desk.wrong(code_items.layout) == ["Boat letter.docx"]


def test_a_new_version_whose_copy_was_not_fetched_is_told_to_fetch_it(desk: Desk) -> None:
    desk.file("Boat letter.docx", docx(raw=para("The boat is blue.") + sheet()), revises="f1")
    assert [f.why for f in desk.says(code_items.layout) if "Fetch it" in f.why]


def test_a_new_version_is_held_to_the_live_copy(desk: Desk) -> None:
    desk.lay("case-files/files/f1 Boat letter.docx", docx(raw=para("The boat is grey.", "Papyrus") + sheet()))
    desk.file("Boat letter.docx", docx(raw=para("The boat is blue.", "Papyrus") + sheet()), revises="f1")
    assert desk.ok(code_items.layout)
    desk.lay("work/Boat letter.docx", docx(raw=para("The boat is blue.") + sheet()))
    assert desk.wrong(code_items.layout) == ["Boat letter.docx"]


# -- tables ----------------------------------------------------------------------------------------------------

ROWS = (("Oar", "blue"), ("Mainsail", "white"), ("Anchor", "black"))


def test_a_row_on_no_page(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("lxml")
    desk.file("List.docx", docx("What came with the boat:", raw=table(*ROWS)))
    shown = "What came with the boat:\nOar blue\nMainsail white\nAnchor black"
    monkeypatch.setattr(code_look, "rendered", lambda _by, _data: [shown])
    assert desk.ok(code_items.table_rows)
    monkeypatch.setattr(code_look, "rendered", lambda _by, _data: [shown.replace("Mainsail white", "")])
    assert [(f.status, f.place) for f in desk.says(code_items.table_rows)] == [("broken", "table 1")]
    monkeypatch.setattr(code_look, "rendered", lambda _by, _data: ["???"])
    assert [f.code for f in desk.says(code_items.table_rows)] == ["code_cannot_settle"]


def test_pages_that_could_not_be_printed_are_never_met(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(code_look, "rendered", lambda _by, _data: None)
    desk.file("Letter.docx", docx("No table here."))
    assert desk.ok(code_items.table_rows)
    desk.file("List.docx", docx("What came:", raw=table(*ROWS)))
    with pytest.raises(cr.Fault):
        code_items.table_rows(desk.ctx(), ROW)


# -- covers ----------------------------------------------------------------------------------------------------


def firms(desk: Desk, cover: bytes, mark: str = "7") -> None:
    desk.lay("library/letters/others/set.pdf", cover)
    desk.built["cover"] = {"path": "library/letters/others/set.pdf", "page": 1, "mark": mark}


def test_a_cover_like_the_firms(desk: Desk) -> None:
    pytest.importorskip("pymupdf")
    firms(desk, pdf(["Attachment 7"], ["A page"], size=30, rule=True))
    desk.exhibit("Attachment 1.pdf", pdf(["Attachment 1"], ["The boat"], size=30, rule=True), "1")
    assert desk.ok(code_items.exhibit_covers)


def test_covers_not_the_firms(desk: Desk) -> None:
    pytest.importorskip("pymupdf")
    firms(desk, pdf(["Attachment 7"], size=30))
    for n, bad in enumerate(
        (
            pdf(["The boat log"], size=30),  # none at all
            pdf(["EXHIBIT 1"], size=30),
            pdf(["Attachment 1"], size=14),
            pdf(["Attachment 1"], size=30, at=(72, 400)),
            pdf(["Attachment 1"], size=30, rule=True),
            pdf(["Attachment 1", "Boat log"], size=30),
        )
    ):
        desk.exhibit(f"{n}.pdf", bad, "1")
    assert desk.wrong(code_items.exhibit_covers) == [f"{n}.pdf" for n in range(6)]


def test_no_cover_on_the_shelf_is_never_met(desk: Desk) -> None:
    pytest.importorskip("pymupdf")
    desk.exhibit("Attachment 1.pdf", pdf(["Attachment 1"], size=30), "1")
    (found,) = desk.says(code_items.exhibit_covers)
    assert (found.status, found.code) == ("not_verified", "empty_shelf")
    assert "Attachment 1" in found.why


def test_one_put_together_by_hand_is_sent_back(desk: Desk) -> None:
    pytest.importorskip("pymupdf")
    path = desk.exhibit("Attachment 1.pdf", pdf(["Attachment 1"], size=30), "1")
    path.write_bytes(pdf(["Attachment 1"], ["Another page"], size=30))
    assert desk.wrong(code_items.exhibit_covers) == ["Attachment 1.pdf"]
    desk.built["files"].clear()
    assert desk.wrong(code_items.exhibit_covers) == ["Attachment 1.pdf"]


def test_a_cover_outside_the_library_is_no_example(desk: Desk) -> None:
    pytest.importorskip("pymupdf")
    desk.exhibit("Attachment 1.pdf", pdf(["Attachment 1"]), "1")
    desk.built["cover"] = {"path": "work/Attachment 1.pdf", "page": 1, "mark": "1"}
    with pytest.raises(cr.Fault):
        code_items.exhibit_covers(desk.ctx(), ROW)
