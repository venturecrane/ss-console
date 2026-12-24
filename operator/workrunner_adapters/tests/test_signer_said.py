"""The signer's own words from the matter's saved emails, laid before the check (signer_said.py).

Every name, address, id, date and sentence here is invented. A saved email is built with the standard library as an
.eml; a .msg is the same text through a stubbed reader (doc_pages ``email_text`` is replaced where one is pulled).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.chosen import CHOICE
from workrunner_adapters import attorney_marks, handover_from_worker, lead_says, result_check, row_tools
from workrunner_adapters import signer_read, signer_said

ANN = {"name": "Ann Quill", "names": ["Ann Quill"], "marks": [["email address", "ann@quill-law.test"]],
       "letters": ["aq"], "firm": []}  # fmt: skip
BEN = {"name": "Ben Lark", "names": ["Ben Lark"], "marks": [["email address", "ben@quill-law.test"]],
       "letters": ["bl"], "firm": []}  # fmt: skip
OPPOSING = "Cal Other <cal@other-side.test>"
PARALEGAL = "Dee Para <dee@quill-law.test>"


@pytest.fixture(autouse=True)
def _no_wait_no_child(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """No check waits in a test, and a run the check begins is only recorded (its pid this test's own)."""
    begun: list[list[str]] = []

    class Child:
        pid = os.getpid()

    monkeypatch.setattr(signer_said, "WAIT_S", 0)
    monkeypatch.setattr(signer_said, "_spawn", lambda argv, **_k: begun.append(argv) or Child())
    return begun


def _home(tmp_path: Path, people: list[dict[str, Any]] | None = None, signer: str = "Ann Quill") -> Path:
    home = tmp_path / "owed-7"
    (home / "library" / "pleading" / "examples").mkdir(parents=True)
    (home / "library" / attorney_marks.PEOPLE).write_text(json.dumps(people or [ANN, BEN]))
    (home / "library" / "pleading" / "examples" / CHOICE).write_text(json.dumps({"attorney": {"name": signer}}))
    (home / signer_said.CASE / "files").mkdir(parents=True)
    return home


def _eml(sender: str, body: str, date: str = "Mon, 5 Jan 2026 10:00:00 -0700") -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Date"], m["Subject"] = sender, "Someone <someone@else.test>", date, "Invented"
    m.set_content(body)
    return bytes(m)


def _listing(home: Path, rows: list[dict[str, Any]]) -> None:
    (home / signer_said.CASE / "listing.json").write_text(json.dumps(rows))


def _on_disk(home: Path, fid: str, data: bytes) -> None:
    (home / signer_said.CASE / "files" / f"{fid} invented.eml").write_bytes(data)


def _row(fid: str, updated: str, ext: str = "eml", size: int = 100) -> dict[str, Any]:
    return {"id": fid, "name": f"mail {fid}", "ext": ext, "size": size, "updated": updated}


class Seat:
    """A seat that lays each asked file from ``held`` (id -> bytes), counting the pulls."""

    def __init__(self, held: dict[str, bytes]) -> None:
        self.held, self.pulls = held, 0

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        assert op == "pull_files" and len(args["files"]) == 1  # one at a time
        self.pulls += 1
        ((fid, name),) = args["files"].items()
        if fid not in self.held:
            return {"ok": True, "sha256": {}, "failed": {fid: "not_found"}}
        (Path(args["dest"]) / name).write_bytes(self.held[fid])
        return {"ok": True, "sha256": {fid: "0" * 64}, "failed": {}}


def _laid(home: Path) -> str:
    return (home / signer_said.CASE / signer_said.LAID).read_text(encoding="utf-8")


def _forget(home: Path) -> None:
    """What earlier runs read, the row's and the matter's, gone: the next scan reads afresh."""
    import shutil

    from workrunner_adapters import signer_share

    (home / signer_said.CASE / signer_read.READ).unlink()
    shutil.rmtree(signer_share.root(home), ignore_errors=True)


def _told(home: Path) -> str:
    return "\n".join(signer_said.told(home))


# -- whose a message is -----------------------------------------------------------------------------------------


def test_no_saved_email_holds_a_signer_message_fully_scanned_says_none(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml(OPPOSING, "We will not stipulate."))
    got = signer_said.scan(Seat({}), home, "m-1")
    assert got["messages"] == 0 and got["scanned"] == got["total"] == 1
    assert "none; scanned 1 of 1" in _told(home)
    assert signer_said.check(home, True, False) == ([], [])  # the check behaves as before


def test_the_signers_own_email_is_laid_as_own(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", "Put the short caption on every pleading."))
    signer_said.scan(Seat({}), home, "m-1")
    laid = _laid(home)
    assert "=== f1 | 2026-01-05 | own email ===" in laid and "short caption" in laid
    assert "1 messages; scanned 1 of 1" in _told(home)


def test_an_instruction_only_quoted_in_opposing_counsels_email_is_laid_as_quoted(tmp_path: Path) -> None:
    home = _home(tmp_path)
    body = ("Received.\n\nOn Sun, Jan 4, 2026 at 9:00 AM Ann Quill <ann@quill-law.test> wrote:\n"
            "> Our pleadings use numbered paragraphs only.\n")  # fmt: skip
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml(OPPOSING, body))
    signer_said.scan(Seat({}), home, "m-1")
    laid = _laid(home)
    assert "quoted in f1's email" in laid and "numbered paragraphs" in laid and "Received." not in laid


def test_a_paralegals_report_of_what_the_attorney_wants_is_not_laid(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml(PARALEGAL, "Ann Quill wants the long caption."))
    assert signer_said.scan(Seat({}), home, "m-1")["messages"] == 0


def test_one_instruction_quoted_down_a_long_chain_is_laid_once(tmp_path: Path) -> None:
    home = _home(tmp_path)
    quote = (
        "On Sun, Jan 4, 2026 at 9:00 AM Ann Quill <ann@quill-law.test> wrote:\n> Cite the record by page and line.\n"
    )
    rows = []
    for n in range(15):
        fid = f"f{n:02d}"
        rows.append(_row(fid, f"2026-01-{n + 5:02d}"))
        _on_disk(home, fid, _eml(OPPOSING, f"Reply number {n}.\n\n{quote}", f"Mon, {n + 5} Jan 2026 10:00:00 -0700"))
    _listing(home, rows)
    got = signer_said.scan(Seat({}), home, "m-1")
    assert got["messages"] == 1 and _laid(home).count("page and line") == 1


def test_same_day_messages_are_printed_as_a_tie(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05"), _row("f2", "2026-01-05")])
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", "Use form A.", "Mon, 5 Jan 2026 09:00:00 -0700"))
    _on_disk(home, "f2", _eml("Ann Quill <ann@quill-law.test>", "Use form B.", "Mon, 5 Jan 2026 15:00:00 -0700"))
    signer_said.scan(Seat({}), home, "m-1")
    assert "--- 2 messages dated 2026-01-05: which came first is not known ---" in _laid(home)


def test_two_attorneys_sharing_a_name_with_no_address_bind_neither(tmp_path: Path) -> None:
    twin = {**BEN, "name": "Ann Quill", "names": ["Ann Quill"], "marks": [["email address", "aq2@quill-law.test"]]}
    mine, others = ANN, [twin]
    assert not signer_said.theirs("Ann Quill", mine, others)
    assert signer_said.theirs("Ann Quill", mine, [BEN])  # alone, the name binds
    assert signer_said.theirs("Ann Quill <aq@second-domain.test>", mine, [BEN])  # an address the roster gives nobody
    assert not signer_said.theirs("Ann Quill <ben@quill-law.test>", mine, [BEN])  # another attorney's never binds
    assert not signer_said.theirs("Cal Other <aq@second-domain.test>", mine, [BEN])  # nor an unlisted one, unnamed


def test_an_unaddressed_on_wrote_head_binds_by_name(tmp_path: Path) -> None:
    home = _home(tmp_path)
    body = "Noted.\n\nOn Jan 3, 2026, Ann Quill wrote:\n> Number every exhibit.\n"
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml(OPPOSING, body))
    signer_said.scan(Seat({}), home, "m-1")
    assert "Number every exhibit." in _laid(home) and "2026-01-03" in _laid(home)


def test_no_listing_does_nothing_and_says_so(tmp_path: Path) -> None:
    home = _home(tmp_path)
    assert signer_said.wanted(home) == "no_listing"
    assert signer_said.scan(Seat({}), home, "m-1")["ended"] == "no_listing"
    assert not (home / signer_said.CASE / signer_said.LAID).exists()
    assert "no listing" in _told(home)


# -- caps, pulls and what is not read ---------------------------------------------------------------------------


def test_a_thousand_email_listing_is_capped_named_and_never_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _home(tmp_path)
    rows = [_row(f"g{n:04d}", f"2025-{1 + n % 12:02d}-{1 + n % 28:02d}T{n % 24:02d}", ext="msg") for n in range(1000)]
    _listing(home, rows)
    monkeypatch.setattr(signer_said, "_text", lambda _p: f"From: {OPPOSING}\nDate: Mon, 5 Jan 2026\n\nNothing here.")
    seat = Seat({r["id"]: b"invented" for r in rows})
    got = signer_said.scan(seat, home, "m-1")
    assert got["scanned"] == signer_said.MAX_EMAILS and seat.pulls == signer_said.MAX_EMAILS
    assert len([n for n in got["not_read"] if n.endswith("over_cap")]) == 1000 - signer_said.MAX_EMAILS
    told = _told(home)
    assert "none" not in told.split("\n")[0] and f"scanned {signer_said.MAX_EMAILS} of 1000" in told
    assert "NOT READ and" in told and "NOT READ" in _laid(home)
    assert not list((home / signer_said.CASE).glob(f"{signer_said.PULLS}-*"))  # pulled bytes deleted
    assert signer_said.check(home, True, False)[1][0]["code"] == signer_said.PARTIAL


def test_bytes_cap_and_oversize_and_refused_files_are_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    big = signer_said.MAX_ONE + 1
    _listing(home, [_row("h1", "2026-03-01", size=big), _row("h2", "2026-02-01"), _row("h3", "2026-01-01")])
    monkeypatch.setattr(signer_said, "MAX_BYTES", 150)
    got = signer_said.scan(Seat({"h2": _eml(OPPOSING, "x")}), home, "m-1")
    assert got["not_read"][0] == "h1 oversize" and "h3 over_cap" in got["not_read"]
    _forget(home)  # what the first run read is not carried
    got = signer_said.scan(Seat({}), home, "m-1")
    assert "h2 not_found" in got["not_read"]


def test_a_file_the_lead_fetched_is_read_from_disk_not_pulled(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", "Keep it to ten pages."))
    seat = Seat({})
    signer_said.scan(seat, home, "m-1")
    assert seat.pulls == 0 and (home / signer_said.CASE / "files" / "f1 invented.eml").exists()


def test_an_unreadable_email_is_named_never_the_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05", ext="msg"), _row("f2", "2026-01-04")])
    _on_disk(home, "f2", _eml("Ann Quill <ann@quill-law.test>", "Sign it in blue."))

    def reader(path: Path) -> str:
        if path.suffix == ".msg":
            raise KeyError("no email reader here")
        return signer_said.__dict__["_real_text"](path)

    monkeypatch.setitem(signer_said.__dict__, "_real_text", signer_said._text)  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(signer_said, "_text", reader)
    got = signer_said.scan(Seat({"f1": b"x"}), home, "m-1")
    assert got["not_read"] == ["f1 unreadable:KeyError"] and got["messages"] == 1


def test_messages_past_the_character_bound_are_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    monkeypatch.setattr(signer_said, "MAX_CHARS", 120)
    rows = [_row(f"f{n}", f"2026-01-0{n + 1}") for n in range(3)]
    for n in range(3):
        _on_disk(home, f"f{n}", _eml("Ann Quill <ann@quill-law.test>", f"Instruction {n} " + "x" * 40,
                                     f"Mon, {n + 1} Jan 2026 10:00:00 -0700"))  # fmt: skip
    _listing(home, rows)
    signer_said.scan(Seat({}), home, "m-1")
    assert "(more: " in _laid(home)


def test_a_stop_ends_the_run_and_the_rest_is_named(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05"), _row("f2", "2026-01-04")])
    got = signer_said.scan(Seat({}), home, "m-1", lambda: True)
    assert got["scanned"] == 0 and got["not_read"] == ["f1 over_cap", "f2 over_cap"]
    assert "none" not in _told(home).split("\n")[0]


# -- alive, the check, repeats ----------------------------------------------------------------------------------


def _alive_mark(home: Path, pid: int) -> None:
    from workrunner_adapters.side_run import started_at

    (home / signer_said.CASE / signer_said.MARK).write_text(f"{pid}|{started_at(pid)}|{time.time()}\n")


def test_the_check_refuses_while_the_scan_lives_and_proceeds_after(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    _alive_mark(home, os.getpid())
    found, notes = signer_said.check(home, True, False)
    assert [f["code"] for f in found] == [signer_said.READING] and notes == []
    assert signer_said.check(home, False, False) == ([], [])  # no Word document, no wait
    assert signer_said.check(home, True, True) == ([], [])  # skipped under replay
    (home / signer_said.CASE / signer_said.MARK).unlink()
    signer_said.scan(Seat({"f1": _eml("Ann Quill <ann@quill-law.test>", "Use the short caption.")}), home, "m-1")
    assert [f["code"] for f in signer_said.check(home, True, False)[0]] == [signer_said.UNSEEN]  # not yet shown
    assert signer_said.check(home, True, False) == ([], [])  # the refusal itself showed it


def test_a_stale_mark_of_a_dead_pid_never_refuses(tmp_path: Path) -> None:
    home = _home(tmp_path)
    dead = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
    (home / signer_said.CASE / signer_said.MARK).write_text(
        f"{dead.stdout.strip()}|Mon Jan  5 10:00:00 2026|{time.time()}\n"
    )
    assert not signer_said.alive(home) and signer_said.check(home, True, False) == ([], [])
    _alive_mark(home, os.getpid())
    old = (home / signer_said.CASE / signer_said.MARK).read_text().rsplit("|", 1)[0]
    (home / signer_said.CASE / signer_said.MARK).write_text(f"{old}|{time.time() - signer_said.WALL_S - 600}\n")
    assert not signer_said.alive(home)  # past the wall, a live pid is not waited on either


def test_a_broken_record_is_a_note_never_a_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    monkeypatch.setattr(signer_said, "alive", lambda _h: (_ for _ in ()).throw(OSError("invented")))
    found, notes = signer_said.check(home, True, False)
    assert found == [] and notes[0]["code"] == signer_said.PARTIAL


def test_the_check_codes_have_words_and_the_full_check_refuses_during_a_scan(tmp_path: Path) -> None:
    for code in (signer_said.READING, signer_said.UNSEEN, signer_said.PARTIAL):
        assert lead_says.said({"code": code, "what": "1 of 2"})["say"]
    assert set(signer_said.SAYS) == {signer_said.READING, signer_said.UNSEEN, signer_said.PARTIAL}
    assert signer_said.CASE == row_tools.CASE_FILES and "signer_said" in result_check.__dict__


def test_start_is_refused_without_a_listing_or_signer_and_once_done(tmp_path: Path) -> None:
    home = _home(tmp_path)
    assert signer_said.start(home, "owed-7", []) == "no_listing"
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml(OPPOSING, "x"))
    signer_said.scan(Seat({}), home, "m-1")
    assert signer_said.start(home, "owed-7", []) == "done"  # this listing read for this signer already
    _listing(home, [_row("f1", "2026-01-05"), _row("f2", "2026-01-06")])
    assert signer_said.wanted(home) == ""  # a changed listing is read again
    nobody = _home(tmp_path / "b", signer="")
    _listing(nobody, [])
    assert signer_said.wanted(nobody) == "no_signer"


def test_start_begins_one_detached_run(tmp_path: Path, _no_wait_no_child: list[list[str]]) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    begun = _no_wait_no_child
    assert signer_said.start(home, "owed-7", ["--home=/x"]) == "started"
    assert begun[0][-3:] == ["signer-scan-run", "owed-7", "--home=/x"]
    assert signer_said.start(home, "owed-7", []) == "running" and len(begun) == 1


def test_dry_counts_only_from_disk(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05"), _row("f2", "2026-01-04")])
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", "Secret invented instruction."))
    assert signer_said.main(["dry", str(home)]) == 0
    out = capsys.readouterr().out
    assert "emails 2" in out and "scanned 1" in out and "messages 1" in out and "Secret" not in out
    assert not (home / signer_said.CASE / signer_said.LAID).exists()  # nothing written


def test_the_real_check_refuses_a_word_document_while_the_scan_reads_and_stages_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real path, no model: a new brief staged through handover_from_worker and result_check. FALSIFIER: with the
    scan alive it waits (the monitor's next tick, no lead resumed); once the scan has ended, the same result stages."""
    from workrunner_adapters import handover_staged
    from workrunner_adapters.tests import test_result_check as rc

    home = rc._home(tmp_path)
    (home / signer_said.CASE).mkdir(parents=True, exist_ok=True)
    _alive_mark(home, os.getpid())
    result = rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS)
    for _again in range(2):  # the monitor's wait: nothing held, the lead not sent back
        end, seat = rc._stage(tmp_path, home, rc._row(), result, monkeypatch)
        assert end == handover_from_worker.VERIFY_UNAVAILABLE and "handover_stage" not in seat.ops
        assert rc._codes(home) == {signer_said.READING}
        assert rc._check(home)["findings"][0]["say"] == signer_said.READING_SAY
    (home / signer_said.CASE / signer_said.MARK).unlink()
    end, _ = rc._stage(tmp_path, home, rc._row(), result, monkeypatch)
    assert end == handover_staged.ENDING, rc._check(home)


def test_a_second_run_while_one_holds_the_row_does_nothing_and_progress_moves(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml(OPPOSING, "x"))
    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        _alive_mark(home, holder.pid)
        assert signer_said.run(Seat({}), home, {"matter_id": "m-1"}) == "running"
        assert not (home / signer_said.CASE / signer_said.SUMMARY).exists()
        first = signer_said.check(home, True, False)[0][0]["what"]
        (home / signer_said.CASE / signer_said.PROGRESS).write_text("3 of 9")
        assert signer_said.check(home, True, False)[0][0]["what"] != first  # a later refusal is not the same
    finally:
        holder.kill()
        holder.wait()
    assert signer_said.run(Seat({}), home, {"matter_id": "m-1"}) == "done"
    assert not (home / signer_said.CASE / signer_said.MARK).exists()


# -- the review of 2026-12-23: signer changed, unlisted address, rehearsal, bounds, carry, order ------------------


def _choose(home: Path, name: str) -> None:
    (home / "library" / "pleading" / "examples" / CHOICE).write_text(json.dumps({"attorney": {"name": name}}))


def test_a_signer_settled_anew_is_never_told_the_last_signers_words(
    tmp_path: Path, _no_wait_no_child: list[list[str]]
) -> None:
    """FALSIFIER: Ann's finished scan, then Ben settled: Ann's words are not told as binding, the check begins a run
    for Ben and refuses while it reads; once Ben's is done, Ben's words are what is told."""
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05"), _row("f2", "2026-01-04")])
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", "Ann's invented rule."))
    _on_disk(home, "f2", _eml("Ben Lark <ben@quill-law.test>", "Ben's invented rule."))
    signer_said.scan(Seat({}), home, "m-1")
    assert "1 messages" in _told(home)
    _choose(home, "Ben Lark")
    assert signer_said.wanted(home) == "" and "BINDS" not in _told(home) and "1 messages" not in _told(home)
    found, _notes = signer_said.check(home, True, False)
    assert [f["code"] for f in found] == [signer_said.READING] and _no_wait_no_child[-1][-2:] == [
        "signer-scan-run",
        home.name,
    ]
    (home / signer_said.CASE / signer_said.MARK).unlink()
    signer_said.scan(Seat({}), home, "m-1")
    assert "Ben's invented rule." in _laid(home) and "Ann's" not in _laid(home)


def test_a_signer_writing_from_an_address_the_roster_lacks_is_read_by_name(tmp_path: Path) -> None:
    home = _home(tmp_path, people=[{**ANN, "marks": []}, BEN])  # a roster entry with no address at all
    _listing(home, [_row("f1", "2026-01-05"), _row("f2", "2026-01-04")])
    _on_disk(home, "f1", _eml("Ann Quill <ann.q@second-domain.test>", "Keep footnotes out of the brief."))
    _on_disk(home, "f2", _eml("Ann Quill <ben@quill-law.test>", "A spoofed name on Ben's address."))
    got = signer_said.scan(Seat({}), home, "m-1")
    assert got["messages"] == 1 and "footnotes" in _laid(home) and "spoofed" not in _laid(home)


def test_a_rehearsed_scan_never_pulls_and_names_what_it_left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05"), _row("f2", "2026-01-04")])
    _on_disk(home, "f2", _eml("Ann Quill <ann@quill-law.test>", "On disk already."))
    monkeypatch.setenv("OPS_REHEARSAL_CASE", str(tmp_path / "case"))
    seat = Seat({"f1": _eml("Ann Quill <ann@quill-law.test>", "Only on the live seat.")})
    got = signer_said.scan(seat, home, "m-1")
    assert seat.pulls == 0 and got["not_read"] == ["f1 not_pulled_in_rehearsal"] and "On disk already." in _laid(home)


def test_a_pull_past_its_bound_is_named_and_the_run_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05"), _row("f2", "2026-01-04")])
    monkeypatch.setattr(signer_read, "PULL_TIMEOUT_S", 0.2)

    class Slow(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if "f1" in args["files"]:
                time.sleep(5)
            return super().__call__(op, args)

    began = time.monotonic()
    got = signer_said.scan(Slow({"f2": _eml("Ann Quill <ann@quill-law.test>", "Second one.")}), home, "m-1")
    assert time.monotonic() - began < 3 and got["not_read"] == ["f1 pull_timed_out"] and got["messages"] == 1


def test_a_run_that_no_longer_holds_the_row_writes_nothing(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", "x"))
    assert signer_said.scan(Seat({}), home, "m-1", ours=lambda: False) == {"ended": "abandoned"}
    case = home / signer_said.CASE
    assert not (case / signer_said.LAID).exists() and not (case / signer_said.SUMMARY).exists()
    assert not (case / signer_read.READ).exists()


def test_what_was_read_is_carried_and_only_new_emails_restart_the_scan(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", "Carried instruction."))
    signer_said.scan(Seat({}), home, "m-1")
    _listing(home, [_row("f1", "2026-01-05"), {"id": "p9", "name": "scan.pdf", "ext": "pdf", "updated": "2026-02-01"}])
    assert signer_said.wanted(home) == "done"  # a new file of another kind changes nothing
    _listing(home, [_row("f1", "2026-01-05"), _row("f2", "2026-02-01")])
    assert signer_said.wanted(home) == ""
    for f in (home / signer_said.CASE / "files").glob("f1 *"):
        f.unlink()  # gone from disk: carried, never pulled again
    seat = Seat({"f2": _eml(OPPOSING, "New.")})
    got = signer_said.scan(seat, home, "m-1")
    assert seat.pulls == 1 and got["scanned"] == 2 and "Carried instruction." in _laid(home)
    _listing(home, [_row("f1", "2026-03-01"), _row("f2", "2026-02-01")])  # f1 saved again: read again
    assert "f1 not_found" in signer_said.scan(Seat({}), home, "m-1")["not_read"]


def test_only_the_leads_own_check_waits_for_a_run_the_finish_refuses_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _home(tmp_path)
    monkeypatch.setattr(signer_said, "WAIT_S", 20)
    monkeypatch.setattr(signer_said, "WAIT_EVERY_S", 0.1)
    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])
    threading.Thread(target=holder.wait, daemon=True).start()  # reaped as it ends, as a detached run is
    try:
        _alive_mark(home, holder.pid)
        began = time.monotonic()
        found, _notes = signer_said.check(home, True, False)  # the finish's (monitor tick): no wait
        assert [f["code"] for f in found] == [signer_said.READING] and time.monotonic() - began < 0.5
        signer_said.settle(home, home.name, [])  # the lead's row_tools check: waits for it
        found, _notes = signer_said.check(home, True, False)
        assert found == [] and time.monotonic() - began < 15
    finally:
        holder.kill()
        holder.wait()


def test_attachment_text_is_not_the_signers_words_and_laid_order_is_by_sent_date(tmp_path: Path) -> None:
    home = _home(tmp_path)
    att = "Use the long form.\n\n[Attachment 1 of 1: invented.pdf]\nA filed paper's invented text."
    _listing(home, [_row("f1", "2026-03-01"), _row("f2", "2026-01-01")])  # saved order is not sent order
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", att, "Mon, 5 Jan 2026 10:00:00 -0700"))
    _on_disk(home, "f2", _eml("Ann Quill <ann@quill-law.test>", "Later rule.", "Fri, 9 Jan 2026 10:00:00 -0700"))
    signer_said.scan(Seat({}), home, "m-1")
    laid = _laid(home)
    assert "filed paper" not in laid and laid.index("Later rule.") < laid.index("Use the long form.")
    assert "newest saved first, back to one saved 2026-01-01" in _told(home)


def test_a_short_assent_carries_the_message_it_answers_labelled_as_anothers(tmp_path: Path) -> None:
    home = _home(tmp_path)
    body = ("Agreed.\n\nOn Sun, Jan 4, 2026 at 9:00 AM Dee Para <dee@quill-law.test> wrote:\n"
            "> Shall we drop the second cause of action from the amended complaint?\n")  # fmt: skip
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", body))
    signer_said.scan(Seat({}), home, "m-1")
    laid = _laid(home)
    assert "Agreed." in laid and "the message it answers, not the signer's words" in laid
    assert laid.index("Agreed.") < laid.index("second cause of action")
    long_one = "Agreed, and " + "number every paragraph " * 30
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", body.replace("Agreed.", long_one)))
    _forget(home)
    signer_said.scan(Seat({}), home, "m-1")
    assert "the message it answers" not in _laid(home)  # FALSIFIER: a message of its own length stands alone


# -- the second review of 2026-12-23: a killed run, shown once, the seat's load, the roster --------------------


class Died(BaseException):
    """What a run killed mid-email leaves on disk: the email begun, never finished, no summary."""


def test_a_run_killed_mid_email_leaves_it_named_and_the_next_run_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05"), _row("f2", "2026-01-04")])
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", "The one that kills."))
    _on_disk(home, "f2", _eml("Ann Quill <ann@quill-law.test>", "Use the long caption."))
    real = signer_said.said
    monkeypatch.setattr(signer_said, "said", lambda text, *a: (_ for _ in ()).throw(Died()) if "kills" in text else
                        real(text, *a))  # fmt: skip
    with pytest.raises(Died):
        signer_said.scan(Seat({}), home, "m-1")
    assert not (home / signer_said.CASE / signer_said.SUMMARY).exists()
    got = signer_said.scan(Seat({}), home, "m-1")  # the next run: never reads it again
    assert got["ended"] == "done" and got["not_read"] == ["f1 read_died"] and "long caption" in _laid(home)
    assert signer_said.wanted(home) == "done"  # and no run after that is wanted for it


def test_a_file_already_on_disk_over_the_one_email_cap_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _home(tmp_path)
    monkeypatch.setattr(signer_said, "MAX_ONE", 200)
    _listing(home, [_row("f1", "2026-01-05", size=10)])  # its listed size says small; the file is not
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", "Long. " * 200))
    assert signer_said.scan(Seat({}), home, "m-1")["not_read"] == ["f1 too_large"]


def test_two_finishes_in_a_row_cannot_both_be_sent_back_for_unseen_words(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml("Ann Quill <ann@quill-law.test>", "Number every paragraph."))
    signer_said.scan(Seat({}), home, "m-1")
    first, _ = signer_said.check(home, True, False)
    assert [f["code"] for f in first] == [signer_said.UNSEEN] and signer_said.LAID in first[0]["what"]
    assert signer_said.check(home, True, False) == ([], [])
    other = _home(tmp_path / "b")
    _listing(other, [_row("f9", "2026-01-05")])
    _on_disk(other, "f9", _eml(OPPOSING, "Nothing of hers."))
    signer_said.scan(Seat({}), other, "m-2")
    assert signer_said.check(other, True, False) == ([], [])  # no messages: nothing to show


def test_a_second_row_of_the_matter_takes_the_first_rows_reads_and_pulls_nothing(tmp_path: Path) -> None:
    first, second = _home(tmp_path / "w"), _home(tmp_path / "x")
    second = second.rename(first.parent / "owed-8")  # both row homes of one workspace
    rows = [_row("f1", "2026-01-05"), _row("f2", "2026-01-04")]
    for home in (first, second):
        _listing(home, rows)
    seat = Seat({"f1": _eml("Ann Quill <ann@quill-law.test>", "Shared rule."), "f2": _eml(OPPOSING, "x")})
    signer_said.scan(seat, first, "m-1")
    assert seat.pulls == 2
    got = signer_said.scan(seat, second, "m-1")
    assert seat.pulls == 2 and got["scanned"] == 2 and "Shared rule." in _laid(second)
    elsewhere = _home(tmp_path / "y")
    _listing(elsewhere, rows)
    assert signer_said.scan(Seat({}), elsewhere, "m-1")["messages"] == 0  # another workspace: nothing shared


def test_a_matter_already_pulling_and_a_full_workspace_hold_a_scan_inside_its_wall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import signer_share

    monkeypatch.setattr(signer_said, "WALL_S", 0.3)
    monkeypatch.setattr(signer_share, "GATE_EVERY_S", 0.05)
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    other = signer_share.Gate(home, "m-1")
    assert other.enter(time.monotonic() + 1, lambda: False)  # another row of the matter is pulling
    seat = Seat({"f1": _eml(OPPOSING, "x")})
    assert signer_said.scan(seat, home, "m-1")["not_read"] == ["f1 seat_busy"] and seat.pulls == 0
    busy = [signer_share.Gate(home, f"m-{n}") for n in (2, 3)]
    other.leave()
    assert all(g.enter(time.monotonic() + 1, lambda: False) for g in busy)  # the workspace's slots taken
    assert signer_said.scan(seat, home, "m-1")["not_read"] == ["f1 seat_busy"] and seat.pulls == 0
    busy[0].leave()
    assert signer_said.scan(seat, home, "m-1")["not_read"] == [] and seat.pulls == 1
    busy[1].leave()


def test_reads_against_an_old_roster_are_read_again(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    _on_disk(home, "f1", _eml("Ann Quill <front-desk@quill-law.test>", "Ann's rule, by name."))
    signer_said.scan(Seat({}), home, "m-1")
    assert "by name" in _laid(home)  # an address nobody on the roster has: hers by her name
    ben = {**BEN, "marks": [*BEN["marks"], ["email address", "front-desk@quill-law.test"]]}
    (home / "library" / attorney_marks.PEOPLE).write_text(json.dumps([ANN, ben]))
    assert signer_said.wanted(home) == ""  # the roster changed: the scan is wanted again
    signer_said.scan(Seat({}), home, "m-1")
    assert "by name" not in _laid(home)  # read again, against the new roster: Ben's address now
