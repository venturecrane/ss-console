"""``row_tools thread`` lays out the Operator's own note on a whole-email hand-over (``seat_notes``). Invented values.

The seat's turn on an email the workspace has sends nothing and leaves its closing text on the row
(``workspace_broker/seat_note.py``); the lead reads it beside the request before writing the one reply. A row
with no note lays out and prints exactly what it did before.
"""

from __future__ import annotations

from pathlib import Path

from workrunner_adapters import handover_job, row_tools, tool_says
from workrunner_adapters.tests.test_row_tools import ROW, ROW_DATA, Seat, _home

NOTE = "Moved the two invented letters into Correspondence."


def _thread(tmp_path: Path, capsys, row: dict) -> tuple[Path, list[str]]:
    home = _home(tmp_path)
    assert row_tools.run("thread", Seat(row=row), home, ROW, []) == "0"
    return home, capsys.readouterr().out.splitlines()


def test_a_row_with_a_seat_note_lays_it_out_and_names_it(tmp_path: Path, capsys) -> None:
    notes = [{"request_ref": "<CAnote-1@mail.firm-invented.law>", "text": NOTE}]
    home, out = _thread(tmp_path, capsys, {**ROW_DATA, "envelope": {"seat_notes": notes}})
    path = home / "inputs" / "request" / handover_job.SEAT_NOTE_FILE
    assert f"SEAT NOTE {path}" in out
    assert path.read_text() == tool_says.seat_note(f"Email: <CAnote-1@mail.firm-invented.law>\n\n{NOTE}")
    assert NOTE not in "\n".join(out)  # paths only on the lead's screen, never the note's words


def test_a_row_without_one_prints_and_writes_what_it_did_before(tmp_path: Path, capsys) -> None:
    home, out = _thread(tmp_path, capsys, {**ROW_DATA, "envelope": {"lane": "drafting"}})
    (tmp_path / "again").mkdir()
    _home_again, before = _thread(tmp_path / "again", capsys, ROW_DATA)
    assert not any(line.startswith("SEAT NOTE") for line in out)
    assert not (home / "inputs" / "request" / handover_job.SEAT_NOTE_FILE).exists()
    assert [line.replace(str(tmp_path / "again"), str(tmp_path)) for line in before] == out


def test_while_the_seats_turn_runs_thread_says_so_once(tmp_path: Path, capsys) -> None:
    _home_open, out = _thread(tmp_path, capsys, {**ROW_DATA, "seat_turn_open": True})
    assert out.count(handover_job.SEAT_TURN_OPEN) == 1
    (tmp_path / "ended").mkdir()
    _home_ended, ended = _thread(tmp_path / "ended", capsys, {**ROW_DATA, "seat_turn_open": False})
    assert handover_job.SEAT_TURN_OPEN not in ended


def test_seat_waits_while_the_turn_runs_resumes_once_for_a_late_note_then_files(tmp_path: Path, capsys) -> None:
    """``row_tools seat``, code's read before it files: open, then new until the lead's own thread lays the notes out."""
    home = _home(tmp_path)
    notes = [{"request_ref": "<CAnote-2@mail.firm-invented.law>", "text": NOTE}]
    assert row_tools.run("seat", Seat(row={**ROW_DATA, "seat_turn_open": True}), home, ROW, []) == "open"
    late = {**ROW_DATA, "seat_turn_open": False, "envelope": {"seat_notes": notes}}
    unread = row_tools.run("seat", Seat(row=late), home, ROW, [])
    assert unread.startswith("new ")
    # Not read yet: the same set of notes names the same digest (the monitor resumes once for it).
    assert row_tools.run("seat", Seat(row=late), home, ROW, []) == unread
    assert row_tools.run("thread", Seat(row=late), home, ROW, []) == "0"  # the lead read them
    assert row_tools.run("seat", Seat(row=late), home, ROW, []) == "ok"
    more = {**late, "envelope": {"seat_notes": [*notes, {"request_ref": "<CAnote-3@x.law>", "text": "Another."}]}}
    again = row_tools.run("seat", Seat(row=more), home, ROW, [])
    assert again.startswith("new ") and again != unread  # a note it has not read: a new digest


class _MailUnread(Seat):
    def __call__(self, op, args):
        return {"ok": False, "error": "seat_unreachable"} if op == "handover_mail" else super().__call__(op, args)


def test_a_thread_whose_mail_cannot_be_read_still_lays_the_notes_out(tmp_path: Path, capsys) -> None:
    """The lead ran its thread and was given the notes: a mail the seat cannot give now does not leave them unread,
    so code is not resumed for them tick after tick."""
    home = _home(tmp_path)
    row = {**ROW_DATA, "envelope": {"seat_notes": [{"request_ref": "<CAnote-5@mail.firm-invented.law>", "text": NOTE}]}}
    assert row_tools.run("thread", _MailUnread(row=row), home, ROW, []) == "mail_unread"
    path = home / "inputs" / "request" / handover_job.SEAT_NOTE_FILE
    assert f"SEAT NOTE {path}" in capsys.readouterr().out.splitlines()
    assert row_tools.run("seat", Seat(row=row), home, ROW, []) == "ok"


def test_seat_files_at_once_when_the_lead_read_the_note_or_there_is_none(tmp_path: Path, capsys) -> None:
    home = _home(tmp_path)
    assert row_tools.run("seat", Seat(row=ROW_DATA), home, ROW, []) == "ok"
    notes = [{"request_ref": "<CAnote-4@mail.firm-invented.law>", "text": NOTE}]
    row = {**ROW_DATA, "envelope": {"seat_notes": notes}}
    assert row_tools.run("thread", Seat(row=row), home, ROW, []) == "0"  # the lead read it
    assert row_tools.run("seat", Seat(row=row), home, ROW, []) == "ok"
