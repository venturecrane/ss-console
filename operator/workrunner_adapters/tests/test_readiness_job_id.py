"""A workspace home's seat job id is read from its own saved records, never from its folder's name.

The broker writes a drafting job's id as a ULID (drafting_ledger ``_ulid``: the ledger's ``drafting_tasks.id``,
the queue file's ``job_id``, the claim's argument to ops-workrunner-run), and seat_job ``run_runner`` submits
the runner job with that id as its submit key. A home kept under another folder name (a hand-driven run, a
redo) was looked up on the seat by the folder's name, so the rebuild's ledger read found no row
(``envelope_no_record``). Invented ids of the real shapes.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from workrunner_adapters import readiness_finder, readiness_pick, seat_job

SEAT_ID = "01JQ7Z8K3M4N5P6R7S8T9V0W1X"  # a broker ULID: 26 of Crockford's letters and digits
KIND = next(k for c, k in seat_job.KIND_OF.items() if c == "discovery_response")


def _home(root: Path, folder: str, submit_key: str) -> Path:
    """A seat job's home as the driver leaves it: its runner state, one seat-submitted runner job."""
    home = root / folder
    (home / "state").mkdir(parents=True)
    conn = sqlite3.connect(home / "state" / "state.db")
    conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, kind TEXT, inputs_json TEXT, routine_id TEXT, "
                 "submit_key TEXT, state TEXT, cursor_step TEXT)")  # fmt: skip
    inputs = {"matter": "m-7", "ask": "responses to the special interrogatories, please"}
    conn.execute("INSERT INTO jobs VALUES (1, ?, ?, ?, ?, 'finished', '')",
                 (KIND, json.dumps(inputs), f"seat:{KIND}", submit_key))  # fmt: skip
    conn.commit()
    conn.close()
    return home


class LedgerSeat:
    """The seat's drafting ledger: a row for the broker's id alone."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "drafting_record":
            self.asked.append(str(args.get("job")))
            if args.get("job") != SEAT_ID:
                return {"ok": False, "error": "no_record"}
            return {"ok": True, "job_id": SEAT_ID, "matter_id": "m-7", "matter_number": "M-7",
                    "document_class": "discovery_response", "requester": "a@firm.example", "request_ref": "",
                    "state": "delivered"}  # fmt: skip
        return {"ok": False, "error": "not_queued"}


def _saved(root: Path) -> list[readiness_finder.Saved]:
    got, _ = readiness_finder.saved_requests(root, root / "cases", root / "logs")
    return [s for s in got if s.source == "workspace_home"]


def test_a_home_kept_under_another_name_is_looked_up_by_the_id_the_broker_wrote(tmp_path: Path) -> None:
    _home(tmp_path / "work", "redo-discovery-responses-2", SEAT_ID)
    [s] = _saved(tmp_path / "work")
    assert (s.job_id, s.id_from, s.kind) == (SEAT_ID, "submit_key", "discovery_response")
    seat = LedgerSeat()
    assert readiness_pick.rebuildable(s, seat) == ""  # the rebuild finds the row and the saved words
    assert seat.asked == [SEAT_ID]


def test_a_home_named_by_its_job_reads_the_same_id(tmp_path: Path) -> None:
    _home(tmp_path / "workrunner", SEAT_ID, SEAT_ID)
    [s] = _saved(tmp_path / "workrunner")
    assert (s.job_id, s.id_from) == (SEAT_ID, "home_name")


def test_with_the_ids_matching_and_no_row_the_gap_is_the_seats(tmp_path: Path) -> None:
    other = "01JQ7Z8K3M4N5P6R7S8T9V0W2Y"
    _home(tmp_path / "workrunner", other, other)
    [s] = _saved(tmp_path / "workrunner")
    assert s.id_from == "home_name" and readiness_pick.rebuildable(s, LedgerSeat()) == "envelope_no_record"
