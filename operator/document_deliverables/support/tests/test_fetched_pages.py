"""A row worked from fetched files alone: the pages its claims cite are laid out for the checking agent to read
(fetched_pages.py), and never become grounds for a code refusal. Invented values only. Needs the tasks venv's PDF
libraries: runs in `runner half 1`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import check_agent, fetched_pages, prepare_reads, result_check
from document_deliverables.support.tests.check_support import Confirm, Model, doc, home_of, world, wrong_on

pymupdf = pytest.importorskip("pymupdf")
pytest.importorskip("pypdf")

__all__ = ["world"]

VISIT = "Invented Clinic visit note. The plaintiff was seen on May 6, 2024 for neck pain."
BILL = "Invented Imaging statement. Billed 2,975.00 on June 9, 2024."


def _pdf(*texts: str) -> bytes:
    d = pymupdf.open()
    for t in texts:
        d.new_page().insert_text((72, 72), t)
    return d.tobytes()


def _scan() -> bytes:
    d = pymupdf.open()
    d.new_page().draw_rect(pymupdf.Rect(60, 120, 540, 700), color=(0, 0, 0), fill=(0.1, 0.1, 0.1))
    return d.tobytes()


def _row(tmp_path: Path, **more: bytes) -> Path:
    """No prepared/, no pages/: only what ``row_tools fetch`` laid out."""
    home = tmp_path / "workrunner" / "owed-7"
    files = home / fetched_pages.FILES
    files.mkdir(parents=True)
    (files / "fid-v visit.pdf").write_bytes(_pdf("Cover.", "Index.", VISIT))
    (files / "fid-b bills.pdf").write_bytes(_pdf(BILL))
    (files / "fid-s scan.pdf").write_bytes(_scan())
    for name, data in more.items():
        (files / f"fid-{name} {name}.pdf").write_bytes(data)
    (home / "cap_usd").write_text("50")
    return home


def _result(home: Path, cites: list[dict[str, Any]], *lines: str) -> dict[str, Any]:
    letter = home / "out" / "Opposition.docx"
    letter.parent.mkdir(exist_ok=True)
    letter.write_bytes(doc(*lines))
    return {"form": "new_document", "message": "Attached is Opposition.docx",
            "files": [{"path": str(letter), "name": "Opposition.docx"}], "claims": cites}  # fmt: skip


def _check(home: Path, result: dict[str, Any]) -> dict[str, Any]:
    result_check.run(
        home, {"id": "owed-7", "matter_id": "m-1", "envelope": {"work_kind": "drafting"}}, result, owed="owed-7"
    )
    return json.loads((home / result_check.CHECK_JSON).read_text())


def _answer(monkeypatch: pytest.MonkeyPatch, model: Any) -> None:
    """The checking agent is this workspace's read, and its model call (a keyword default of check_agent.check) is
    answered by the test."""
    from document_deliverables.support import check_questions

    monkeypatch.setattr(check_questions, "mode", lambda *a, **k: check_questions.AGENT)
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 5.0)
    defaults = check_agent.check.__kwdefaults__
    assert defaults is not None
    monkeypatch.setitem(defaults, "call", model)


class Kinds(Model):
    """A checker that also records how each page was handed to it: its text or its picture."""

    def __init__(self) -> None:
        super().__init__(lambda u, r: {"findings": [], "asks": []}, catches=True)
        self.kinds: list[tuple[str, str]] = []

    def __call__(self, unit: Any, *a: Any, **k: Any) -> str:
        self.kinds += [(m.kind, m.label) for m in unit.material]
        return super().__call__(unit, *a, **k)


def _quotes(got: dict[str, Any]) -> tuple[list[str], list[str]]:
    return [f["code"] for f in got["findings"]], [n["code"] for n in got["notes"] if n["code"].startswith("quote")]


def test_cited_pages_of_fetched_files_are_read_by_name_or_by_id(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Kinds()
    _answer(monkeypatch, model)
    home = _row(tmp_path)
    cites = [{"text": "The plaintiff was seen on May 6, 2024.", "file": "visit.pdf", "page": 3,
              "quote": "seen on May 6, 2024"},
             {"text": "Billed 2,975.00", "file": "fid-b", "page": 1, "quote": "Billed 2,975.00"}]  # fmt: skip
    got = _check(home, _result(home, cites, "The plaintiff was seen on May 6, 2024.", "Imaging billed $2,975.00."))
    assert _quotes(got) == ([], [])  # both quotes found on the laid pages: checked
    assert "verify" not in got.get("skipped", []) and model.calls  # the checker read the document against them
    assert ("text", "visit.pdf | page 3") in model.kinds  # the page the lead cited, as the checker's own material
    assert sorted(p.parent.name + "/" + p.name for p in (home / "pages").glob("*/*.txt")) == [
        "fid-b/1.txt",
        "fid-v/3.txt",
    ]


def test_a_wrong_fact_on_a_laid_page_is_caught_by_the_checker_never_by_a_code_rule(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    _answer(monkeypatch, Model(wrong_on("May 7, 2024", "visit.pdf", 3, "May 6, 2024", "date")))
    home = _row(tmp_path)
    cites = [{"text": "Seen May 7, 2024.", "file": "visit.pdf", "page": 3, "quote": "seen on May 7, 2024"}]
    got = _check(home, _result(home, cites, "The plaintiff was seen on May 7, 2024."))
    assert "quote_not_on_page" not in json.dumps(got) and "quote_unchecked" in _quotes(got)[1]
    assert [f["code"] for f in got["findings"]] == ["fact_differs_from_page"]  # the checker's, confirmed


@pytest.mark.parametrize(
    "pages,quote",
    [
        (["The plaintiff began physical treat-\nment on May 6, 2024."], "began physical treatment on May 6, 2024"),
        (["The plaintiff was seen on", "May 6, 2024 for neck pain."], "seen on May 6, 2024"),
    ],
    ids=["a word broken at a line", "a quote across two pages"],
)
def test_a_right_quote_a_laid_page_cannot_match_is_a_note_never_a_refusal(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch, pages: list[str], quote: str
) -> None:
    _answer(monkeypatch, Model(lambda u, r: {"findings": [], "asks": []}, catches=True))
    home = _row(tmp_path, record=_pdf(*pages))
    cites = [{"text": "Seen May 6, 2024.", "file": "record.pdf", "page": 1, "quote": quote}]
    got = _check(home, _result(home, cites, "The plaintiff was seen on May 6, 2024."))
    assert _quotes(got) == ([], ["quote_unchecked"]) and got["ok"] is True


def test_a_text_layer_over_a_scan_with_errors_is_a_note_and_the_checker_sees_the_picture(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = pymupdf.open()
    p = d.new_page()
    p.draw_rect(pymupdf.Rect(60, 60, 540, 700), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
    p.insert_text((72, 72), "The plaintiff was seen on Mav 6, 2O24 for neck pain.", render_mode=3)
    model = Kinds()
    _answer(monkeypatch, model)
    home = _row(tmp_path, ocr=d.tobytes())
    cites = [{"text": "Seen May 6, 2024.", "file": "ocr.pdf", "page": 1, "quote": "seen on May 6, 2024"}]
    got = _check(home, _result(home, cites, "The plaintiff was seen on May 6, 2024."))
    assert _quotes(got) == ([], ["quote_unchecked"]) and got["ok"] is True  # the lead read it off the picture
    assert model.kinds == [("picture", "ocr.pdf | page 1")]  # the checker reads the scan itself, not its layer


def test_a_prepared_row_lays_nothing_even_for_a_cite_by_file_id(tmp_path: Path) -> None:
    from document_deliverables.support.result_check import prepared

    home = home_of(tmp_path, {"visit.pdf": ["Cover.", "", VISIT]})  # prepare left page 2 blank: a picture's
    files = home / fetched_pages.FILES
    files.mkdir(parents=True)
    (files / "id-0 visit.pdf").write_bytes(_pdf("Cover.", "Index.", VISIT))
    cites = {"claims": [{"file": "id-0", "page": 2}, {"file": "id-0", "page": 3}, {"file": "visit.pdf", "page": 3}]}
    assert fetched_pages.lay_cited(home, cites, prepared(home)) == 0
    assert not (home / "pages").exists()


def test_a_scanned_page_is_not_laid_out_and_a_name_two_files_share_is_never_guessed(tmp_path: Path) -> None:
    home = _row(tmp_path)
    (home / fetched_pages.FILES / "fid-w visit.pdf").write_bytes(_pdf(VISIT))
    cites = {"claims": [{"file": "fid-s", "page": 1}, {"file": "visit.pdf", "page": 3}, {"file": "fid-v", "page": 9}]}
    assert fetched_pages.lay_cited(home, cites) == 0  # a scan has no text layer; the name is two files'; no page 9
    assert not (home / "pages").exists()
    assert fetched_pages.lay_cited(home, {"claims": [{"file": "fid-v", "page": 3}]}) == 1
    assert fetched_pages.lay_cited(home, {"claims": [{"file": "fid-v", "page": 3}]}) == 0  # laid once
    assert fetched_pages.laid(home) == {("fid-v", 3)}
    (home / "pages" / "fid-v" / "3.txt").write_text("=== visit.pdf | page 3 ===\nThe lead's own reading.\n")
    assert fetched_pages.laid(home) == set()  # saved over: a page the lead read is its own, refusals and all


def _ocr() -> bytes:
    d = pymupdf.open()
    p = d.new_page()
    p.draw_rect(pymupdf.Rect(60, 60, 540, 700), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
    p.insert_text((72, 72), "The plaintiff was seen on Mav 6, 2O24 for neck pain.", render_mode=3)
    return d.tobytes()


def test_a_page_the_leads_own_read_laid_refuses_a_missed_quote_as_main_does_left_for_a_later_piece(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MAIN'S BEHAVIOUR, KEPT (a later piece may change it): a page the lead's own ``row_tools read`` laid
    (row_tools ``_by_hand``) is unmarked, so even a correct quote its scan's text layer misreads is refused."""
    from document_deliverables.support import row_tools

    _answer(monkeypatch, Model(lambda u, r: {"findings": [], "asks": []}, catches=True))
    home = _row(tmp_path, ocr=_ocr())
    path = home / fetched_pages.FILES / "fid-ocr ocr.pdf"
    assert row_tools._by_hand(home, "fid-ocr", path, [1]) == []
    assert fetched_pages.laid(home) == set() and not list((home / "pages" / "fid-ocr").glob(f"*{fetched_pages.LAID}"))
    cites = [{"text": "Seen May 6, 2024.", "file": "ocr.pdf", "page": 1, "quote": "seen on May 6, 2024"}]
    got = _check(home, _result(home, cites, "The plaintiff was seen on May 6, 2024."))
    assert got["ok"] is False and _quotes(got)[0] == ["quote_not_on_page"]


def test_two_lays_of_one_file_keep_each_pages_mark_and_a_mark_alone_is_nothing(tmp_path: Path) -> None:
    """One mark per page: two checks laying pages of one row at once never drop each other's. The mark is written
    before the page, so a lay cut off between the two leaves a mark with no page, which marks nothing."""
    home = _row(tmp_path)
    path = home / fetched_pages.FILES / "fid-v visit.pdf"
    fetched_pages.lay(home, "fid-v", path, [1], mark=True)
    fetched_pages.lay(home, "fid-v", path, [3], mark=True)
    assert fetched_pages.laid(home) == {("fid-v", 1), ("fid-v", 3)}
    (home / "pages" / "fid-v" / "1.txt").unlink()
    assert fetched_pages.laid(home) == {("fid-v", 3)}
    assert sorted(p.name for p in (home / "pages" / "fid-v").iterdir()) == ["1.laid", "3.laid", "3.txt"]


def test_a_page_the_check_laid_and_the_lead_then_read_itself_is_the_leads_own(tmp_path: Path) -> None:
    """The check lays a page (marked); the lead then opens the same page with its own read, which writes the same
    text: the mark goes, so a missed quote on it refuses as before, not a note with no reader behind it."""
    home = _row(tmp_path)
    path = home / fetched_pages.FILES / "fid-v visit.pdf"
    fetched_pages.lay(home, "fid-v", path, [1, 3], mark=True)
    assert fetched_pages.laid(home) == {("fid-v", 1), ("fid-v", 3)}
    fetched_pages.lay(home, "fid-v", path, [1])
    assert fetched_pages.laid(home) == {("fid-v", 3)}
    assert not (home / "pages" / "fid-v" / "1.laid").exists() and (home / "pages" / "fid-v" / "1.txt").exists()


def _read_by_lead(home: Path, name: str) -> None:
    """The lead's own ``row_tools read`` of page 1 on a row with no prepare (row_tools ``_by_hand``)."""
    from document_deliverables.support import row_tools

    path = next((home / fetched_pages.FILES).glob(f"fid-{name} *"))
    assert row_tools._by_hand(home, f"fid-{name}", path, [1]) == []


SEEN = "The plaintiff was seen on May 6, 2024 for neck pain."
WRONG = [{"text": "Seen May 7, 2024.", "file": "record.pdf", "page": 1, "quote": "seen on May 7, 2024"}]


def test_a_misquote_in_an_answer_on_a_page_the_leads_read_laid_is_refused_as_on_main(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reviewer's probe: an answer files no Word file, so the checking agent never reads its statement; the
    code refusal is the only catch, and stands as on main."""
    model = Model(lambda u, r: {"findings": [], "asks": []}, catches=True)
    _answer(monkeypatch, model)
    home = _row(tmp_path, record=_pdf(SEEN))
    _read_by_lead(home, "record")
    result = {"form": "answer", "message": "The plaintiff was seen on May 7, 2024.", "claims": WRONG}
    got = _check(home, result)
    assert got["ok"] is False and _quotes(got) == (["quote_not_on_page"], []) and model.calls == []


def test_a_miss_on_a_page_the_check_laid_stays_a_note_in_an_answer(tmp_path: Path) -> None:
    """On main that page did not exist and the quote was unchecked: an answer's miss there is a note still."""
    home = _row(tmp_path, record=_pdf(SEEN))
    result = {"form": "answer", "message": "The plaintiff was seen on May 7, 2024.", "claims": WRONG}
    got = _check(home, result)
    assert _quotes(got) == ([], ["quote_unchecked"]) and fetched_pages.laid(home) == {("fid-record", 1)}
