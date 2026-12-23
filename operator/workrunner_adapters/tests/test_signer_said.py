"""The signer's own words from the matter's saved emails, laid before the check (signer_said.py).

Every name, address, id, date and sentence here is invented. A saved email is built with the standard library as an
.eml; a .msg is the same text through a stubbed reader (doc_pages ``email_text`` is replaced where one is pulled).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.chosen import CHOICE
from workrunner_adapters import attorney_marks, check_refuse, lead_says, result_check, row_tools, signer_said

ANN = {"name": "Ann Quill", "names": ["Ann Quill"], "marks": [["email address", "ann@quill-law.test"]],
       "letters": ["aq"], "firm": []}  # fmt: skip
BEN = {"name": "Ben Lark", "names": ["Ben Lark"], "marks": [["email address", "ben@quill-law.test"]],
       "letters": ["bl"], "firm": []}  # fmt: skip
OPPOSING = "Cal Other <cal@other-side.test>"
PARALEGAL = "Dee Para <dee@quill-law.test>"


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
    assert not signer_said.theirs("Ann Quill <other@else.test>", mine, [BEN])  # an address that is not hers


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
    assert not any((home / signer_said.CASE / signer_said.PULLS).glob("*"))  # pulled bytes deleted
    assert signer_said.check(home, True, False)[1][0]["code"] == signer_said.PARTIAL


def test_bytes_cap_and_oversize_and_refused_files_are_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    big = signer_said.MAX_ONE + 1
    _listing(home, [_row("h1", "2026-03-01", size=big), _row("h2", "2026-02-01"), _row("h3", "2026-01-01")])
    monkeypatch.setattr(signer_said, "MAX_BYTES", 150)
    got = signer_said.scan(Seat({"h2": _eml(OPPOSING, "x")}), home, "m-1")
    assert got["not_read"][0] == "h1 oversize" and "h3 over_cap" in got["not_read"]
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
    signer_said.scan(Seat({"f1": _eml(OPPOSING, "x")}), home, "m-1")
    assert signer_said.check(home, True, False) == ([], [])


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


def test_the_wait_is_never_an_unfixable_repeat(tmp_path: Path) -> None:
    check_json = tmp_path / "check.json"
    wait = {"code": signer_said.READING, "what": "0 in hand"}
    check_json.write_text(json.dumps({"ok": False, "findings": [wait], "notes": []}))
    assert not check_refuse.repeat(check_json, [wait])
    other = {"code": "form_unknown"}
    check_json.write_text(json.dumps({"ok": False, "findings": [other], "notes": []}))
    assert check_refuse.repeat(check_json, [other])  # FALSIFIER: an ordinary repeat still is one


def test_a_broken_record_is_a_note_never_a_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    monkeypatch.setattr(signer_said, "alive", lambda _h: (_ for _ in ()).throw(OSError("invented")))
    found, notes = signer_said.check(home, True, False)
    assert found == [] and notes[0]["code"] == signer_said.PARTIAL


def test_the_check_codes_have_words_and_the_full_check_refuses_during_a_scan(tmp_path: Path) -> None:
    for code in (signer_said.READING, signer_said.PARTIAL):
        assert lead_says.said({"code": code, "what": "1 of 2"})["say"]
    assert set(signer_said.SAYS) == {signer_said.READING, signer_said.PARTIAL}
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


def test_start_begins_one_detached_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = _home(tmp_path)
    _listing(home, [_row("f1", "2026-01-05")])
    begun: list[list[str]] = []

    class Child:
        pid = os.getpid()

    monkeypatch.setattr(signer_said, "_spawn", lambda argv, **_k: begun.append(argv) or Child())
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
    scan alive it is refused by the wait alone, never as a repeat; once the scan has ended, the same result stages."""
    from workrunner_adapters import handover_staged
    from workrunner_adapters.tests import test_result_check as rc

    home = rc._home(tmp_path)
    (home / signer_said.CASE).mkdir(parents=True, exist_ok=True)
    _alive_mark(home, os.getpid())
    result = rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS)
    for _again in range(2):
        end, seat = rc._stage(tmp_path, home, rc._row(), result, monkeypatch)
        rc._refused(end, seat, home)
        assert rc._codes(home) == {signer_said.READING} and rc._check(home)["repeat"] is False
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
