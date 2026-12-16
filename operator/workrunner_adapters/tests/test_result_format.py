"""The check on a filed Word file's format and pages (workrunner_adapters/result_format.py), through result_check
``run`` where the finding is the lead's to read. Every document is invented (packs/law_ca/tests/test_format_named.py)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from packs.general.handover import flow
from packs.law_ca.tests import test_format_named as docs
from workrunner_adapters import result_check, result_format

ROWS = [[docs.a_cell("Keeper"), docs.a_cell("Lamps")]] + [
    [docs.a_cell(f"{name} of the long wall"), docs.a_cell(str(140 + n), docs.RIGHT)]
    for n, name in enumerate(("Amber", "Birch", "Cedar", "Dahlia", "Elder", "Fern", "Gorse"))
]
REAL_RENDER = result_format.render
DEMAND = {"id": "owed-1", "matter_id": "m-1", "envelope": {"lane": "demand"}}


@pytest.fixture(autouse=True)
def _pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every page whole, unless a test says otherwise: the real converter is asked only by its own test."""
    monkeypatch.setattr(result_format, "render", _whole)


def _whole(data: bytes) -> list[str]:
    read = result_format.format_measure.opened(data)
    return [result_format.format_measure.shown(read[1])] if read else []


def _home(tmp_path: Path, slot: str = "litigation", example: bytes = docs.REFERENCE) -> Path:
    home = tmp_path / "workrunner" / "owed-1"
    folder = home / "inputs" / "examples" / slot
    folder.mkdir(parents=True)
    (folder / "example 1.docx").write_bytes(example)
    return home


def _run(home: Path, data: bytes, row: dict[str, Any] = DEMAND) -> dict[str, Any]:
    made = home.parent / "Letter.docx"
    made.write_bytes(data)
    result_check.run(home, row, {"form": "new_document", "files": [{"path": str(made)}]}, owed="owed-1")
    return json.loads((home / result_check.CHECK_JSON).read_text())


def test_a_lanes_row_is_checked_as_its_kind_against_its_slots_example_and_told_what_differs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: take the kind from the document class alone and the kind is ""; read only the folder above the
    slots and no example is found; either way the letter passes with nothing said."""
    asked: list[Any] = []
    real = flow.checks_for
    monkeypatch.setattr(result_check.flow, "checks_for", lambda *a: asked.append(a) or real(*a))
    home = _home(tmp_path)
    draft = docs.made(docs.letter(mail="", typist=""))
    got = _run(home, draft)
    assert asked[0][1:] == ([home / "inputs" / "examples" / "litigation"], "demand_letter")
    (found,) = [f for f in got["findings"] if f["code"] == "format_differs"]
    assert found["reference"] == "litigation/example 1.docx"
    assert "not that kind of document (notes, an index, a list) is left as it is" in found["say"]
    assert len(found["differences"]) == 2 and all("missing here" in d for d in found["differences"])
    # Named once, then the lead's to judge, on every later run: its own check and the one before filing.
    for _ in range(3):
        again = _run(home, draft)
        assert again["ok"] is True and [n["code"] for n in again["notes"]] == ["format_differs"]
        assert again["notes"][0]["differences"] == found["differences"]


def test_a_document_formatted_like_its_example_passes_with_nothing_said(tmp_path: Path) -> None:
    got = _run(_home(tmp_path), docs.made(docs.letter(address=4)))
    assert got["ok"] is True and got["notes"] == []


def test_no_example_compared_is_a_note_in_plain_words_and_never_a_refusal(tmp_path: Path) -> None:
    home = tmp_path / "workrunner" / "owed-1"
    (home / "inputs" / "examples" / "pre_suit").mkdir(parents=True)  # the slot is empty
    got = _run(home, docs.REFERENCE)
    assert got["ok"] is True
    assert got["notes"] == [{"code": "no_example_compared", "file": "Letter.docx", "say": result_format.NO_EXAMPLE_SAY}]


def test_the_example_is_the_signers_own_else_the_newest(tmp_path: Path) -> None:
    from packs.law_ca.documents.format_tie import Example

    def dated(data: bytes, day: str) -> bytes:
        import io
        import zipfile

        out = io.BytesIO(data)
        with zipfile.ZipFile(out, "a") as z:
            z.writestr("docProps/core.xml", f"<c><dcterms:modified>{day}</dcterms:modified></c>")
        return out.getvalue()

    old, new = dated(docs.REFERENCE, "2030-01-01"), dated(docs.made(docs.letter(mail="")), "2031-01-01")
    assert result_format.one_of([Example(new), Example(old)], docs.REFERENCE) == new
    assert result_format.one_of([Example(new), Example(old, own=True)], docs.REFERENCE) == old


def test_the_slot_the_lead_last_asked_for_is_the_one_compared(tmp_path: Path) -> None:
    home = _home(tmp_path)
    for sub in ("pre_suit", "litigation"):
        folder = home / "library" / sub / "examples"
        folder.mkdir(parents=True)
        (folder / "example.docx").write_bytes(docs.REFERENCE)
    result_format.record_asked(home, [("demand_letter.litigation", "litigation")])
    assert result_format.examples_dirs(home, DEMAND) == [home / "library" / "litigation" / "examples"]
    result_format.record_asked(home, [("memo", "")])  # another kind, looked at on the way: not this row's
    assert len(result_format.examples_dirs(home, DEMAND)) == 2
    (home / "library" / "memo" / "examples").mkdir(parents=True)
    (home / "library" / "memo" / "examples" / "example.docx").write_bytes(docs.REFERENCE)
    assert result_format.examples_dirs(home, {"id": "owed-1"}) == [home / "library" / "memo" / "examples"]


def test_a_new_version_answers_only_for_what_its_live_file_did_not_differ_in(tmp_path: Path) -> None:
    base = docs.made(docs.letter(mail=""))
    folders = [_home(tmp_path) / "inputs" / "examples" / "litigation"]
    worse = docs.made(docs.letter(mail="", typist=""))
    new = result_format.nearest(folders, worse, base)
    assert new is not None and len(new[1]) == 1 and new[1][0].startswith("closing block")
    assert result_format.nearest(folders, base, base) == ("litigation/example 1.docx", [])


def _lost(table: str, gone: list[str]) -> list[dict[str, Any]]:
    """What the check says of a letter with ``table`` whose pages lack the rows of ``gone``."""
    data = docs.made(docs.letter(table=table))
    text = _whole(data)[0]
    for row in gone:
        assert row in text
        text = text.replace(row, "", 1)
    found, notes = result_format.render_findings([("Letter.docx", data)], lambda _d: ["page 1 of 2\n", text])
    assert notes == []
    return found


def test_table_rows_missing_from_the_pages_are_counted_and_refuse_every_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fault as it happened: every row set not to break, and the render held only the first."""
    table = docs.a_table(*ROWS, row_pr="<w:cantSplit/>")
    rows = [f"{n} of the long wall\n{140 + i}\n" for i, n in
            enumerate(("Amber", "Birch", "Cedar", "Dahlia", "Elder", "Fern", "Gorse"))]  # fmt: skip
    (found,) = _lost(table, rows)
    assert (found["code"], found["table"], found["rows"]) == ("table_rows_not_on_the_page", 1, 7)
    assert _lost(table, []) == []
    data = docs.made(docs.letter(table=table))
    kept = _whole(data)[0]
    for row in rows:
        kept = kept.replace(row, "", 1)
    monkeypatch.setattr(result_format, "render", lambda _d: [kept])
    home = _home(tmp_path, example=data)
    for _ in range(3):  # never passed as judged: the words are not on the page
        got = _run(home, data)
        assert got["ok"] is False and [f["code"] for f in got["findings"]] == ["table_rows_not_on_the_page"]


def test_a_lost_row_is_found_though_its_words_stand_elsewhere_and_in_the_table_that_lost_it() -> None:
    """Unseen: two tables, a row said twice, words the body says too."""
    twice = [docs.a_cell("Birch of the long wall"), docs.a_cell("141", docs.RIGHT)]
    tables = docs.a_table(*ROWS[:3]) + docs.BLANK + docs.a_table(ROWS[0], twice, *ROWS[3:5])
    (found,) = _lost(tables, ["Cedar of the long wall\n142\n"])
    assert (found["table"], found["rows"]) == (2, 1)
    assert [f["rows"] for f in _lost(tables, ["Birch of the long wall\n141\n"])] == [1]


def test_pages_that_cannot_be_read_are_a_note() -> None:
    data = docs.made(docs.letter())
    for pages in (None, [], [""], ["glyphs no reader can tell"]):
        found, notes = result_format.render_findings([("Letter.docx", data)], lambda _d, p=pages: p)
        assert found == [] and [n["code"] for n in notes] == ["render_unchecked"]


@pytest.mark.skipif(not shutil.which("soffice"), reason="no LibreOffice on this machine")
def test_a_real_render_that_drops_a_tables_rows_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("pypdf")
    monkeypatch.undo()
    good = docs.made(docs.letter(table=docs.a_table(*ROWS)))
    assert result_format.render_findings([("Letter.docx", good)]) == ([], [])
    tall = [[docs.a_cell(f"{n} " + "stood by the wall until noon " * 12), docs.a_cell(str(n))] for n in range(5)]
    held = '<w:cantSplit/><w:trHeight w:val="300" w:hRule="exact"/>'
    (found,), notes = result_format.render_findings(
        [("Letter.docx", docs.made(docs.letter(table=docs.a_table(*tall, row_pr=held))))]
    )
    assert notes == [] and found["code"] == "table_rows_not_on_the_page" and found["table"] == 1


@pytest.mark.skipif(not shutil.which("soffice"), reason="no LibreOffice on this machine")
def test_rows_lost_because_none_may_break_are_counted_as_the_real_render_lost_them() -> None:
    """The measured fault, rendered: every row set not to break and kept with the next. Where the table starts on the
    page decides whether LibreOffice drops it, so several are rendered, each judged by the numbers on its pages."""
    pytest.importorskip("pypdf")
    from packs.law_ca.tests.test_format_named import MARGINS, SENTENCE, a_cell, a_table, letter, line, made

    keep, sect = "<w:keepNext/>", f"<w:sectPr>{MARGINS.format(r=1440)}</w:sectPr>"
    rows = [[a_cell(f"Row {w} " + "words go on here " * 8, keep), a_cell(str(700 + n), keep)]
            for n, w in enumerate(("ash", "birch", "cedar", "dahlia", "elder", "fern", "gorse", "hazel"))]  # fmt: skip
    dropped = []
    for before in (20, 21, 22, 23):
        data = made(
            letter(table=line(SENTENCE, p_pr=keep) * before + a_table(*rows, row_pr="<w:cantSplit/>")), sect=sect
        )
        pages = REAL_RENDER(data)
        assert pages
        gone = sum(str(700 + n) not in " ".join(pages) for n in range(8))
        assert result_format.lost_rows(data, pages) == ({1: gone} if gone else {})
        dropped.append(gone)
    if not any(dropped):
        pytest.skip("this LibreOffice and its fonts render every one of these tables whole")
