"""The check on a filed Word file's format and pages (workrunner_adapters/result_format.py), through result_check
``run`` where the finding is the lead's to read. Every document is invented (packs/law_ca/tests/test_format_named.py)."""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest

from packs.general.handover import flow
from packs.law_ca.tests import test_format_named as docs
from packs.law_ca.documents.chosen import CHOICE
from workrunner_adapters import attorney_marks, paper_slot, result_check, result_format
from workrunner_adapters.tests import voice_fake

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
    voice_fake.laid(folder)  # laid out with the row, before the draft (handed.py)
    return home


def _run(home: Path, data: bytes, row: dict[str, Any] = DEMAND) -> dict[str, Any]:
    made = home.parent / "Letter.docx"
    made.write_bytes(data)
    result_check.run(home, row, {"form": "new_document", "files": [{"path": str(made)}]}, owed="owed-1")
    got = json.loads((home / result_check.CHECK_JSON).read_text())
    # The sections-and-tables check's own (result_structure.py, tested in test_result_structure.py) apart, by where
    # each stands: each test here says what it expects of them.
    shaped = [(k, x["code"]) for k in ("findings", "notes") for x in got[k] if _structural(x)]
    got = {k: [x for x in got[k] if not _structural(x)] if k in ("findings", "notes") else v for k, v in got.items()}
    # These letters keep their example's initials line, which is noted too (test_attorney_marks.py).
    return {**got, "notes": [n for n in got["notes"] if n["code"] != attorney_marks.LEFT], "structure": shaped}


def _structural(x: dict[str, Any]) -> bool:
    return x.get("part") == "structure" or str(x["code"]).startswith("structure_")


#: A letter without its courier line, against one example that has it: the format check names the line, and the
#: sections check, with one paper, says the heading is missing once as a ``format_differs`` line of its own.
SOFT_ONCE, SOFT_THEN = [("findings", "format_differs")], [("notes", "format_differs")]
NO_LIBRARY = [("notes", "structure_no_library")]
EMPTY = {"code": paper_slot.EMPTY, "file": "Letter.docx", "slot": "pre_suit", "say": paper_slot.SAY[paper_slot.EMPTY]}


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
    assert got["structure"] == SOFT_ONCE
    # Named once, then the lead's to judge, on every later run: its own check and the one before filing.
    for _ in range(3):
        again = _run(home, draft)
        assert again["ok"] is True and [n["code"] for n in again["notes"]] == ["format_differs"]
        assert again["notes"][0]["differences"] == found["differences"] and again["structure"] == SOFT_THEN


def test_a_document_formatted_like_its_example_passes_with_nothing_said(tmp_path: Path) -> None:
    got = _run(_home(tmp_path), docs.made(docs.letter(address=4)))
    assert got["ok"] is True and got["notes"] == [] and got["structure"] == []


def test_no_example_of_its_kind_is_one_note_in_plain_words_and_never_a_refusal(tmp_path: Path) -> None:
    home = tmp_path / "workrunner" / "owed-1"
    (home / "inputs" / "examples" / "pre_suit").mkdir(parents=True)  # the slot is empty
    voice_fake.laid(home / "inputs" / "examples" / "pre_suit")  # but its voice was laid out with it
    got = _run(home, docs.REFERENCE)
    assert got["ok"] is True
    assert got["notes"] == [EMPTY]  # said once for its format and its sections both
    assert got["structure"] == []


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
    memo = home / "library" / "memo" / "examples"
    memo.mkdir(parents=True)
    result_format.record_asked(home, [("memo", "")])  # looked at on the way, and the library has no example of it
    assert result_format.examples_dirs(home, DEMAND) == [home / "library" / "litigation" / "examples"]
    (memo / "example.docx").write_bytes(docs.REFERENCE)
    result_format.record_asked(home, [("memo", "")])  # with one, it is what the lead asked for last
    # Another kind than the row's is never what its paper is compared with; a row naming no kind takes the one pull.
    assert result_format.examples_dirs(home, DEMAND) == [
        home / "library" / s / "examples" for s in ("pre_suit", "litigation")
    ]
    assert result_format.examples_dirs(home, {"id": "owed-1"}) == [memo]


def test_an_example_asked_for_by_another_name_than_the_rows_is_compared_and_paired(tmp_path: Path) -> None:
    """As it happened: the row says discovery_responses and the lead asked for discovery_response. FALSIFIER: keep only
    the row's own slots, and the document is compared with nothing."""
    home = _home(tmp_path, "elsewhere")
    shutil.rmtree(home / "inputs")
    row = {"id": "owed-1", "matter_id": "m-1", "document_class": "discovery_responses"}
    folder = home / "library" / "discovery_response" / "examples"
    folder.mkdir(parents=True)
    (folder / "example.docx").write_bytes(docs.REFERENCE)
    result_format.record_asked(home, [("discovery_response", "")])
    (found,) = [
        f for f in _run(home, docs.made(docs.letter(typist="")), row)["findings"] if f["code"] == "format_differs"
    ]
    assert found["reference"] == "discovery_response/example.docx" and len(found["differences"]) == 1
    examples: dict[bytes, result_format.Near] = {}
    result_format.named(home, row, [("Letter.docx", docs.REFERENCE, None)], [], examples=examples)
    assert examples == {docs.REFERENCE: ("discovery_response/example.docx", [], docs.REFERENCE)}


def test_a_plainer_kind_looked_at_before_does_not_hide_what_a_demand_lacks(tmp_path: Path) -> None:
    """FALSIFIER: take the nearest of all the lead ever pulled. A memo has none of a letter's parts, so a demand that
    lost two of them differs from it in nothing."""
    memo = docs.made(docs.line("March 3, 2031") + docs.BLANK + docs.line(docs.SENTENCE))
    home = _home(tmp_path)
    for kind, data in (("memo", memo), ("litigation", docs.REFERENCE)):
        folder = home / "library" / kind / "examples"
        folder.mkdir(parents=True)
        (folder / "example.docx").write_bytes(data)
        result_format.record_asked(home, [(kind, "")])
    draft = docs.made(docs.letter(mail="", typist=""))
    assert docs.differences(draft, memo) == []
    got = _run(home, draft)
    (found,) = [f for f in got["findings"] if f["code"] == "format_differs"]
    assert len(found["differences"]) == 2 and all("missing here" in d for d in found["differences"])
    # The sections check holds it to the letter's slot too, not the memo's: it is the letter's kind (its row's own
    # slot, and of its headings), and with one paper of the kind the missing heading is said once, as a line.
    assert got["structure"] == SOFT_ONCE
    (line,) = json.loads((home / result_check.CHECK_JSON).read_text())["findings"][-1:]
    assert line["part"] == "structure" and line["reference"].startswith("litigation/")


def test_a_new_version_answers_only_for_what_its_live_file_did_not_differ_in(tmp_path: Path) -> None:
    base = docs.made(docs.letter(mail=""))
    folders = [_home(tmp_path) / "inputs" / "examples" / "litigation"]
    worse = docs.made(docs.letter(mail="", typist=""))
    new = result_format.nearest(folders, worse, base)
    assert new is not None and len(new[1]) == 1 and new[1][0].startswith("closing block")
    assert result_format.nearest(folders, base, base) == ("litigation/example 1.docx", [], docs.REFERENCE)


def test_a_new_version_does_not_answer_for_the_odd_paragraphs_its_live_file_had(tmp_path: Path) -> None:
    """Their count and numbers are in the sentence, and a paragraph added changes both. FALSIFIER: compare sentences."""
    folders = [_home(tmp_path, example=docs.aligned(30, 0)) / "inputs" / "examples" / "litigation"]
    live = docs.aligned(30, 6)
    for new, lines in ((docs.aligned(31, 6), 0), (docs.aligned(30, 7), 0), (docs.aligned(30, 20), 1)):
        got = result_format.nearest(folders, new, live)
        assert got is not None and len(got.lines) == lines, got


def _said(rows: int, table: int = 1) -> str:
    return f"{rows} row{'' if rows == 1 else 's'} of table {table}: in the Word file and on no rendered page"


def _lost(table: str, gone: list[str]) -> list[str] | None:
    """What is said of a letter with ``table`` whose pages lack the rows of ``gone``."""
    data = docs.made(docs.letter(table=table))
    text = _whole(data)[0]
    for row in gone:
        assert row in text
        text = text.replace(row, "", 1)
    return result_format.off_the_pages(data, None, lambda _d: ["page 1 of 2\n", text])


def test_table_rows_missing_from_the_pages_are_one_more_line_with_an_example_or_without(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fault as it happened: every row set not to break, and the render held only the first."""
    table = docs.a_table(*ROWS, row_pr="<w:cantSplit/>")
    rows = [f"{n} of the long wall\n{140 + i}\n" for i, n in
            enumerate(("Amber", "Birch", "Cedar", "Dahlia", "Elder", "Fern", "Gorse"))]  # fmt: skip
    assert _lost(table, rows) == [_said(7)] and _lost(table, []) == []
    data = docs.made(docs.letter(table=table))
    kept = _whole(data)[0]
    for row in rows:
        kept = kept.replace(row, "", 1)
    monkeypatch.setattr(result_format, "render", lambda _d: [kept])
    bare = tmp_path / "bare" / "owed-1"
    voice_fake.laid(bare / "inputs" / "examples" / "litigation")  # no example, its voice all the same
    for home, note, shaped in ((_home(tmp_path, example=data), [], []), (bare, [paper_slot.EMPTY], [])):
        got = _run(home, data)
        (found,) = got["findings"]
        assert (found["code"], found["differences"]) == ("format_differs", [_said(7)])
        assert result_format.ROWS_SAY in found["say"] and [n["code"] for n in got["notes"]] == note
        assert got["structure"] == shaped  # the same document as its example: its sections differ in nothing
        assert _run(home, data)["ok"] is True  # looked at once, then the lead's to judge


def test_a_lost_row_is_found_though_its_words_stand_elsewhere_and_in_the_table_that_lost_it() -> None:
    """Unseen: two tables, a row said twice, words the body says too."""
    twice = [docs.a_cell("Birch of the long wall"), docs.a_cell("141", docs.RIGHT)]
    tables = docs.a_table(*ROWS[:3]) + docs.BLANK + docs.a_table(ROWS[0], twice, *ROWS[3:5])
    assert _lost(tables, ["Cedar of the long wall\n142\n"]) == [_said(1, 2)]
    assert _lost(tables, ["Birch of the long wall\n141\n"]) == [_said(1)]


def test_pages_that_cannot_be_read_are_a_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    for pages in (None, [], [""], ["glyphs no reader can tell"]):
        monkeypatch.setattr(result_format, "render", lambda _d, p=pages: p)
        got = _run(home, docs.REFERENCE)
        assert got["ok"] is True and [n["code"] for n in got["notes"]] == ["render_unchecked"]


@pytest.mark.skipif(not shutil.which("soffice"), reason="no LibreOffice on this machine")
def test_a_real_render_that_drops_a_tables_rows_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("pypdf")
    monkeypatch.undo()
    good = docs.made(docs.letter(table=docs.a_table(*ROWS)))
    assert result_format.off_the_pages(good, None, REAL_RENDER) == []
    tall = [[docs.a_cell(f"{n} " + "stood by the wall until noon " * 12), docs.a_cell(str(n))] for n in range(5)]
    held = '<w:cantSplit/><w:trHeight w:val="300" w:hRule="exact"/>'
    lost = result_format.off_the_pages(
        docs.made(docs.letter(table=docs.a_table(*tall, row_pr=held))), None, REAL_RENDER
    )
    assert lost and "of table 1" in lost[0]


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
        lost = result_format.lost_rows(data, pages)
        assert lost is not None and [r.table for r in lost] == [1] * gone
        dropped.append(gone)
    if not any(dropped):
        pytest.skip("this LibreOffice and its fonts render every one of these tables whole")


# -- good tables that were read as lost (review of #4738) ----------------------------------------


def _merged(name: str, amounts: tuple[str, ...]) -> str:
    """A name cell merged downward, the name typed in every cell of it."""
    rows = []
    for n, amount in enumerate(amounts):
        mark = '<w:vMerge w:val="restart"/>' if n == 0 else "<w:vMerge/>"
        rows.append([docs.a_cell(name).replace("<w:tcPr>", f"<w:tcPr>{mark}"), docs.a_cell(amount, docs.RIGHT)])
    return docs.a_table(*rows)


def _field(code: str, kept: str) -> str:
    """A complex field with the result Word last kept."""
    mark = '<w:r><w:fldChar w:fldCharType="{}"/></w:r>'.format
    said = f'<w:r><w:instrText xml:space="preserve"> {code} </w:instrText></w:r>'
    return f"<w:p>{mark('begin')}{said}{mark('separate')}{docs.docs.run(kept)}{mark('end')}</w:p>"


def _simple(code: str, kept: str) -> str:
    return f'<w:p><w:fldSimple w:instr=" {code} ">{docs.docs.run(kept)}</w:fldSimple></w:p>'


def _of(*paragraphs: str) -> str:
    """A table of one row for each paragraph."""
    rows = "".join(f"<w:tr><w:tc><w:tcPr/>{p}</w:tc></w:tr>" for p in paragraphs)
    return f"<w:tbl><w:tblPr><w:tblBorders>{docs.GRID}</w:tblBorders></w:tblPr>{rows}</w:tbl>"


def _apart(text: str, by: int) -> str:
    return docs.line(text, f'<w:spacing w:val="{by}"/>')


PICTURED = docs.line("lmnq", font="Wingdings")
#: (what it is, the table, what its pages say where they do not say what was typed)
GOOD = {
    "a name typed in merged cells": (_merged("Orla Fenwick of the Wall", ("$75", "$80", "$1,204")), None),
    "unseen: two merged names": (_merged("Orla Fenwick", ("$75", "$9")) + docs.BLANK + _merged("Tamsin", ("1", "2", "3")), None),
    "a date field": (_of(_field("DATE", "March 3, 2031"), _field("SAVEDATE", "April 9, 2031")), None),
    "a title and a reference with no target": (_of(_field("TITLE", "An old title"), _field("REF gone", "Section 12")), None),
    "unseen: simple fields and a file name": (_of(_simple("DATE", "March 3, 2031"), _simple("PAGEREF gone", "417"),
                                                  _field("FILENAME", "kept-name-before.docx")), None),
    "a header with its letters apart": (_of(_apart("DATE", 30), _apart("SUM DUE", 60)), None),
    "unseen: letters apart in narrow cells side by side": (docs.a_table([
        docs.a_cell(t).replace("<w:rPr>", '<w:rPr><w:spacing w:val="50"/>')
        for t in ("Date due", "Paid to", "Sum left")]), None),
    "Chinese and Thai": (_of(docs.line("\u706f\u5854\u5b88\u62a4\u4eba"), docs.line("\u0e1c\u0e39\u0e49\u0e14\u0e39\u0e41\u0e25")), None),
    "unseen: Amharic, and marks in a picture font": (_of(docs.line("\u1230\u120b\u121d"), PICTURED), None),
}  # fmt: skip


@pytest.mark.skipif(not shutil.which("soffice"), reason="no LibreOffice on this machine")
@pytest.mark.parametrize("what", GOOD)
def test_a_good_table_is_never_said_to_be_lost(what: str) -> None:
    pytest.importorskip("pypdf")
    data = docs.made(docs.letter(table=GOOD[what][0]))
    assert result_format.off_the_pages(data, None, REAL_RENDER) == []


def _by_pages(table: str, was: str, now: str) -> list[str] | None:
    data = docs.made(docs.letter(table=table))
    text = _whole(data)[0]
    assert was in text
    return result_format.off_the_pages(data, None, lambda _d: [text.replace(was, now)])


@pytest.mark.parametrize(
    ("what", "swap"),
    [
        ("a name typed in merged cells", ("Orla Fenwick of the Wall\n$80\nOrla Fenwick of the Wall\n$1,204", "$80\n$1,204")),
        ("a date field", ("March 3, 2031\nApril 9, 2031", "12/16/31\n12/16/31")),
        ("a title and a reference with no target", ("An old title\nSection 12", "Error: Reference source not found")),
        ("unseen: simple fields and a file name", ("March 3, 2031\n417\nkept-name-before.docx", "12/16/31\ndocument.docx")),
        ("a header with its letters apart", ("DATE\nSUM DUE", "D A T E\nS U M D U E")),
        ("unseen: letters apart in narrow cells side by side",
         ("Date due\nPaid to\nSum left",
          "D a t e P a i d S u m\nd u e t o l e f t")),
        ("Chinese and Thai", ("\u706f\u5854\u5b88\u62a4\u4eba\n\u0e1c\u0e39\u0e49\u0e14\u0e39\u0e41\u0e25", "")),
        ("unseen: Amharic, and marks in a picture font", ("\u1230\u120b\u121d\nlmnq", "\uf06c")),
    ],
)  # fmt: skip
def test_the_same_tables_by_the_pages_they_gave(what: str, swap: tuple[str, str]) -> None:
    """The same without LibreOffice, so every machine runs it: what the pages said in place of what was typed."""
    assert _by_pages(GOOD[what][0], *swap) == []


def test_a_lost_row_beside_a_field_is_still_said() -> None:
    mixed = _of(_field("DATE", "March 3, 2031"), docs.line("Gorse stood alone on the pier"))
    assert _by_pages(mixed, "March 3, 2031\nGorse stood alone on the pier", "12/16/31") == [_said(1)]


# -- a new version of the firm's own file -------------------------------------------------------------------------


def test_a_new_version_answers_only_for_the_rows_its_live_file_did_not_lose() -> None:
    """FALSIFIER: judge the new version alone and the firm's own table, as the firm made it, refuses it for good."""
    lost = ["Cedar of the long wall\n142\n", "Dahlia of the long wall\n143\n"]
    base = docs.made(docs.letter(table=docs.a_table(*ROWS)))
    asked: list[bytes] = []

    def pages(also: str = "") -> Any:
        def of(data: bytes) -> list[str]:
            asked.append(data)
            text = _whole(data)[0]
            for row in [*lost, *([also] if also and data != base else [])]:
                text = text.replace(row, "", 1)
            return [text]

        return of

    new = docs.made(docs.letter(table=docs.a_table(*ROWS), address=4))
    assert result_format.off_the_pages(new, base, pages()) == []
    assert result_format.off_the_pages(new, base, pages("Elder of the long wall\n144\n")) == [_said(1)]
    assert base in asked
    asked.clear()
    assert result_format.off_the_pages(new, base, lambda d: asked.append(d) or _whole(d)) == []
    assert asked == [new]  # the live file is rendered only when the new one lost rows


def test_the_check_gives_the_live_files_bytes_to_the_pages_check(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path)
    base = docs.made(docs.letter(table=docs.a_table(*ROWS)))
    live = home / "case-files" / "files"
    live.mkdir(parents=True)
    (live / "f1 Letter.docx").write_bytes(base)
    monkeypatch.setattr(result_format, "render", lambda d: [_whole(d)[0].replace("Cedar of the long wall\n142\n", "")])
    made = home.parent / "new.docx"
    made.write_bytes(docs.made(docs.letter(table=docs.a_table(*ROWS), address=4)))
    result = {"form": "revision", "files": [{"path": str(made), "file_id": "f1"}]}
    result_check.run(home, DEMAND, result, owed="owed-1")
    assert "rendered page" not in (home / result_check.CHECK_JSON).read_text()


# -- an error here is a note, and a format finding passes beside any other -----------------------------------------


@pytest.mark.parametrize("broke", [ImportError("invented"), KeyError("invented"), RecursionError()])
def test_an_error_in_either_comparison_is_a_note_never_a_crash(tmp_path: Path, monkeypatch, broke, capsys) -> None:
    def breaks(*_a: Any, **_k: Any) -> Any:
        raise broke

    home = _home(tmp_path)
    monkeypatch.setattr(result_format, "nearest", breaks)
    monkeypatch.setattr(result_format, "render", breaks)
    got = _run(home, docs.REFERENCE)
    assert got["ok"] is True
    assert [n["code"] for n in got["notes"]] == ["no_example_compared", "render_unchecked"]
    assert got["structure"] == [("notes", "structure_unchecked")]  # the sections check chooses by nearest too
    assert "invented" not in capsys.readouterr().err  # the error's kind only


def test_nothing_here_refuses_a_filing_for_good(tmp_path: Path, monkeypatch) -> None:
    """Lost rows, named differences and pages that render another way each time, through the lead's two checks and the
    one before filing: refused once, passed from the second."""
    from workrunner_adapters import handover_from_worker, handover_staged

    home = _home(tmp_path)
    draft = docs.made(docs.letter(mail="", typist="", table=docs.a_table(*ROWS)))
    gone = iter(
        (["Cedar of the long wall\n142\n"], ["Elder of the long wall\n144\n", "Gorse of the long wall\n146\n"], [])
    )

    def drawn(data: bytes) -> list[str]:
        text = _whole(data)[0]
        for row in next(gone):
            text = text.replace(row, "", 1)
        return [text]

    monkeypatch.setattr(result_format, "render", drawn)
    first = _run(home, draft)
    (found,) = first["findings"]
    assert found["code"] == "format_differs" and first["structure"] == SOFT_ONCE
    assert found["differences"][-1] == _said(1) and len(found["differences"]) > 2
    second = _run(home, draft)
    assert second["ok"] is True and second["notes"][0]["differences"][-1] == _said(2)
    assert second["structure"] == SOFT_THEN
    monkeypatch.setenv("OPS_INBOX", str(tmp_path / "inbox"))

    def seat(op: str, _args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "row": DEMAND} if op == "handover_row" else {"ok": True}

    result = {"form": "new_document", "files": [{"path": str(home.parent / "Letter.docx")}]}
    assert handover_from_worker.stage_result(seat, home, "owed-1", result) == handover_staged.ENDING


def test_a_format_finding_passes_the_second_time_beside_a_finding_that_does_not(tmp_path: Path) -> None:
    home = _home(tmp_path)
    draft = docs.made(docs.letter(mail="", typist=docs.BLANK + docs.line("Number 123-45-6789")))
    assert {f["code"] for f in _run(home, draft)["findings"]} == {"format_differs", "ssn_in_file"}
    for _ in range(2):
        got = _run(home, draft)
        assert {f["code"] for f in got["findings"]} == {"ssn_in_file"} and got["repeat"] is True
        assert "format_differs" in {n["code"] for n in got["notes"]}


@pytest.mark.parametrize("example", [True, False])
def test_a_pleadings_caption_is_said_to_be_unchecked_and_never_refused(tmp_path: Path, example: bool) -> None:
    """FALSIFIER: say nothing and a pass reads as the caption checked too; say it of a letter and it is not true."""
    from packs.law_ca.tests import revise_support

    home = _home(tmp_path, "osc_response", revise_support.brief())
    if not example:
        shutil.rmtree(home / "inputs")
    row = {"id": "owed-1", "matter_id": "m-1", "document_class": "osc_response"}
    (home / "library" / "osc_response" / "examples").mkdir(parents=True)
    if example:
        (home / "library" / "osc_response" / "examples" / "example.docx").write_bytes(revise_support.brief())
    got = _run(home, revise_support.brief(), row)
    note = {"code": "caption_not_checked", "file": "Letter.docx", "say": result_format.CAPTION_SAY}
    assert got["notes"].count(note) == int(example) and note["code"] not in {f["code"] for f in got["findings"]}
    assert (paper_slot.EMPTY in {n["code"] for n in got["notes"]}) is not example  # with none, nothing is compared
    made = [("Letter.docx", docs.REFERENCE, None), ("Pleading.docx", revise_support.brief(), None)]
    _found, notes = result_format.named(home, row, made, [])
    assert [n["file"] for n in notes if n["code"] == "caption_not_checked"] == ["Pleading.docx"] * example


# -- a paper is compared with its own slot's papers only (paper_slot.py, 2026-12-22) ------------------------------

OFF = docs.made(docs.letter(regarding=docs.line("RE: Fenwick v. Reeve", font="Arial")))  # set unlike the example


def _stocked(home: Path, slot: str, example: bytes, signer: str = "") -> None:
    folder = home / "library" / slot / "examples"
    folder.mkdir(parents=True)
    (folder / "example 1.docx").write_bytes(example)
    who = {"name": signer, "key": "a-2"} if signer else {}
    tier = "attorney" if signer else "firm"
    (folder / CHOICE).write_text(json.dumps({"attorney": who, "examples": [{"name": "example 1.docx", "tier": tier}]}))
    voice_fake.laid(folder)


def _laid_empty(home: Path, slot: str) -> None:
    folder = home / "library" / slot / "examples"
    folder.mkdir(parents=True)
    (folder / CHOICE).write_text(json.dumps({"attorney": {}, "base": [], "examples": [], "others": []}))
    voice_fake.laid(folder)


PETITION = {"id": "owed-1", "matter_id": "m-1", "document_class": "wharf_petition"}


def test_an_empty_own_slot_beside_two_stocked_kinds_is_one_note_and_nothing_compared(tmp_path: Path) -> None:
    """As it happened: the row's own slot laid with nothing, two other kinds stocked, one of them the lead's last pull
    that held any. FALSIFIER: compare with the last pull's examples, or the nearest of all, and the paper is refused
    for its format, its caption is said unchecked, and its signer is looked for in another kind's paper."""
    home = tmp_path / "workrunner" / "owed-1"
    _laid_empty(home, "wharf_petition")
    _stocked(home, "lamp_notice", docs.REFERENCE, signer="Tamsin Reeve")
    _stocked(home, "buoy_reply", docs.REFERENCE)
    result_format.record_asked(home, [("buoy_reply", "")])
    got = _run(home, OFF, PETITION)
    note = {"code": paper_slot.EMPTY, "file": "Letter.docx", "slot": "wharf_petition",
            "say": paper_slot.SAY[paper_slot.EMPTY]}  # fmt: skip
    assert got["ok"] is True and got["findings"] == [] and got["structure"] == []
    assert [n for n in got["notes"] if n["code"] == paper_slot.EMPTY] == [note]
    assert not {"format_differs", "caption_not_checked", "signer_not_named"} & {n["code"] for n in got["notes"]}


def test_a_stocked_own_slot_is_the_only_one_compared(tmp_path: Path) -> None:
    home = tmp_path / "workrunner" / "owed-1"
    _stocked(home, "wharf_petition", docs.REFERENCE)
    _stocked(home, "lamp_notice", OFF)  # another kind, the very paper drafted: the nearest of all would pass it
    result_format.record_asked(home, [("lamp_notice", "")])
    assert result_format.examples_dirs(home, PETITION) == [home / "library" / "wharf_petition" / "examples"]
    (found,) = [f for f in _run(home, OFF, PETITION)["findings"] if f["code"] == "format_differs"]
    assert found["reference"] == "wharf_petition/example 1.docx" and found["differences"]


def test_replay_a_paper_set_unlike_its_own_slots_example_is_still_refused(tmp_path: Path) -> None:
    """The class of miss the format check was built for (2026-12-16) still fails: a paper differing from its own
    slot's example, laid out as the claim laid it, with no other kind in the home."""
    home = _home(tmp_path)
    got = _run(home, OFF)
    assert got["ok"] is False and [f["code"] for f in got["findings"]] == ["format_differs"]
    assert got["findings"][0]["reference"].endswith("example 1.docx")


def _with_markup(data: bytes, dates: list[str]) -> bytes:
    """``data`` with one tracked insertion per date, by another author, after its first paragraph's first run."""
    import io
    import zipfile

    src = zipfile.ZipFile(io.BytesIO(data))
    parts = {n: src.read(n) for n in src.namelist()}
    ins = b"".join(
        f'<w:ins w:id="{90 + i}" w:author="Someone" w:date="{d}"><w:r><w:t>added</w:t></w:r></w:ins>'.encode()
        for i, d in enumerate(dates)
    )
    doc = parts["word/document.xml"]
    at = doc.index(b"</w:r>") + len(b"</w:r>")
    parts["word/document.xml"] = doc[:at] + ins + doc[at:]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for n, b in parts.items():
            out.writestr(n, b)
    return buf.getvalue()


def test_markup_the_source_carried_is_counted_for_the_lead_and_the_leads_own_is_not(tmp_path: Path) -> None:
    """Review of #4869, item 2: the shared check removes a new document's tracked changes made before the row
    started (they came with the file it was built from) and says how many; one made since is the lead's, kept."""
    row = {**DEMAND, "claimed_at": "2026-03-04T05:06:00Z"}
    draft = _with_markup(docs.made(docs.letter(address=4)), ["2025-01-01T00:00:00Z", "2026-03-04T06:00:00Z"])
    got = _run(_home(tmp_path), draft, row)
    (said,) = [n for n in got["notes"] if n["code"] == "source_markup_removed"]
    assert said["what"] == "1 tracked changes and 0 comments" and said["file"] == "Letter.docx"


def test_the_shared_check_is_given_the_slots_accepted_base_and_the_rows_start(tmp_path: Path) -> None:
    """Only the slot's base folder is a base (library_lead.lay_out writes the seat's ``base`` answer there, the ledger's
    entries accepted as bases, seat_scripts.py): the kept example of another matter beside it never is."""
    home = _home(tmp_path)  # a kept example laid at inputs/examples/litigation
    (home / "inputs" / "base").mkdir()
    (home / "inputs" / "base" / "Base.docx").write_bytes(b"the firm's accepted base")
    row = {**DEMAND, "envelope": {}, "claimed_at": "2026-03-04T05:06:00Z"}
    checks = result_format.filing_checks(home, row, flow.checks_for("law_ca", [], ""))
    assert checks.bases == (b"the firm's accepted base",) and checks.since == "2026-03-04T05:06:00Z"


def test_unseen_a_draft_started_from_a_kept_example_is_refused_and_one_from_the_base_files(tmp_path: Path) -> None:
    """The same footer field over another matter's finished document (a kept example) and over the firm's base: the
    example is never passed as a base, so its words excuse nothing (records_contract/borrowed.py findings)."""
    from records_contract import borrowed

    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    field = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> DOCPROPERTY ClientName </w:instrText>'
             '</w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>Rae Sample</w:t></w:r>'
             '<w:r><w:fldChar w:fldCharType="end"/></w:r>')  # fmt: skip
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f"<w:document {w}><w:body><w:p/></w:body></w:document>")
        z.writestr("word/footer1.xml", f"<w:ftr {w}><w:p>{field}</w:p></w:ftr>")
        z.writestr("docProps/custom.xml", '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
                   'custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
                   '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="ClientName">'
                   '<vt:lpwstr>Rae Sample</vt:lpwstr></property></Properties>')  # fmt: skip
    paper = buf.getvalue()
    row = {**DEMAND, "envelope": {}}
    home = tmp_path / "workrunner" / "owed-1"
    slot = home / "library" / "litigation"  # the lead's own library pull (paper_slot.pulled), as library_lead lays it
    for sub in ("examples", "base"):
        (slot / sub).mkdir(parents=True)
    (slot / "examples" / "choice.json").write_text("{}", encoding="utf-8")
    (slot / "examples" / "example 1.docx").write_bytes(paper)  # another matter's finished document, kept
    from_example = result_format.filing_checks(home, row, flow.checks_for("law_ca", [], ""))
    assert from_example.bases == ()
    assert [f["code"] for f in borrowed.findings(paper, "m-1", bases=from_example.bases)] == [borrowed.FIELD]
    (slot / "base" / "Form.docx").write_bytes(paper)  # the same file accepted as the firm's base
    from_base = result_format.filing_checks(home, row, flow.checks_for("law_ca", [], ""))
    assert borrowed.findings(paper, "m-1", bases=from_base.bases) == []


def test_a_locked_fields_shown_words_are_text_the_leads_content_checks_read() -> None:
    """Why the rule is sound (records_contract/borrowed.py findings): after the reset a footer field is locked to its
    result, and that result is in the text result_sweep.paragraphs gives every content check, its code never."""
    from records_contract import borrowed

    from workrunner_adapters import result_sweep

    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    field = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> DOCPROPERTY Company </w:instrText></w:r>'
             '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>Sample Firm Shown</w:t></w:r>'
             '<w:r><w:fldChar w:fldCharType="end"/></w:r>')  # fmt: skip
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "word/document.xml", f"<w:document {w}><w:body><w:p><w:r><w:t>Body</w:t></w:r></w:p></w:body></w:document>"
        )
        z.writestr("word/footer1.xml", f"<w:ftr {w}><w:p>{field}</w:p></w:ftr>")
        z.writestr("docProps/app.xml", '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
                   'extended-properties"><Company>Sample Firm Stored</Company></Properties>')  # fmt: skip
    filed = borrowed.reset(buf.getvalue())
    assert b'w:fldLock="1"' in zipfile.ZipFile(io.BytesIO(filed)).read("word/footer1.xml")
    footer = [p.text for p in result_sweep.paragraphs(filed) or [] if p.part == "footer"]
    assert footer == ["Sample Firm Shown"]  # the result the reader sees; never "DOCPROPERTY", never the stored value
