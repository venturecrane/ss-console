"""A kind of work the firm's workspace runs is one ``LaneJob`` row (work_kind_sitting.py, sitting_work_kinds.py): which kind of
work a task is, what is checked before anything is taken, and how a sitting that did not finish tells the seat.

A made-up kind of work (``tally``) bound to a real pack kind; the runner itself is stood in by ``sit`` (each test
says the ending it returns), so these test the driver's order and its endings, not a kind."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import work_kind_sitting, sitting_work_kinds
from document_deliverables.support.work_kind_sitting import WorkKindTask

TASK = "01HZZZZZZZZZZZZZZZZZZZZZZZ"
KIND = "negotiation_offers"  # any kind the pack holds: the stand-in ``sit`` never runs it


class Seat:
    """A seat that answers the kind's ops and records every call, in order."""

    def __init__(self, take_ok: bool = True) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.take_ok = take_ok

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        if op == "tally_take":
            return {"ok": True} if self.take_ok else {"ok": False, "error": "refused"}
        if op == "tally_envelope":
            return {"ok": True, "task": {"task_id": args["task"], "ask": "count"}}
        if op.endswith("envelope"):
            return {"ok": False, "error": "not_queued"}
        return {"ok": True}

    def ops(self) -> list[str]:
        return [op for op, _ in self.calls]


class Seen:
    def __init__(self) -> None:
        self.laid = 0
        self.delivered = 0
        self.done = 0


def _work_kind(seen: Seen, **kw: Any) -> WorkKindTask:
    def lay_out(s: work_kind_sitting.WorkKindSitting) -> str | None:
        seen.laid += 1
        return kw.pop("lay_out_says", None)

    def deliver(s: work_kind_sitting.WorkKindSitting) -> str:
        seen.delivered += 1
        return "delivered"

    def done(s: work_kind_sitting.WorkKindSitting) -> None:
        seen.done += 1

    base: dict[str, Any] = {
        "work_kind": "tally",
        "envelope_op": "tally_envelope",
        "envelope_file": "tally-envelope.json",
        "kind_of": lambda env: KIND,
        "lay_out": lay_out,
        "inputs_of": lambda s: {},
        "doorway": lambda s: object(),
        "deliver": deliver,
        "done": done,
    }
    base.update({k: v for k, v in kw.items() if k != "lay_out_says"})
    return WorkKindTask(**base)


def _run(
    tmp: Path, work_kind: WorkKindTask, seat: Seat, monkeypatch: pytest.MonkeyPatch, sits: str = "finished"
) -> str:
    monkeypatch.setattr(work_kind_sitting, "sit", lambda s, kind, worker, pause_at: sits)
    return work_kind.run(
        TASK, home=tmp / TASK, seat=seat, make_worker=lambda: None, cap_usd=5.0, envelope={"task_id": TASK}
    )  # type: ignore[arg-type,return-value]


def test_a_finished_task_is_taken_laid_out_delivered_and_its_inputs_removed(tmp_path, monkeypatch) -> None:
    seen, seat = Seen(), Seat()
    assert _run(tmp_path, _work_kind(seen), seat, monkeypatch) == "delivered"
    assert seat.ops() == ["tally_take"] and (seen.laid, seen.delivered, seen.done) == (1, 1, 1)
    assert json.loads((tmp_path / TASK / "tally-envelope.json").read_text()) == {"task_id": TASK}


def test_a_work_kind_missing_a_piece_takes_nothing(tmp_path, monkeypatch) -> None:
    seen, seat = Seen(), Seat()
    assert _run(tmp_path, _work_kind(seen, deliver=None), seat, monkeypatch) == "lane_not_built:tally"
    assert seat.calls == []


def test_a_kind_the_pack_does_not_hold_takes_nothing(tmp_path, monkeypatch) -> None:
    seen, seat = Seen(), Seat()
    work_kind = _work_kind(seen, kind_of=lambda env: "no_such_kind")
    assert _run(tmp_path, work_kind, seat, monkeypatch) == "kind_not_built:no_such_kind" and seat.calls == []


def test_a_check_before_the_take_stops_the_sitting_with_nothing_taken(tmp_path, monkeypatch) -> None:
    seen, seat = Seen(), Seat()
    caps: list[int] = []

    def before(s: work_kind_sitting.WorkKindSitting, cap: int) -> str | None:
        caps.append(cap)
        return "cost_limit:monthly_budget"

    assert _run(tmp_path, _work_kind(seen, before_take=before), seat, monkeypatch) == "cost_limit:monthly_budget"
    assert seat.calls == [] and seen.laid == 0 and caps == [5_000_000]


def test_a_refused_take_lays_out_nothing(tmp_path, monkeypatch) -> None:
    seen, seat = Seen(), Seat(take_ok=False)
    assert _run(tmp_path, _work_kind(seen), seat, monkeypatch) == "take_refused" and seen.laid == 0


def test_inputs_not_laid_out_with_nothing_paid_give_the_task_back(tmp_path, monkeypatch) -> None:
    seen, seat = Seen(), Seat()
    assert (
        _run(tmp_path, _work_kind(seen, lay_out_says="listing_unreadable"), seat, monkeypatch) == "listing_unreadable"
    )
    assert seat.ops() == ["tally_take", "tally_release"] and seen.delivered == 0


@pytest.mark.parametrize(
    ("ends_failed", "ending", "seat_end"),
    [(True, "could_not_no_matters", True), (False, "needs_smd:no_matters", False)],
)
def test_a_declared_stop_ends_failed_or_is_held_as_the_work_kind_says(
    tmp_path, monkeypatch, ends_failed: bool, ending: str, seat_end: bool
) -> None:
    seen, seat = Seen(), Seat()
    work_kind = _work_kind(seen, stops_end_failed=ends_failed)
    assert _run(tmp_path, work_kind, seat, monkeypatch, sits="help_no_matters") == ending
    ends = [a for op, a in seat.calls if op == "tally_end"]
    assert (ends == [{"task": TASK, "code": "no_matters", "cents": 0}]) is seat_end
    assert seen.delivered == 0 and seen.done == (1 if seat_end else 0)


def test_a_sitting_that_did_not_finish_leaves_its_note_and_its_inputs(tmp_path, monkeypatch) -> None:
    seen, seat = Seen(), Seat()
    assert _run(tmp_path, _work_kind(seen), seat, monkeypatch, sits="continue:read") == "continue:read"
    assert seat.ops() == ["tally_take", "tally_progress"] and seen.done == 0


def test_a_work_kinds_own_driver_runs_in_place_of_the_shared_one(tmp_path) -> None:
    got: list[dict[str, Any]] = []

    def driver(task_id: str, **kw: Any) -> str:
        got.append({"task": task_id, **{k: kw[k] for k in ("cap_usd", "envelope")}})
        return "delivered"

    work_kind = WorkKindTask(work_kind="own", envelope_op="own_envelope", envelope_file="own.json", driver=driver)
    assert (
        work_kind.run(TASK, home=tmp_path, seat=Seat(), make_worker=lambda: None, cap_usd=2.0, envelope={"a": 1})
        == "delivered"
    )  # type: ignore[arg-type]
    assert got == [{"task": TASK, "cap_usd": 2.0, "envelope": {"a": 1}}]


def test_the_table_finds_a_work_kinds_task_by_its_kept_envelope_then_by_each_queue_in_order(
    tmp_path, monkeypatch
) -> None:
    ran: list[tuple[str, Any]] = []

    def row(name: str) -> WorkKindTask:
        def driver(task_id: str, **kw: Any) -> str:
            ran.append((name, kw["envelope"]))
            return f"ran_{name}"

        return WorkKindTask(work_kind=name, envelope_op=f"{name}_envelope", envelope_file=f"{name}.json", driver=driver)

    monkeypatch.setattr(sitting_work_kinds, "WORK_KIND_TASKS", (row("first"), row("tally")))
    seat = Seat()
    home = tmp_path / TASK
    home.mkdir()
    assert (
        sitting_work_kinds.run_work_kind(TASK, home=home, seat=seat, make_worker=lambda: None, cap_usd=1.0)[0]
        == "ran_tally"
    )  # type: ignore[arg-type]
    assert seat.ops() == ["envelope", "first_envelope", "tally_envelope"]
    (home / "first.json").write_text("{}")
    seat.calls.clear()
    assert (
        sitting_work_kinds.run_work_kind(TASK, home=home, seat=seat, make_worker=lambda: None, cap_usd=1.0)[0]
        == "ran_first"
    )  # type: ignore[arg-type]
    assert seat.calls == [] and ran[-1] == ("first", None)


def test_a_document_task_is_handed_back_to_seat_task(tmp_path) -> None:
    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "task": {"task_id": args["task"]}} if op == "envelope" else {"ok": False, "error": "x"}

    end, got = sitting_work_kinds.run_work_kind(TASK, home=tmp_path, seat=seat, make_worker=lambda: None, cap_usd=1.0)  # type: ignore[arg-type]
    assert end is None and got == {"ok": True, "task": {"task_id": TASK}}


def test_a_document_queue_that_could_not_be_read_is_never_taken_for_a_work_kind_task(tmp_path) -> None:
    calls: list[str] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        calls.append(op)
        return {"ok": False, "error": "unreachable"}

    end, got = sitting_work_kinds.run_work_kind(TASK, home=tmp_path, seat=seat, make_worker=lambda: None, cap_usd=1.0)  # type: ignore[arg-type]
    assert end is None and got == {"ok": False, "error": "unreachable"} and calls == ["envelope"]


def test_the_chronology_is_the_tables_first_work_kind_and_keeps_its_envelope_where_it_always_has() -> None:
    from document_deliverables.seat.calls import seat_chron_task

    chron = sitting_work_kinds.WORK_KIND_TASKS[0]
    assert (chron.work_kind, chron.envelope_op, chron.envelope_file) == (
        "chron",
        "chron_envelope",
        seat_chron_task.ENVELOPE,
    )
    assert chron.driver is not None
    assert [work_kind.work_kind for work_kind in sitting_work_kinds.WORK_KIND_TASKS] == [
        "chron",
        "negotiation",
        "litigation",
    ]


class WriteRefused(Seat):
    """A seat that takes the task but answers its release or end write not ok (a dropped connection)."""

    def __init__(self, refuse: str) -> None:
        super().__init__()
        self.refuse = refuse

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == self.refuse:
            self.calls.append((op, args))
            return {"ok": False, "error": "timeout_expired"}
        return super().__call__(op, args)


def test_a_timed_out_read_whose_release_did_not_land_is_held_never_quiet(tmp_path, monkeypatch) -> None:
    """The rule (sitting_end.py, above ``read_ending``): a quiet ``continue:`` only when the seat took the
    release; one it did not take leaves the row the workspace's, so the task is held and mailed."""
    seen = Seen()
    said = "continue:listing_timeout_expired"
    assert _run(tmp_path / "a", _work_kind(seen, lay_out_says=said), Seat(), monkeypatch) == said
    work_kind = _work_kind(Seen(), lay_out_says=said)
    assert _run(tmp_path / "b", work_kind, WriteRefused("tally_release"), monkeypatch) == (
        "could_not_release:listing_timeout_expired"
    )


@pytest.mark.parametrize("lay_out_says", ["continue:plan_timeout_expired", "plan_refused:no_envelope"])
def test_a_slot_whose_end_write_did_not_land_is_held_never_next_slot(tmp_path, monkeypatch, lay_out_says) -> None:
    """A scheduled slot (``stops_end_failed``) ends its row failed before a quiet ``next_slot:``; when the seat
    did not take that end the row stays running, every later slot is refused "already underway" and no
    claim follows to count, so the ending is ``could_not_end:<code>``, held and mailed, its inputs kept."""
    seen = Seen()
    work_kind = _work_kind(seen, lay_out_says=lay_out_says, stops_end_failed=True)
    end = _run(tmp_path, work_kind, WriteRefused("tally_end"), monkeypatch)
    code = lay_out_says.removeprefix("continue:").replace(":", "_")
    assert end == f"could_not_end:{code}" and not end.startswith(("next_slot:", "continue:"))
    assert seen.done == 0


def test_a_declared_stop_whose_end_write_did_not_land_is_held_and_keeps_its_inputs(tmp_path, monkeypatch) -> None:
    seen = Seen()
    work_kind = _work_kind(seen, stops_end_failed=True)
    assert _run(tmp_path, work_kind, WriteRefused("tally_end"), monkeypatch, sits="help_no_matters") == (
        "could_not_end:no_matters"
    )
    assert seen.done == 0


@pytest.mark.parametrize(("error", "ending"), [("timeout_expired", "continue:envelope_timeout_expired"),
                                               ("unreadable", "envelope_unreadable")])  # fmt: skip
def test_a_work_kind_envelope_read_that_failed_is_never_read_as_no_such_task(
    tmp_path, monkeypatch, error, ending
) -> None:
    """The document queue says not_queued, then a kind's own envelope read fails: a timeout waits like any
    read (``read_ending``), any other failure keeps its code; neither becomes ``envelope_not_queued``."""

    def driver(task_id: str, **kw: Any) -> str:
        raise AssertionError("no lane runs on an envelope that was not read")

    work_kind = WorkKindTask(work_kind="tally", envelope_op="tally_envelope", envelope_file="tally.json", driver=driver)
    monkeypatch.setattr(sitting_work_kinds, "WORK_KIND_TASKS", (work_kind,))

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": False, "error": "not_queued" if op == "envelope" else error}

    end, _got = sitting_work_kinds.run_work_kind(TASK, home=tmp_path, seat=seat, make_worker=lambda: None, cap_usd=1.0)  # type: ignore[arg-type]
    assert end == ending
