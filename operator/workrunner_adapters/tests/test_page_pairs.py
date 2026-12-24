"""A draft's pages beside its example's (workrunner_adapters/page_pairs.py). Every document is invented."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import test_format_named as docs
from workrunner_adapters import handover_from_worker, page_pairs, result_format, row_tools
from workrunner_adapters.result_check import Look

ROW = {"id": "owed-1", "matter_id": "m-1", "envelope": {"lane": "demand"}}
WIDE = '<w:sectPr><w:pgSz w:w="15840" w:h="12240" w:orient="landscape"/></w:sectPr>'
TALL = f"<w:sectPr>{docs.MARGINS.format(r=1440)}</w:sectPr>"
rendered = pytest.mark.skipif(not shutil.which("soffice"), reason="no LibreOffice on this machine")


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(result_format, "_PDFS", {})


@pytest.mark.parametrize(
    ("draft", "example", "want"),
    [
        (200, 9, [("page-1", 0, 0), ("page-2", 1, 1), ("last-page-but-one", 198, 7), ("last-page", 199, 8)]),
        (1, 1, [("page-1", 0, 0)]),
        (2, 2, [("page-1", 0, 0), ("page-2", 1, 1)]),
        (1, 5, [("page-1", 0, 0), ("page-2", None, 1), ("last-page-but-one", None, 3), ("last-page", 0, 4)]),
        (5, 0, [("page-1", 0, None), ("page-2", 1, None), ("last-page-but-one", 3, None), ("last-page", 4, None)]),
    ],
)
def test_only_the_first_two_pages_and_the_last_two_are_drawn(draft, example, want) -> None:
    assert page_pairs.pages(draft, example) == want


def _home(tmp_path: Path, example: bytes | None, **files: bytes) -> tuple[Path, Path]:
    """A row's home with one example of its kind, or none, and a result that files ``files`` ("a_docx" is a.docx)."""
    home, result = tmp_path / "workrunner" / "owed-1", tmp_path / "result.json"
    folder = home / "inputs" / "examples" / "litigation"
    folder.mkdir(parents=True)
    if example is not None:
        (folder / "example 1.docx").write_bytes(example)
    paths = [tmp_path / name.replace("_", ".") for name in files]
    for path, data in zip(paths, files.values(), strict=True):
        path.write_bytes(data)
    result.write_text(json.dumps({"form": "new_document", "files": [{"path": str(p)} for p in paths]}))
    return home, result


def _pdf(pages: int = 1, **made_by: str) -> bytes:
    pymupdf = pytest.importorskip("pymupdf")
    with pymupdf.open() as doc:
        for n in range(pages):
            doc.new_page().insert_text((72, 72), f"An invented page {n}")
        doc.set_metadata(made_by)
        return doc.tobytes()


def _lines(capsys: Any) -> list[str]:
    """What the check printed of the files, past check.json's path and without what tool_says adds of each kind."""
    from workrunner_adapters import tool_says

    told = {tool_says.COMPARED, tool_says.NO_EXAMPLE, tool_says.PAIRS}
    head = tool_says.RENDER.split("{", 1)[0]
    return [x for x in capsys.readouterr().out.splitlines()[1:] if x not in told and not x.startswith(head)]


def test_a_failed_render_is_said_by_the_files_name_and_the_check_goes_on(tmp_path: Path, monkeypatch, capsys) -> None:
    pytest.importorskip("pymupdf")
    monkeypatch.setattr(result_format, "_converted", lambda _d, _w: None)
    home, result = _home(tmp_path, docs.REFERENCE, Letter_docx=docs.made(docs.letter(address=4)), List_txt=b"lamps")
    assert row_tools.check(home, ROW, result) == "ok"
    assert _lines(capsys) == [
        "Letter.docx: compared with litigation/example 1.docx; no pictures: pages could not be rendered; render it and look at it yourself",
        "List.txt: no example; no pictures: it is no Word file",
    ]


def test_an_earlier_drafts_pictures_go_before_anything_can_break(tmp_path: Path) -> None:
    """FALSIFIER: clear the folder where the new ones are drawn, and a result that cannot be read leaves the old."""
    home, result = _home(tmp_path, None)
    (home / page_pairs.FOLDER).mkdir()
    (home / page_pairs.FOLDER / "1-letter-page-1.png").write_bytes(b"of an earlier draft")
    result.write_text("not a result")
    with pytest.raises(ValueError):
        row_tools.check(home, ROW, result)
    assert not (home / page_pairs.FOLDER).exists()


def test_filings_own_check_draws_nothing(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER: draw them in result_check.run, and the finish renders the example and waits for it."""
    asked: list[bytes] = []
    monkeypatch.setattr(result_format, "_converted", lambda d, _w: asked.append(d))
    monkeypatch.setenv("OPS_INBOX", str(tmp_path / "inbox"))
    home, result = _home(tmp_path, docs.REFERENCE, Letter_docx=docs.made(docs.letter(address=4)))

    def seat(op: str, _args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "row": ROW} if op == "handover_row" else {"ok": True}

    handover_from_worker.stage_result(seat, home, "owed-1", json.loads(result.read_text()))
    assert len(asked) == 1 and docs.REFERENCE not in asked and not (home / page_pairs.FOLDER).exists()


def test_a_converter_that_hangs_holds_every_file_together_to_one_limit(tmp_path: Path, monkeypatch) -> None:
    """Three files and their examples, through the real converter's own cut-off. FALSIFIER: a limit for each file."""
    pytest.importorskip("pymupdf")
    page_limits = pytest.importorskip("jobs.drafting.page_limits")
    hung = tmp_path / "soffice"
    hung.write_text("#!/bin/sh\nsleep 30 &\nwait\n")
    hung.chmod(0o755)
    monkeypatch.setattr(page_limits, "soffice", lambda: str(hung))
    monkeypatch.setattr(page_pairs, "STEP_S", 1.5)
    began = time.monotonic()
    said = page_pairs.told(tmp_path, [Look(f"{n}.docx", b"invented %d" % n, b"example %d" % n) for n in range(3)])
    assert time.monotonic() - began < 10
    assert "could not be rendered" in said[0]
    assert all("ran out" in x for x in said[1:]) and [x[:6] for x in said] == ["0.docx", "1.docx", "2.docx"]


@rendered
def test_the_leads_check_says_where_each_files_pictures_are_and_renders_each_once(tmp_path: Path, monkeypatch, capsys) -> None:  # fmt: skip
    pymupdf = pytest.importorskip("pymupdf")
    real, asked = result_format._converted, []
    monkeypatch.setattr(result_format, "_converted", lambda d, w: asked.append(d) or real(d, w))
    long = docs.letter(body=(docs.line(docs.SENTENCE) + docs.BLANK) * 90 + docs.CHARGES)
    letters = {f"Letter{n}_docx": docs.made(long.replace("March 3", f"March {n}"), sect=TALL) for n in range(11, 17)}
    home, result = _home(tmp_path, docs.made(long, sect=TALL), **letters, Exhibit_pdf=_pdf())
    row_tools.check(home, ROW, result)
    first, *said = _lines(capsys)
    assert first == page_pairs.OPEN and [x.split(":")[0] for x in said] == [*(f"Letter{n}.docx" for n in range(11, 17)), "Exhibit.pdf"]  # fmt: skip
    assert said[-1].endswith("a PDF that was not made from a Word file (an exhibit, or a copy)")
    drawn = [
        p
        for x in said[:-1]
        for p in x.split("compared with litigation/example 1.docx; its pages beside that one's: ")[1].split()
    ]
    assert sorted(drawn) == sorted(str(p) for p in (home / page_pairs.FOLDER).iterdir()) and len(drawn) == 6 * 4
    assert len(asked) == len(set(asked)) == 7  # six drafts, each also read for its table's rows, and one example
    picture = pymupdf.Pixmap(drawn[0])
    assert picture.width > 1700 and picture.width > picture.height


@rendered
def test_with_no_example_a_word_file_and_a_pdf_made_from_one_are_drawn_alone(tmp_path: Path, monkeypatch, capsys) -> None:  # fmt: skip
    pymupdf = pytest.importorskip("pymupdf")
    letter = docs.made(docs.letter(), sect=TALL)
    pdf = result_format.pdf_of(letter)
    assert pdf is not None
    word = _pdf(3, creator="Microsoft® Word for Microsoft 365")
    home, result = _home(tmp_path, None, Letter_docx=letter, Copy_pdf=pdf, Other_pdf=word)
    row_tools.check(home, ROW, result)
    said = _lines(capsys)[1:]
    assert len(said) == 3 and all(": no example; its own pages alone: " in x for x in said)
    assert said[2].count(".png") == 3
    picture = pymupdf.Pixmap(said[0].split()[-1])
    assert picture.width < picture.height  # one page, not a pair with an empty side


@rendered
def test_a_page_on_its_side_is_drawn_at_its_own_shape(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    draft, example = docs.made(docs.letter(), sect=WIDE), docs.made(docs.letter(), sect=TALL)
    first = pymupdf.Pixmap(str(page_pairs.write(tmp_path, Look("Letter.docx", draft, example))[0]))
    assert first.width == pytest.approx((792 + 12 + 612) * page_pairs.SCALE, abs=4)
    assert first.height == pytest.approx((792 + 24) * page_pairs.SCALE, abs=4)
    below = round((24 + 700) * page_pairs.SCALE)  # below a page on its side, beside an upright one
    assert first.pixel(round(400 * page_pairs.SCALE), below) != (255, 255, 255)
    assert first.pixel(round(1100 * page_pairs.SCALE), below) == (255, 255, 255)
