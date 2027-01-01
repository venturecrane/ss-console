"""The status list covers the matters in the firm's litigation stages, read
from Smokeball (``stage.py``, ``inventory.by_stage``), never guessed from file
names. The answers have the shape the seat returns (the probe, 2026-12-03).
Invented matters and ids throughout."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest

from litigation_testkit import M1, M2, LitSeat, NotFound404, ScriptedLit, make_inputs, make_task, matter_docs
from litigation_testkit import stage_answer
from tasks.litigation import firm as firm_mod, inventory, stage
from tasks.litigation.run import LitigationRun

TODAY = dt.date(2026, 10, 7)
DEFAULT = list(stage.DEFAULT_STAGES)


class Boom(Exception):
    status = 500


def _get(stages: dict[str, Any]):
    def get(path: str, **_kw: Any) -> Any:
        mid = path.split("/")[2]
        v = stages[mid]
        if isinstance(v, Exception):
            raise v
        return stage_answer(mid, v) if isinstance(v, str) else v

    return get


def _listed(*ids: str) -> list[dict[str, Any]]:
    return [{"id": i, "number": f"N-{n}"} for n, i in enumerate(ids, 1)]


def test_the_default_stages_are_the_firms_eight_litigation_names():
    assert DEFAULT == [
        "Complaint Filed", "Complaint Filed - Client Notified", "Discovery Sent", "Discovery Received",
        "Discovery Complete", "Depositions Scheduled", "Trial Preparation", "Trial",
    ]  # fmt: skip


def test_a_matter_in_a_litigation_stage_is_in_scope_by_its_exact_name():
    names = {f"m{i}": n for i, n in enumerate(DEFAULT)} | {"t": "  Trial  "}
    keep, bad, _ = inventory.by_stage(_get(names), _listed(*names), DEFAULT, print)
    assert sorted(m["id"] for m in keep) == sorted(names) and bad == []
    assert next(m for m in keep if m["id"] == "t")["stage"] == "Trial"


def test_another_or_unknown_stage_name_is_out_of_scope():
    got = {"a": "Client Treating", "b": "Disbursement Complete", "c": "complaint filed", "d": "Trial Prep"}
    keep, bad, _ = inventory.by_stage(_get(got), _listed(*got), DEFAULT, print)
    assert keep == [] and bad == []


def test_the_firm_widens_the_stages_in_one_line(tmp_path: Path):
    get = _get({"a": "Complaint Filed", "b": "Mediation"})
    narrow, _, _ = inventory.by_stage(get, _listed("a", "b"), DEFAULT, print)
    firm = firm_mod.load(str(make_inputs(tmp_path / "in", litigation_stages=[*DEFAULT, "Mediation"])))
    wide, _, _ = inventory.by_stage(get, _listed("a", "b"), list(firm.get("litigation_stages")), print)
    assert [m["id"] for m in narrow] == ["a"] and [m["id"] for m in wide] == ["a", "b"]
    default = firm_mod.load(str(make_inputs(tmp_path / "d")))
    assert default.get("litigation_stages") == DEFAULT


def test_an_unreadable_stage_is_named_for_that_matter_only():
    got = {
        "a": "Complaint Filed",
        "b": Boom("x"),
        "c": NotFound404("p"),  # a 404 is unreadable, not "no stage"
        "d": stage_answer("d", ""),
        "e": stage_answer("e", "Trial", deleted=True),
        "f": {**stage_answer("f", "Trial"), "stage": None},
    }
    keep, bad, _ = inventory.by_stage(_get(got), _listed(*got), DEFAULT, print)
    assert [m["id"] for m in keep] == ["a"]
    assert [b["number"] for b in bad] == ["N-2", "N-3", "N-4", "N-5", "N-6"]
    assert "deleted" in bad[3]["why"]


def test_read_matches_the_seats_answer_exactly():
    assert stage.read(_get({"a": "Discovery Sent"}), "a") == "Discovery Sent"
    for wrong in (
        ["not", "a", "map"],
        {"name": "Complaint Filed"},  # no stage key
        {**stage_answer("a", "Trial"), "stage": "Trial"},  # a bare name, not the stage object
        {"value": {"stage": {"name": "Complaint Filed", "isDeleted": False}}},  # wrapped
        {**stage_answer("a", "Trial"), "stage": {"name": "Trial"}},  # no isDeleted
        stage_answer("a", "Trial", deleted=True),
    ):
        with pytest.raises(stage.StageUnreadable):
            stage.read(_get({"a": wrong}), "a")
    with pytest.raises(stage.StageUnreadable):
        stage.read(_get({"a": NotFound404("p")}), "a")


def test_no_stage_read_anywhere_holds_the_list_rather_than_sending_it_empty():
    # A renamed route, a missing grant: every per-matter read fails. That is not "no matter is in
    # litigation"; the task holds, by name.
    listed = _listed(*(f"m{i}" for i in range(77)))
    with pytest.raises(stage.NoStageRead) as exc:
        inventory.by_stage(_get({m["id"]: NotFound404("p") for m in listed}), listed, DEFAULT, print)
    assert str(exc.value).startswith("scope_empty: the Smokeball stage could not be read for any of the 77")
    with pytest.raises(stage.NoStageRead):
        inventory.by_stage(_get({"a": NotFound404("p"), "b": Boom()}), _listed("a", "b"), DEFAULT, print)
    # One stage read anywhere, even another stage, is the read working: no hold.
    ok = {"a": NotFound404("p"), "b": "Client Treating"}
    assert inventory.by_stage(_get(ok), _listed("a", "b"), DEFAULT, print)[0] == []


def test_a_matter_the_last_list_carried_that_left_scope_is_named():
    listed = _listed("a", "b", "c")
    keep, _bad, named = inventory.by_stage(
        _get({"a": "Complaint Filed", "b": "Disbursement Complete", "c": Boom()}), listed, DEFAULT, print
    )
    every = listed + [{"id": "x", "number": "N-x"}]
    got = inventory.left_scope({"a", "b", "c", "gone"}, keep, every, named, lambda i: f"was-{i}", True)
    assert got == [
        {"number": "N-2", "why": "its Smokeball stage is now Disbursement Complete"},
        {"number": "was-gone", "why": "it is no longer an open matter"},
    ]
    # A people-scoped list does not name a matter that is simply someone else's or closed.
    assert inventory.left_scope({"gone"}, keep, every, named, str, False) == []


@pytest.fixture(autouse=True)
def _pricing(tmp_path: Path, pricing_path: Path) -> None:
    (tmp_path / "pricing.json").write_text(pricing_path.read_text())


def _run(tmp_path: Path, seat: LitSeat) -> LitigationRun:
    return LitigationRun(
        make_task(tmp_path / "job"),
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=tmp_path / "state",
        seat_factory=lambda: seat,
        client=ScriptedLit(),
        log=lambda m: None,
        today=lambda: TODAY,
        readback_pause=0.0,
    )


def test_a_matter_with_court_papers_outside_the_stage_is_not_listed(tmp_path: Path):
    seat = LitSeat({M1: matter_docs()})
    seat.stages[M1] = "Client Treating"
    v = _run(tmp_path, seat).run()
    assert v.verdict == "held" and v.reason.startswith("scope_empty"), v.reason


def test_a_run_delivers_and_names_the_matter_whose_stage_could_not_be_read(tmp_path: Path):
    seat = LitSeat({M1: matter_docs()})
    seat.stage_errors[M2] = Boom("down")
    r = _run(tmp_path, seat)
    v = r.run()
    assert v.verdict == "delivered", v.reason
    g = json.loads((r.data / "gates.json").read_text())
    assert [n for n, _why in g["notes"][stage.UNREADABLE]] == ["100002"]
    assert [m["id"] for m in json.loads((r.data / "inventory.json").read_text())["matters"]] == [M1]


def test_a_run_whose_stage_reads_all_fail_is_held_by_name(tmp_path: Path):
    seat = LitSeat({M1: matter_docs()})
    seat.stages[M1] = None  # a 404
    seat.stage_errors[M2] = Boom("down")
    v = _run(tmp_path, seat).run()
    assert v.verdict == "held" and "could not be read for any" in v.reason, v.reason


def test_a_run_names_the_tracked_matter_that_left_scope(tmp_path: Path):
    seat = LitSeat({M1: matter_docs()})
    r = _run(tmp_path, seat)
    (r.state / "matters").mkdir(parents=True, exist_ok=True)
    (r.state / "matters" / "m-left.json").write_text(json.dumps({"number": "905664"}))
    v = r.run()
    assert v.verdict == "delivered", v.reason
    g = json.loads((r.data / "gates.json").read_text())
    assert g["notes"][stage.LEFT] == [["905664", "it is no longer an open matter"]]
