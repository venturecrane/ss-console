"""The status list covers the matters in the firm's litigation stages, read
from Smokeball (``stage.py``, ``inventory.by_stage``), never guessed from file
names. Invented matters throughout."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest

from litigation_testkit import M1, M2, LitSeat, NotFound404, ScriptedLit, make_inputs, make_job, matter_docs
from jobs.litigation import firm as firm_mod, inventory, stage
from jobs.litigation.run import LitigationRun

TODAY = dt.date(2026, 10, 7)


class Boom(Exception):
    status = 500


def _get(stages: dict[str, Any]):
    def get(path: str, **_kw: Any) -> Any:
        mid = path.split("/")[2]
        v = stages[mid]
        if isinstance(v, Exception):
            raise v
        return v

    return get


def _row(name: str | None) -> dict[str, Any]:
    return {"stage": None if name is None else {"id": "s", "name": name}}


def _listed(*ids: str) -> list[dict[str, Any]]:
    return [{"id": i, "number": f"N-{n}"} for n, i in enumerate(ids, 1)]


def test_a_matter_in_the_firm_stage_is_in_scope():
    keep, bad = inventory.by_stage(_get({"a": _row("complaint  filed")}), _listed("a"), ["Complaint Filed"], print)
    assert [m["id"] for m in keep] == ["a"] and keep[0]["stage"] == "complaint  filed" and bad == []


def test_a_matter_in_another_stage_or_none_is_out_of_scope():
    got = {"a": _row("Pre-Litigation"), "b": _row(None), "c": NotFound404("/matters/c/stages")}
    keep, bad = inventory.by_stage(_get(got), _listed("a", "b", "c"), ["Complaint Filed"], print)
    assert keep == [] and bad == []


def test_the_firm_widens_the_stages_in_one_line(tmp_path: Path):
    get = _get({"a": _row("Complaint Filed"), "b": _row("Discovery")})
    narrow, _ = inventory.by_stage(get, _listed("a", "b"), ["Complaint Filed"], print)
    firm = firm_mod.load(str(make_inputs(tmp_path / "in", litigation_stages=["Complaint Filed", "Discovery"])))
    wide, _ = inventory.by_stage(get, _listed("a", "b"), list(firm.get("litigation_stages")), print)
    assert [m["id"] for m in narrow] == ["a"] and [m["id"] for m in wide] == ["a", "b"]
    default = firm_mod.load(str(make_inputs(tmp_path / "d")))
    assert default.get("litigation_stages") == ["Complaint Filed"]


def test_an_unreadable_stage_is_named_for_that_matter_only():
    got = {"a": _row("Complaint Filed"), "b": Boom("x"), "c": {"stage": {"name": ""}}}
    keep, bad = inventory.by_stage(_get(got), _listed("a", "b", "c"), ["Complaint Filed"], print)
    assert [m["id"] for m in keep] == ["a"]
    assert [b["number"] for b in bad] == ["N-2", "N-3"]


def test_every_stage_read_failing_fails_the_list():
    with pytest.raises(inventory.InventoryError):
        inventory.by_stage(_get({"a": Boom(), "b": Boom()}), _listed("a", "b"), ["Complaint Filed"], print)


def test_read_never_guesses():
    assert stage.read(_get({"a": NotFound404("p")}), "a") is None
    with pytest.raises(stage.StageUnreadable):
        stage.read(_get({"a": ["not", "a", "map"]}), "a")


@pytest.fixture(autouse=True)
def _pricing(tmp_path: Path, pricing_path: Path) -> None:
    (tmp_path / "pricing.json").write_text(pricing_path.read_text())


def _run(tmp_path: Path, seat: LitSeat) -> LitigationRun:
    return LitigationRun(
        make_job(tmp_path / "job"),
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
    seat.stages[M1] = "Pre-Litigation"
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
