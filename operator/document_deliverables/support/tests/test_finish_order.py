"""A chronology's finish reads before it takes, gives back a take it made when it stops with nothing filed,
and after a lost answer only records (2026-12-07, the records review's order fault, checked here)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from document_deliverables.support import finish_from
from document_deliverables.support.tests.chron_fakes import TASK, ChronSeat
from document_deliverables.support.tests.test_finish_from import _finish, dry  # noqa: F401 - dry is a pytest fixture used by name


def test_a_sittings_receipts_stop_the_finish_before_it_takes_the_task(tmp_path: Path, dry: Path) -> None:
    home = tmp_path / "workrunner" / TASK
    home.mkdir(parents=True)
    (home / "filed.json").write_text(json.dumps({"u:1:file_document:0": {"file_id": "x", "sha256": "s"}}))
    seat = ChronSeat()
    assert _finish(tmp_path, seat, dry) == "finish_after_sitting_filed"
    assert "chron_take" not in seat.ops and "chron_release" not in seat.ops


def test_a_failed_read_after_the_finishs_own_take_gives_the_task_back_and_a_wait_keeps_it(
    tmp_path: Path, dry: Path
) -> None:
    class NoFacts(ChronSeat):
        def op_chron_facts(self, task: str, matter_id: str, request_ref: str, cap_usd: Any) -> dict[str, Any]:
            return {"ok": False, "error": "seat_unreachable"}

    seat = NoFacts()
    assert _finish(tmp_path / "a", seat, dry) == "facts_seat_unreachable"
    assert seat.ops[-1] == "chron_release" and "file" not in seat.ops

    class Already(NoFacts):
        def op_chron_take(self, task: str) -> dict[str, Any]:
            return {"ok": True, "already": True}

    kept = Already()
    assert _finish(tmp_path / "b", kept, dry) == "facts_seat_unreachable"
    assert "chron_release" not in kept.ops  # a take made before this finish is not this finish's to give back
    waits = ChronSeat(pages_left=2)
    assert _finish(tmp_path / "c", waits, dry).startswith("waiting_allowance:")
    assert "chron_release" not in waits.ops  # a wait on SMD keeps the take, as a sitting's does


def test_after_a_lost_answer_a_finish_only_records_and_never_takes_or_lists_again(tmp_path: Path, dry: Path) -> None:
    seat = ChronSeat()
    assert _finish(tmp_path, seat, dry) == "delivered"
    (tmp_path / "workrunner" / TASK / "delivered.json").unlink()  # the answer lost before it was marked here
    seat.ops.clear()
    assert _finish(tmp_path, seat, dry) == "delivered"
    assert seat.ops == ["chron_deliver:dry"]  # the recorder says it is already the task's
    assert (tmp_path / "workrunner" / TASK / finish_from.FINISH_FILED).is_file()
