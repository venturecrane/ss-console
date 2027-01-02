"""The matter found and set, its files fetched and their pages read: against the fake seat, every value invented."""

from __future__ import annotations

import io
import json
import os
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from document_deliverables.seat.wire import case_turn, seat_bound
from document_deliverables.matter_file.papers.case_file import FEW_WORDS
from document_deliverables.matter_file.papers.store import PageStore
from records_contract import first_copy

from records_contract import case_words

from document_deliverables.matter_file import files
from document_deliverables.plumbing import CASE_FILES, LISTING, PAGES, Row
from document_deliverables.seat import ops
from document_deliverables.tests.plumbing.fake_seat import AFTER, MATTER, ROW, FakeSeat, Killed, killed_everywhere, sha

ELSEWHERE = "matter-2"
NOT_HERE = "That file is not here: `fetch` it first, by its id from `list`."
ENOUGH = "word " * FEW_WORDS


def word_file(body: str, footnote: str = "") -> bytes:
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        p = "<w:p><w:r><w:t>{}</w:t></w:r></w:p>".format
        z.writestr(
            "word/document.xml", f"<w:document {ns}><w:body>{body if '<' in body else p(body)}</w:body></w:document>"
        )
        if footnote:
            z.writestr("word/footnotes.xml", f'<w:n {ns}><w:footnote w:id="1">{p(footnote)}</w:footnote></w:n>')
    return out.getvalue()


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / ROW


@pytest.fixture
def seat() -> FakeSeat:
    made = FakeSeat()
    made.add_matter(ELSEWHERE, "2002", "Invented Two")
    return made


def row_of(seat: FakeSeat) -> Row:
    raw = ops.handed_row(seat, owed_id=ROW)["row"]
    return Row(ROW, raw["request_ref"], raw["claimed_at"], raw["matter_id"])


def said(run: Callable[[list[str]], bool]) -> tuple[bool, str]:
    lines: list[str] = []
    return run(lines), "\n".join(lines)


def fetch(seat: FakeSeat, home: Path, *ids: str) -> tuple[bool, str]:
    return said(lambda out: files.fetch(seat, home, row_of(seat), list(ids), out.append))


def read(seat: FakeSeat, home: Path, fid: str, pages: str) -> tuple[bool, str]:
    return said(lambda out: files.pages(seat, home, row_of(seat), fid, files.pages_named(pages), out.append))


@pytest.fixture
def layers(monkeypatch: pytest.MonkeyPatch) -> dict[bytes, list[str] | None]:
    """A file's own page texts by its bytes, in place of the PDF library, which CI does not have: each is a PDF."""
    held: dict[bytes, list[str] | None] = {}
    monkeypatch.setattr(files, "_layers", lambda path: held.get(path.read_bytes()))
    laid = files.laid
    monkeypatch.setattr(files, "laid", lambda p, *more: (None, "") if p.read_bytes() in held else laid(p, *more))
    return held


# -- the matter ----------------------------------------------------------------------------------------------------------


def test_matters_are_found_into_a_file_and_none_found_says_what_to_try(seat: FakeSeat, home: Path) -> None:
    ok, words = said(lambda out: files.cases(seat, home, "invented", out.append))
    assert ok and words.startswith("2 found") and "Invented" not in words
    assert (home / files.FOUND).read_text().splitlines()[1].startswith("2002 | matter-2 | Invented Two")
    ok, words = said(lambda out: files.cases(seat, home, "nobody", out.append))
    assert ok and "Try other spellings" in words
    assert not said(lambda out: files.cases(seat, home, "x" * 121, out.append))[0]


def set_matter(seat: FakeSeat, home: Path, number: str, matter: str) -> tuple[bool, str]:
    return said(lambda out: files.set_matter(seat, home, row_of(seat), number, matter, out.append))


def test_a_matter_is_set_once_and_a_refusal_is_said_plainly(seat: FakeSeat, home: Path) -> None:
    ok, words = set_matter(seat, home, "1001", ELSEWHERE)
    assert not ok and "not the same matter" in words
    assert set_matter(seat, home, "2002", ELSEWHERE)[0] and seat.rows[ROW]["matter_id"] == ELSEWHERE
    asked = len(seat.writes())
    assert set_matter(seat, home, "2002", ELSEWHERE)[0] and len(seat.writes()) == asked
    seat.call("handover_stage", owed_id=ROW)
    ok, words = set_matter(seat, home, "1001", MATTER)
    assert not ok and "can no longer be changed. Nothing was changed." in words


def test_a_lost_answer_is_looked_up_and_never_asked_again_blind(seat: FakeSeat, home: Path) -> None:
    seat.fail(AFTER, "connection_reset_error", "handover_matter")
    assert set_matter(seat, home, "2002", ELSEWHERE)[0]
    assert [w["op"] for w in seat.writes()] == ["handover_matter"]
    seat.fail(error="seat_unreachable", op="handover_matter")
    ok, words = set_matter(seat, home, "1001", MATTER)
    assert not ok and "was not seen to be set (seat_unreachable)" in words


def test_a_death_anywhere_sets_the_matter_once(tmp_path: Path) -> None:
    def make() -> FakeSeat:
        made = FakeSeat()
        made.add_matter(ELSEWHERE, "2002", "Invented Two")
        return made

    def check(seat: FakeSeat) -> None:
        assert seat.rows[ROW]["matter_id"] == ELSEWHERE
        assert len(seat.writes(landed=True)) == 1

    def run(seat: FakeSeat) -> None:
        got = ops.handed_row(seat, owed_id=ROW)
        if got["ok"]:  # the gate: a row that cannot be read stops the command
            row = Row(ROW, "", "", got["row"]["matter_id"])
            files.set_matter(seat, tmp_path, row, "2002", ELSEWHERE, lambda _: None)

    assert killed_everywhere(make, run, check=check) >= 8


# -- the files -----------------------------------------------------------------------------------------------------------


def test_files_are_listed_and_fetched_by_id_as_they_are_now(seat: FakeSeat, home: Path) -> None:
    one, two = seat.add_file("One.txt", b"one"), seat.add_file("Same.txt", b"two")
    ok, words = said(lambda out: files.list_files(seat, home, row_of(seat), out.append))
    assert ok and "2 files on the matter" in words and len(json.loads((home / LISTING).read_text())) == 2
    ok, words = fetch(seat, home, one, two, "gone")
    assert not ok and "NOT FETCHED gone: not_held" in words
    assert {p.name: p.read_bytes() for p in (home / CASE_FILES).iterdir()} == {
        f"{one} One.txt": b"one",
        f"{two} Same.txt": b"two",
    }


@pytest.mark.parametrize("freed", [True, False])
def test_a_listing_waits_while_two_others_run_and_then_goes_anyway(
    freed: bool, seat: FakeSeat, home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The seat takes a turn (seat/wire/seat.py) and waits for one only where the command says it may: here."""
    monkeypatch.setenv(case_turn.DIR_ENV, str(tmp_path / "turns"))
    monkeypatch.delenv(case_turn.REHEARSAL_ENV, raising=False)
    monkeypatch.setattr(case_turn, "WAIT_S", 0.2)
    held = [case_turn._free(), case_turn._free()]
    assert None not in held and case_turn._free() is None
    looks: list[float] = []

    def pause(seconds: float) -> None:
        looks.append(seconds)
        if freed and len(looks) == 1:
            os.close(held.pop())
        real(min(seconds, 0.05))

    real, listed, waited = time.sleep, seat._op_matter_listing, list[float]()
    monkeypatch.setattr(case_turn.time, "sleep", pause)

    def walk(matter_id: str) -> dict[str, Any]:
        with case_turn.turn(seat_bound.WORKSPACE_MARK):
            waited.append(case_turn.waited())
            return listed(matter_id)

    seat._op_matter_listing = walk  # type: ignore[method-assign] - the real seat's own turn around it
    ok, words = said(lambda out: files.list_files(seat, home, row_of(seat), out.append))
    assert ok and "0 files on the matter" in words
    assert looks and waited[0] > 0 and (len(looks) == 1) is freed
    for fd in held:
        os.close(fd or 0)


def test_a_fetch_cut_short_leaves_no_half_file_to_be_read(seat: FakeSeat, home: Path) -> None:
    fid = seat.add_file("One.txt", b"one")

    class CutShort(FakeSeat):
        def _op_pull_files(self, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> Any:
            (Path(dest) / files[fid]).write_bytes(b"o")
            return {"ok": False, "error": "connection_reset_error"}

    broken = CutShort()
    broken.matters = seat.matters
    assert not fetch(broken, home, fid)[0]
    assert files.fetched(home, fid) is None
    assert fetch(seat, home, fid)[0] and [p.name for p in (home / CASE_FILES).iterdir()] == [f"{fid} {fid}"]


def test_the_first_copy_fetched_is_remembered_until_the_work_starts_over(seat: FakeSeat, home: Path) -> None:
    fid = seat.add_file("One.txt", b"one")
    assert first_copy.sha(home, fid) == ""
    fetch(seat, home, fid)
    seat.matters[MATTER]["files"][fid]["data"] = b"two"
    fetch(seat, home, fid)
    copy = files.fetched(home, fid)
    assert copy and copy.read_bytes() == b"two" and first_copy.sha(home, fid) == sha(b"one")
    first_copy.start_over(home, fid)
    first_copy.start_over(home, fid)  # cut short and done again: nothing to break
    assert files.fetched(home, fid) is None and first_copy.sha(home, fid) == ""
    fetch(seat, home, fid)
    assert first_copy.sha(home, fid) == sha(b"two")


def test_another_matter_and_back_never_loses_which_copy_the_work_began_from(seat: FakeSeat, home: Path) -> None:
    """The client saved newer words meanwhile: forgetting the first copy, the old work would be saved over them."""
    fid = seat.add_file("One.txt", b"one")
    fetch(seat, home, fid)
    seat.matters[MATTER]["files"][fid]["data"] = b"the client's own newer words"
    assert set_matter(seat, home, "2002", ELSEWHERE)[0]
    assert said(lambda out: files.list_files(seat, home, row_of(seat), out.append))[0]
    assert files.fetched(home, fid) is None  # the other matter's work never sees it
    assert set_matter(seat, home, "1001", MATTER)[0]
    assert fetch(seat, home, fid)[0]
    assert first_copy.sha(home, fid) == sha(b"one")


def test_a_first_copy_is_on_record_before_it_can_be_worked_from(
    seat: FakeSeat, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fid = seat.add_file("One.txt", b"one")

    def killed(self: Path, target: Path) -> Path:
        raise Killed

    with monkeypatch.context() as cut:
        cut.setattr(Path, "rename", killed)
        with pytest.raises(Killed):
            fetch(seat, home, fid)
    assert files.fetched(home, fid) is None and first_copy.sha(home, fid) == sha(b"one")


@pytest.mark.parametrize("held", ["", "half", "x" * 64])
def test_a_record_of_the_first_copy_that_is_broken_is_never_none(held: str, home: Path) -> None:
    files.whole(first_copy.path(home, "f-1"), held)
    with pytest.raises(ValueError, match="unreadable"):
        first_copy.sha(home, "f-1")


def test_a_name_no_disk_takes_is_made_one_it_does(home: Path) -> None:
    files.whole(home / LISTING, json.dumps([{"id": "f-1", "name": "a/b" + "n" * 300, "ext": ".pdf"}]))
    shown = files._shown(home, "f-1")
    assert shown.startswith("f-1 bnn") and shown.endswith("n.pdf") and len(shown.encode()) == 200
    assert files._shown(home, "f-2") == "f-2 f-2"


def test_nothing_is_fetched_or_listed_with_no_matter(seat: FakeSeat, home: Path) -> None:
    seat.rows[ROW]["matter_id"] = ""
    assert fetch(seat, home, "file-1") == (False, files.NO_MATTER)
    assert said(lambda out: files.list_files(seat, home, row_of(seat), out.append)) == (False, files.NO_MATTER)


def test_a_file_of_the_matter_set_before_is_never_left_to_be_used(seat: FakeSeat, home: Path) -> None:
    fid = seat.add_file("One.txt", b"one")
    fetch(seat, home, fid)
    assert set_matter(seat, home, "2002", ELSEWHERE)[0]
    assert read(seat, home, fid, "1") == (False, NOT_HERE)
    assert not (home / CASE_FILES).exists()
    ok, words = fetch(seat, home, fid)
    assert not ok and f"NOT FETCHED {fid}" in words


def test_a_file_the_client_changed_loses_the_pages_read_of_it(
    seat: FakeSeat, home: Path, layers: dict[bytes, list[str] | None]
) -> None:
    fid = seat.add_file("One.pdf", b"old")
    layers |= {b"old": ["old " + ENOUGH], b"new": [""]}
    files.list_files(seat, home, row_of(seat), lambda _: None)
    fetch(seat, home, fid)
    assert read(seat, home, fid, "1")[0]
    kept = seat.matters[MATTER]["files"][fid]
    kept["data"], kept["name"] = b"new", "Renamed.pdf"
    files.list_files(seat, home, row_of(seat), lambda _: None)
    fetch(seat, home, fid)
    assert [p.name for p in (home / CASE_FILES).iterdir()] == [f"{fid} Renamed.pdf"]
    assert not (home / PAGES / fid / "1.txt").exists()
    assert "UNREAD: pages 1" in read(seat, home, fid, "1")[1]


# -- the pages -----------------------------------------------------------------------------------------------------------


def test_a_saved_reading_comes_first_then_the_pages_own_text_and_the_rest_is_said_unread(
    seat: FakeSeat, home: Path, layers: dict[bytes, list[str] | None]
) -> None:
    fid = seat.add_file("One.pdf", b"pdf")
    layers[b"pdf"] = ["layer one", "layer two " + ENOUGH, "", "stamp"]
    seat.readings[sha(b"pdf")] = {1: "saved one"}
    assert read(seat, home, fid, "1") == (False, NOT_HERE)
    fetch(seat, home, fid)
    ok, words = read(seat, home, fid, "1-4,9")
    folder = home / PAGES / fid
    assert not ok and "has 4 pages and no more" in words
    assert (folder / "1.txt").read_text() == f"=== {fid} | page 1 ===\nsaved one\n"
    assert "layer two" in (folder / "2.txt").read_text() and not (folder / "3.txt").exists()
    assert "Pages 1-2, 4 are in" in words and "UNREAD: pages 3: they have no text" in words
    assert "Pages 4 hold only a few words" in words and "saved one" not in words


def test_an_agents_own_reading_is_kept_marked_and_never_written_over(
    seat: FakeSeat, home: Path, layers: dict[bytes, list[str] | None], tmp_path: Path
) -> None:
    fid = seat.add_file("Scan.pdf", b"scan")
    layers[b"scan"] = ["", "stamp"]
    fetch(seat, home, fid)
    mine = tmp_path / "mine.txt"

    def save(page: str) -> tuple[bool, str]:
        return said(lambda out: files.save(home, row_of(seat), fid, page, mine, out.append))

    assert "could not be read as plain text" in save("1")[1]
    mine.write_text("what I saw")
    assert not save("3")[0] and not save("0")[0] and not save("../1")[0]
    assert save("2")[0]
    kept = home / PAGES / fid / "2.txt"
    assert kept.read_text() == f"=== {fid} | page 2 | {files.BY_AGENT} ===\nwhat I saw\n"
    seat.readings[sha(b"scan")] = {2: "another reading"}
    assert read(seat, home, fid, "2")[0] and "what I saw" in kept.read_text()


def test_a_page_this_workspace_already_paid_for_is_never_said_unread(
    seat: FakeSeat, home: Path, layers: dict[bytes, list[str] | None]
) -> None:
    fid = seat.add_file("Scan.pdf", b"scan")
    layers[b"scan"] = ["", "stamp", ""]
    fetch(seat, home, fid)
    store = PageStore(home.parent / files.STORE, work_kind="drafting", log=lambda _: None)
    for page in (1, 2):
        store.put(sha(b"scan"), page, "0123456789ab", f"paid for {page}", matter_id=MATTER, stop_reason="end_turn")
    seat.readings[sha(b"scan")] = {2: "the seat's own"}
    ok, words = read(seat, home, fid, "1-3")
    folder = home / PAGES / fid
    assert not ok and "Pages 1-2 are in" in words and "UNREAD: pages 3" in words
    assert "paid for 1" in (folder / "1.txt").read_text() and "the seat's own" in (folder / "2.txt").read_text()
    seat.fail(error="seat_unreachable", op="page_readings")
    assert "Pages 1-2 are in" in read(seat, home, fid, "1-2")[1]
    assert "paid for 2" in (folder / "2.txt").read_text()


def test_a_fetched_paper_is_listed_until_each_page_without_words_was_looked_at(
    seat: FakeSeat, home: Path, layers: dict[bytes, list[str] | None], tmp_path: Path
) -> None:
    """A scan, a scan under a received stamp, one that will not open, and papers there is nothing to say of."""
    scan, typed, shut = b"%PDF-scan", b"%PDF-typed", b"%PDF-shut"
    layers |= {scan: ["", "RECEIVED OCT 5", ENOUGH, "", ""], typed: [ENOUGH], shut: None}
    ids = [seat.add_file(f"{n}.pdf", b) for n, b in (("Scan", scan), ("Typed", typed), ("Shut", shut))]
    fetch(seat, home, *ids, seat.add_file("Word.docx", word_file("Invented.")))
    (home / CASE_FILES / "opened up").mkdir()  # an agent may leave a folder there, and a page file of any bytes
    (home / PAGES / ids[0] / "3.txt").write_bytes(b"\xff\xfe")
    first = files.not_read(home)
    assert len(first) == 2 and any("could not be opened here" in x and ids[2] in x for x in first)
    assert any(x.startswith("NOT READ: pages 1-2, 4-5 of ") and ids[0] in x for x in first)
    seat.readings[sha(scan)] = {1: "Yes."}  # paid for, and short
    read(seat, home, ids[0], "1-3")
    store = PageStore(home.parent / files.STORE, work_kind="drafting", log=lambda _: None)
    store.put(sha(scan), 4, "0123456789ab", "a run read it", matter_id=MATTER, stop_reason="end_turn")
    assert [x.partition(" of ")[0] for x in files.not_read(home) if ids[0] in x] == ["NOT READ: pages 2, 5"]
    mine = tmp_path / "mine.txt"
    mine.write_text("Seen.")
    for fid, page in ((ids[0], "2"), (ids[0], "5"), (ids[2], "1")):
        assert files.save(home, row_of(seat), fid, page, mine, print)
    assert files.not_read(home) == []


def test_readings_out_of_reach_are_said_and_the_pages_own_text_still_given(
    seat: FakeSeat, home: Path, layers: dict[bytes, list[str] | None]
) -> None:
    fid = seat.add_file("One.pdf", b"pdf")
    layers[b"pdf"] = [ENOUGH]
    fetch(seat, home, fid)
    seat.fail(error="seat_unreachable", op="page_readings")
    ok, words = read(seat, home, fid, "1")
    assert ok and "could not be looked up (seat_unreachable)" in words


CELL = "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Zebra</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"


@pytest.mark.parametrize("name", ["Typed.docx", "Typed.doc", "Typed", "Typed.pdf"])
@pytest.mark.parametrize(
    "data",
    [word_file("Zebra"), word_file(CELL), word_file("Body", footnote="Zebra")],
    ids=["body", "table", "footnote"],
)
def test_a_word_file_is_read_for_the_agents_whatever_it_is_named(
    seat: FakeSeat, home: Path, name: str, data: bytes
) -> None:
    fid = seat.add_file(name, data)
    ok, words = fetch(seat, home, fid)
    laid = Path(words.partition("all its words: ")[2])
    assert ok and "Zebra" not in words and "Zebra" in laid.read_text() and laid.is_relative_to(home / "pages")
    ok, words = read(seat, home, fid, "1-3")
    assert ok and str(laid) in words and "yourself" not in words
    assert files.not_read(home) == []


OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600
OLD = OLE + "WordDocument".encode("utf-16-le")
LOCKED = OLE + "EncryptedPackage".encode("utf-16-le")


@pytest.mark.parametrize(
    ("name", "data", "why"),
    [
        ("Letter.doc", OLD, "old Word file"),
        ("Letter.docx", OLD, "old Word file"),
        ("Locked.docx", LOCKED, "password"),
        ("Cut short.docx", word_file("Zebra")[:90], "damaged"),
        ("Broken.docx", word_file("<w:p>"), "damaged"),
        ("Scan.docx", word_file("<w:p><w:r><w:drawing/></w:r></w:p>"), "no words in it"),
        ("Deep.docx", word_file("<w:sdt>" * 900 + "x" + "</w:sdt>" * 900), "far more"),
    ],
    ids=lambda v: v if isinstance(v, str) else "",  # a zip holds the time it was made: no name for a test
)
def test_a_word_file_nobody_can_read_is_said_and_listed_for_the_checker(
    seat: FakeSeat, home: Path, name: str, data: bytes, why: str
) -> None:
    fid = seat.add_file(name, data)
    assert "NOT READ: " in (fetched := fetch(seat, home, fid)[1]) and why in fetched
    ok, words = read(seat, home, fid, "1")
    assert not ok and words.startswith("NOT READ: ") and why in words and "yourself" not in words
    (listed,) = files.not_read(home)
    assert files.paper_of(listed) == fid and why in listed
    note = home / "mine.txt"
    note.write_text("What it shows.")
    assert said(lambda out: files.save(home, row_of(seat), fid, "1", note, out.append))[0]
    assert files.not_read(home) == []  # somebody looked at it, and kept what it says


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("Photo.jpg", b"\xff\xd8\xff\xe0 picture"),
        ("Bills.xlsx", b"PK\x03\x04 cut short"),
        ("Saved.msg", OLE + "__properties_version1.0 WordDocument".encode("utf-16-le")),
        ("Notes.rtf", b"{\\rtf1 Hi}"),
        ("Notes.txt", b"Hi"),
        ("Empty", b""),
    ],
    ids=lambda v: v if isinstance(v, str) else "",
)
def test_a_file_of_any_other_kind_is_handled_as_it_was(seat: FakeSeat, home: Path, name: str, data: bytes) -> None:
    fid = seat.add_file(name, data)
    ok, words = fetch(seat, home, fid)
    assert ok and words == str(next((home / CASE_FILES).glob(f"{fid} *")))  # the path and no more
    ok, words = read(seat, home, fid, "1")
    assert not ok and words.startswith(
        "UNREAD: pages 1: this could not be opened as a PDF. Take nothing from them yet."
    )
    assert files.not_read(home) == []


def test_a_locked_file_is_no_word_file_when_its_name_says_so(tmp_path: Path) -> None:
    for name, why in (("Bills.xls", ""), ("Bills.XLSX", ""), ("Letter.docx", "password"), ("Letter", "password")):
        (tmp_path / name).write_bytes(LOCKED)
        assert why in (said := files.laid(tmp_path / name, tmp_path / "out" / "text.txt"))[1] and bool(said[1]) == bool(
            why
        )


@pytest.mark.parametrize("breaks", [RuntimeError, MemoryError, RecursionError, UnicodeError, OSError])
def test_a_reader_that_breaks_in_any_way_costs_only_its_own_file(
    seat: FakeSeat, home: Path, monkeypatch: pytest.MonkeyPatch, breaks: type[Exception]
) -> None:
    def broken(_data: bytes) -> str:
        raise breaks("Zebra")

    monkeypatch.setattr(case_words, "text", broken)
    one, two = seat.add_file("One.docx", word_file("Zebra")), seat.add_file("Two.pdf", b"%PDF-two")
    ok, words = fetch(seat, home, one, two)
    assert ok and len(words.splitlines()) == 2 and f"NOT READ: it could not be read ({breaks.__name__})" in words
    assert "Zebra" not in words and not read(seat, home, one, "1")[0]
    assert [files.paper_of(x) for x in files.not_read(home)] == sorted([one, two])


def test_pages_are_named_as_a_person_would(home: Path) -> None:
    assert files.pages_named("3-5, 9") == [3, 4, 5, 9]
    for wrong in ("", "0", "5-3", "one", "1-9999999", "1-401", "1-300,500-700"):
        assert files.pages_named(wrong) == []


def test_a_real_pdfs_own_text_is_read_and_a_damaged_one_is_no_text(tmp_path: Path) -> None:
    pytest.importorskip("pypdf")
    drawn = b"BT /F1 12 Tf 72 700 Td (Invented words) Tj ET"
    parts = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R 6 0 R]/Count 2>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n%s\nendstream" % (len(drawn), drawn),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>",
    ]
    data, at = b"%PDF-1.4\n", []
    for n, part in enumerate(parts, 1):
        at.append(len(data))
        data += b"%d 0 obj%s endobj\n" % (n, part)
    table = b"".join(b"%010d 00000 n \n" % a for a in at)
    end = b"xref\n0 7\n0000000000 65535 f \n%strailer<</Size 7/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (
        table,
        len(data),
    )
    path = tmp_path / "named without its ending"
    path.write_bytes(data + end)
    assert files._layers(path) == ["Invented words", ""]
    path.write_bytes(b"%PDF-1.4\nnothing")
    assert not files._layers(path)
