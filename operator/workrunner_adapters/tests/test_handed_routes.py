"""Every route that lays a job out hands it the voice beside its library (handed.py): the hand-over claim's layout,
the recipe route and an example that arrives later. Every name and value here is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import handed, handover_job, voice_inputs
from workrunner_adapters.tests import voice_fake
from workrunner_adapters.tests.test_handover_job import OWED
from workrunner_adapters.tests.test_handover_job import FakeSeat as HandoverSeat


class _Row(HandoverSeat):
    """The hand-over claim's seat, its row of ``klass`` (or of ``lane``), its matter attorney ``whose`` and its
    voice answered by ``voice`` (voice_fake.answer when None)."""

    def __init__(self, klass: str = "", lane: str = "", whose: dict[str, Any] | None = None, voice: Any = None) -> None:
        super().__init__()
        self.klass, self.lane, self.whose, self.voice = klass, lane, whose, voice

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
                          "envelope": {**got["row"]["envelope"], **({"lane": self.lane} if self.lane else {})}}  # fmt: skip
        return got


def _claim(tmp: Path, seat: _Row) -> tuple[str, Path]:
    return handover_job.run_job(OWED, home_root=tmp / "workrunner", seat=seat), tmp / "workrunner" / OWED / "inputs"


def test_a_demand_row_with_no_attorney_gets_the_firms_voice_in_each_variant_folder(tmp_path: Path) -> None:
    """FALSIFIER: lay the voice once for the bare kind and the letter's own variant folder holds none."""
    from packs.law_ca.demand.steps import VARIANTS

    end, inputs = _claim(tmp_path, _Row(lane="demand", whose={}))
    assert end == "to_monitor" and (inputs / ".ready").is_file()
    for variant in VARIANTS:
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


@pytest.mark.parametrize("lane,klass", [("medchron", ""), ("", "memo")])
def test_a_voice_the_seat_answered_but_could_not_give_is_laid_out_and_says_so(
    tmp_path: Path, lane: str, klass: str
) -> None:
    """FALSIFIER: wait on a voice the seat answered with an error, and the row waits for ever (review, 2026-12-21)."""
    end, inputs = _claim(tmp_path, _Row(lane=lane, klass=klass, voice={"ok": False, "error": "voice_not_read"}))
    assert end == "to_monitor" and (inputs / ".ready").is_file()
    assert handed.record(inputs / "examples") == {"": handed.NOT_READ}
    doc = json.loads((inputs / "examples" / voice_inputs.RECORD).read_text())
    assert doc[""]["attorney"] == "pat asker" and doc[""]["not_read"] == "voice_not_read"


# The recipe route (seat_job.py), with its own test seat.


def _recipe_seat(code: str = "attorney_own_finals") -> Any:
    """The recipe route's test seat, its voice answered, and what lay beside the examples when the draft was filed
    (a delivered job's inputs are removed, seat_home.keep_as_delivered)."""
    from workrunner_adapters.tests import test_seat_job as sj

    class Seat(sj.FakeSeat):
        filed_beside: dict[str, Any] = {}

        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "file":
                home = next(d for d in Path(args["path"]).parents if d.name == sj.JOB)
                (record,) = home.glob("**/inputs/examples/" + voice_inputs.RECORD)
                text = (record.parent / voice_inputs.TEXT).read_text().strip()
                self.filed_beside = {"record": handed.record(record.parent), "text": text}
            got = super().__call__(op, args)
            return voice_fake.answer(args, code=code) if op == "voice" else got

    return Seat


def test_a_recipe_route_discovery_response_gets_its_voice_beside_its_examples(tmp_path: Path) -> None:
    from workrunner_adapters.tests import test_seat_job as sj

    seat = _recipe_seat()()
    assert sj._run(tmp_path, seat, "ok") == "delivered"
    assert seat.filed_beside == {"record": {"": "attorney_own_finals"}, "text": voice_fake.SAID}


def test_an_example_that_arrives_later_keeps_its_voice(tmp_path: Path) -> None:
    """FALSIFIER: move only the Word files from the fresh layout and the job drafts with the old folder's voice."""
    from workrunner_adapters.tests import test_seat_job as sj

    first = _recipe_seat("no_finals")(examples=0, base=0, ref=sj.REF)  # the voice as it was before the example
    assert sj._run(tmp_path, first, "ok") == "asked_firm:example_needed"
    later = _recipe_seat()(ref=sj.REF)
    assert sj._run(tmp_path, later, "ok") == "delivered"
    assert later.filed_beside == {"record": {"": "attorney_own_finals"}, "text": voice_fake.SAID}


def test_a_dropped_voice_read_is_a_wait_never_a_voice_not_read() -> None:
    """FALSIFIER: read no answer at all as "not read" and a dropped connection lays the job out with no voice
    (review, 2026-12-21). It raises as the library read does (seat_calls.py op_library), which RealSeat retries and
    then ends as a wait: nothing is laid out, as test_a_drafting_rows_voice_the_seat_never_answered_waits shows."""
    from workrunner_adapters.seat_errors import SeatUnreachable, error_code, unreachable

    class _Dropped(voice_inputs.VoiceOps):
        def _root(self, argv: list[str]) -> Any:
            return type("Done", (), {"stdout": b""})()

        @staticmethod
        def _payload(stdout: bytes) -> dict[str, Any]:
            return {"ok": False, "error": "no_payload"}

    with pytest.raises(SeatUnreachable) as raised:
        _Dropped().voice_stores("memo")
    assert unreachable(error_code(raised.value))


def test_a_demand_awaiting_its_example_reads_nothing_more_on_each_empty_poll(tmp_path: Path) -> None:
    """FALSIFIER: read the attorney and the voice on every poll, and each hourly look at a letter awaiting its example
    costs two more seat reads (review, 2026-12-21). Once one has come, both are read, once."""
    from workrunner_adapters import demand_ask
    from workrunner_adapters.demand_sitting import ENVELOPE

    home = tmp_path / "home"
    (home / "inputs" / "layout").mkdir(parents=True)
    (home / "inputs" / "layout" / "laid_out.json").write_text(json.dumps({"variant": "pre_suit"}))
    (home / ENVELOPE).write_text(json.dumps({"matter": {"id": "m-invented"}, "request_text": "the letter"}))
    ops: list[str] = []
    held = {"examples": 0}

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        ops.append(op)
        if op == "library":
            return {"ok": True, "base": 0, "examples": held["examples"]}
        if op == "matter_attorney":
            return {"ok": True, "whose": {}}
        return voice_fake.answer(args) if op == "voice" else {"ok": False, "error": "no_such_op"}

    for _ in range(4):
        assert demand_ask.example_arrived(seat, home) is False
    assert ops == ["library"] * 4
    held["examples"] = 1
    assert demand_ask.example_arrived(seat, home) is True
    assert ops[4:] == ["library", "matter_attorney", "voice"]
