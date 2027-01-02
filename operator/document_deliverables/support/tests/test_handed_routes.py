"""The claim of a handed request hands a task the voice beside its library (handed.py); an example that arrives later
keeps it too (test_seat_task.py). Every name and value here is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.library.by_hand import voice_inputs
from document_deliverables.support import handed, handed_task
from document_deliverables.support.tests import voice_fake
from document_deliverables.support.tests.test_handed_task import OWED
from document_deliverables.support.tests.test_handed_task import FakeSeat as HandedSeat


class _Row(HandedSeat):
    """The handed request claim's seat, its row of ``klass`` (or of ``lane``), its matter attorney ``whose`` and its
    voice answered by ``voice`` (voice_fake.answer when None)."""

    def __init__(
        self, klass: str = "", work_kind: str = "", whose: dict[str, Any] | None = None, voice: Any = None
    ) -> None:
        super().__init__()
        self.klass, self.work_kind, self.whose, self.voice = klass, work_kind, whose, voice

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "voice":
            self.ops.append(op)
            return voice_fake.answer(args) if self.voice is None else self.voice
        if op == "matter_attorney" and self.whose is not None:
            self.ops.append(op)
            return {"ok": True, "whose": self.whose}
        got = super().__call__(op, args)
        if op == "handover_row" and got.get("ok"):
            got["row"] = {**got["row"], "document_class": self.klass,
                          "envelope": {**got["row"]["envelope"], **({"work_kind": self.work_kind} if self.work_kind else {})}}  # fmt: skip
        return got


def _claim(tmp: Path, seat: _Row) -> tuple[str, Path]:
    return handed_task.run_task(OWED, home_root=tmp / "workrunner", seat=seat), tmp / "workrunner" / OWED / "inputs"


def test_a_demand_row_with_no_attorney_gets_the_firms_voice_in_each_variant_folder(tmp_path: Path) -> None:
    """FALSIFIER: lay the voice once for the bare kind and the letter's own variant folder holds none."""
    from document_deliverables.support.row_home import DEMAND_VARIANTS

    end, inputs = _claim(tmp_path, _Row(work_kind="demand", whose={}))
    assert end == "to_monitor" and (inputs / ".ready").is_file()
    for variant in DEMAND_VARIANTS:
        assert handed.record(inputs / "examples" / variant) == {"": "no_attorney"}


@pytest.mark.parametrize("error", ["seat_unreachable", "connection_reset_error"])
def test_a_drafting_rows_voice_the_seat_never_answered_waits_with_nothing_held(tmp_path: Path, error: str) -> None:
    """FALSIFIER: lay a drafting row out without its voice and the lead drafts in no one's voice."""
    seat = _Row(klass="memo", voice={"ok": False, "error": error})
    end, inputs = _claim(tmp_path, seat)
    assert not (inputs / ".ready").exists() and handed.record(inputs / "examples") is None  # laid out again next time
    assert end == "to_monitor" and not {"file", "file_version", "handover_deliver"} & set(seat.ops)


def test_a_drafting_rows_voice_the_seat_answered_unusable_is_the_leads_to_meet(tmp_path: Path) -> None:
    end, inputs = _claim(tmp_path, _Row(klass="memo", voice={"ok": False, "error": "preferences_unusable"}))
    assert end == "to_monitor" and (inputs / ".ready").is_file()


@pytest.mark.parametrize("work_kind,klass", [("medchron", ""), ("", "memo")])
def test_a_voice_the_seat_answered_but_could_not_give_is_laid_out_and_says_so(
    tmp_path: Path, work_kind: str, klass: str
) -> None:
    """FALSIFIER: wait on a voice the seat answered with an error, and the row waits for ever (review, 2026-12-21)."""
    end, inputs = _claim(
        tmp_path, _Row(work_kind=work_kind, klass=klass, voice={"ok": False, "error": "voice_not_read"})
    )
    assert end == "to_monitor" and (inputs / ".ready").is_file()
    assert handed.record(inputs / "examples") == {"": handed.NOT_READ}
    doc = json.loads((inputs / "examples" / voice_inputs.RECORD).read_text())
    assert doc[""]["attorney"] == "pat asker" and doc[""]["not_read"] == "voice_not_read"


def test_a_dropped_voice_read_is_a_wait_never_a_voice_not_read() -> None:
    """FALSIFIER: read no answer at all as "not read" and a dropped connection lays the task out with no voice
    (review, 2026-12-21). It raises as the library read does (seat_calls.py op_library), which RealSeat retries and
    then ends as a wait: nothing is laid out, as test_a_drafting_rows_voice_the_seat_never_answered_waits shows."""
    from document_deliverables.seat.calls.seat_errors import SeatUnreachable, error_code, unreachable

    class _Dropped(voice_inputs.VoiceOps):
        def _root(self, argv: list[str]) -> Any:
            return type("Done", (), {"stdout": b""})()

        @staticmethod
        def _payload(stdout: bytes) -> dict[str, Any]:
            return {"ok": False, "error": "no_payload"}

    with pytest.raises(SeatUnreachable) as raised:
        _Dropped().voice_stores("memo")
    assert unreachable(error_code(raised.value))
