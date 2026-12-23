"""``row_tools thread`` lays out the Operator's own note on a whole-email hand-over (``seat_notes``). Invented values.

The seat's turn on an email the workspace has sends nothing and leaves its closing text on the row
(``workspace_broker/seat_note.py``); the lead reads it beside the request before writing the one reply. A row
with no note lays out and prints exactly what it did before.
"""

from __future__ import annotations

from pathlib import Path

from workrunner_adapters import handover_job, row_tools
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
    assert path.read_text() == f"Email: <CAnote-1@mail.firm-invented.law>\n\n{NOTE}\n"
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
