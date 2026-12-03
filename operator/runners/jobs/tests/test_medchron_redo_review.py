"""The runner's half of the redo review's fixes (2026-12-03). Synthetic values.

* In a redo, ``visit_once`` itself stops the job (exit 2, held, merged.md the
  union) the moment it cannot state every eligible visit once: a visit fell
  back, one was not composed for want of budget, or none was composed. The
  budget stopping a call is never a fall-back: that visit and every later one
  are not_selected.
* A redo's unit in the each write-up form holds, and ``visit_once release``
  refuses a redo's unit.
* ``redo_form`` reads the month's spend from the broker's allowance, asks the
  broker to run every submit check before it stages, and passes SMD's
  ``--handled`` marks; whether a failed redo blocks is the broker's check.
* The lane never holds a filed redo because the newer-delivery read failed: it
  leaves the ending unrecorded, parked, and reads again on a later poll.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs.medchron import form as FORM, redo_form, redo_live
from jobs.medchron.lane import MedchronLane
from jobs.stages import visit_once as vo, visit_once_redo as R
from test_medchron_redo_guards import NEWER, _main_with
from test_compose_stages import firm_headings  # noqa: F401 - firm_headings is a pytest fixture, used by name
from test_visit_once_stage import REDO_OF, Calls, Pricing, V, _record, _seed, _use, stage  # noqa: F401 - stage is a pytest fixture, used by name


def _redo(sr: Any) -> Path:
    """Make ``sr`` a redo with its side copy present (no prior edits)."""
    sr.job = replace(sr.job, redo_of=REDO_OF)
    prior = sr.slug_dir.parent / vo.PRIOR_DIR / "runs" / sr.unit.unit
    prior.mkdir(parents=True)
    (prior / "entry_read.json").write_text(json.dumps({"applied": 0}))
    return prior


# -- fix 1: the budget stop is not a fall-back ----------------------------------------


def test_the_budget_stopping_a_call_leaves_that_visit_and_the_rest_not_selected(stage, monkeypatch):
    sr, _ = stage
    big, small = V(5, pages=tuple(range(1, 31))), V(6, ex=2, fragments=2)
    d = _seed(sr, [big, small])
    calls = Calls([big, small])
    calls.per_piece = 1.0
    _use(monkeypatch, calls)
    monkeypatch.setattr(vo, "money", lambda _sr: (40 * vo.RATE + 0.05, 0.0, Pricing()))
    assert vo.run(sr) == 0  # not a redo: the stage ends with counts, as before
    rec = _record(d)
    assert rec["fell_back"] == 0 and rec["fell_back_by_reason"] == {}
    assert rec["not_selected"] == 2 and rec["composed"] == 0


# -- fix 2: a redo stops at visit_once --------------------------------------------------


def test_a_redo_the_budget_stops_holds_at_visit_once(stage, monkeypatch):
    sr, _ = stage
    big, small = V(5, pages=tuple(range(1, 31))), V(6, ex=2, fragments=2)
    d = _seed(sr, [big, small])
    _redo(sr)
    calls = Calls([big, small])
    calls.per_piece = 1.0
    _use(monkeypatch, calls)
    monkeypatch.setattr(vo, "money", lambda _sr: (40 * vo.RATE + 0.05, 0.0, Pricing()))
    assert vo.run(sr) == R.EXIT_REDO
    rec = _record(d)
    assert rec["form"] == "once" and "not composed" in rec["held"] and rec["not_selected"] == 2
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()


def test_a_redo_with_visits_left_not_selected_holds_at_visit_once(stage, monkeypatch):
    sr, _ = stage
    vs = [V(k + 1, ex=k + 1) for k in range(5)]
    d = _seed(sr, vs)
    _redo(sr)
    _use(monkeypatch, Calls(vs))
    monkeypatch.setattr(vo, "money", lambda _sr: (3 * 10 * vo.RATE + 0.1, 0.0, Pricing()))
    assert vo.run(sr) == R.EXIT_REDO
    rec = _record(d)
    assert rec["composed"] == 3 and rec["not_selected"] == 2 and "2 eligible visit(s)" in rec["held"]
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()


def test_a_redo_that_composes_every_visit_passes_visit_once(stage, monkeypatch):
    sr, _ = stage
    vs = [V(k + 1, ex=k + 1) for k in range(3)]
    d = _seed(sr, vs)
    _redo(sr)
    _use(monkeypatch, Calls(vs))
    assert vo.run(sr) == 0
    rec = _record(d)
    assert rec["composed"] == 3 and rec["not_selected"] == 0 and "held" not in rec


def test_short_names_each_way_a_redo_cannot_state_every_visit_once():
    ok, fell = NS(status="composed"), NS(status="fell_back")
    plan = NS(eligible=[1, 2], not_selected=[])
    assert R.short(plan, {0: ok, 1: ok}) is None
    assert "fell back" in str(R.short(plan, {0: ok, 1: fell}))
    assert "not composed" in str(R.short(NS(eligible=[1, 2], not_selected=[2]), {0: ok}))
    assert "none of 2" in str(R.short(plan, {}))
    assert R.short(NS(eligible=[], not_selected=[]), {}) is None


def test_a_redo_stop_at_visit_once_holds_the_job_as_redo_no_collapse():
    """Both redo stops exit ``EXIT_REDO``, which the DAG maps to a HELD job whose
    reason reads as ``redo_no_collapse`` (paged to SMD), never the ordinary
    visit_once hold a first-time chronology reaches."""
    from jobs.medchron import dag
    from jobs.proof import holds

    stage_ = dag.by_name()["visit_once"]
    outcome, reason = stage_.exit_map[R.EXIT_REDO]
    assert R.EXIT_REDO not in (vo.EXIT_HELD, vo.EXIT_REFUSED)
    assert (outcome, reason) == (
        dag.HELD,
        "redo_no_collapse: visit_once: the redo cannot state every eligible visit once",
    )
    assert holds.classify("medchron", reason) == (holds.SMD_FINISHING, "gate_held")
    assert stage_.exit_map[vo.EXIT_HELD][1].startswith("visit_once held:")


# -- fix 3: each write-up never serves a redo -------------------------------------------


def test_a_redo_unit_in_the_each_writeup_form_holds_and_release_refuses_it(stage, monkeypatch):
    sr, _ = stage
    v = V(5)
    d = _seed(sr, [v])
    _redo(sr)
    FORM.visits_set(sr.slug_dir, sr.unit.unit, "each_writeup", "invented: set by hand")
    monkeypatch.setattr(vo, "_calls", lambda: pytest.fail("a held redo spends nothing"))
    assert vo.run(sr) == R.EXIT_REDO
    assert _record(d)["held"] == R.EACH_HELD
    argv = ["release", "--slug-dir", str(sr.slug_dir), "--unit", sr.unit.unit, "--why", "held twice"]
    assert vo.main(argv) == 2
    with pytest.raises(R.ReleaseRefused, match="belongs to a redo"):
        vo.release(sr.slug_dir, sr.unit.unit, "held twice")


def test_release_refuses_a_unit_recorded_as_a_redos_even_without_its_side_copy(stage, monkeypatch):
    sr, _ = stage
    _seed(sr, [V(5)])
    sr.job = replace(sr.job, redo_of=REDO_OF)
    FORM.visits_form(sr)  # records the form, and that the unit is a redo's
    assert FORM.redo_marked(sr.slug_dir, sr.unit.unit)
    with pytest.raises(R.ReleaseRefused):
        vo.release(sr.slug_dir, sr.unit.unit, "held twice")
    sr.job = replace(sr.job, redo_of=None)
    other = sr.slug_dir / "runs" / "beta"
    other.mkdir(parents=True)
    assert vo.release(sr.slug_dir, "beta", "held twice") == "each_writeup"  # not a redo's: released


# -- fixes 4 to 6: the command -----------------------------------------------------------


def _command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any], cents: Any = 0):
    sent: list[dict[str, Any]] = []
    staged = _main_with(tmp_path, monkeypatch, lambda _d, r: sent.append(r) or {"accepted": True, "job_id": "J2"})
    seen: list[dict[str, Any]] = []
    rows = answer.pop("jobs", [])

    def request(req: dict[str, Any]) -> dict[str, Any]:
        seen.append(req)
        return {"ok": True, "jobs": rows} if req.get("action") == "medchron_job_status" else dict(answer)

    import jobs.medchron.lane as lane_mod

    d = lane_mod.build()
    d.broker = NS(_request=request, allowance=lambda: {"cents_used": cents})
    return staged, sent, seen


def test_the_command_reads_the_months_spend_from_the_brokers_allowance(tmp_path, monkeypatch):
    from jobs.medchron import redo_plan

    staged, _sent, _seen = _command(tmp_path, monkeypatch, {"checked": True}, cents=4321)
    got: list[Any] = []
    monkeypatch.setattr(redo_plan, "project", lambda *a, **k: got.append(a) or {"refused": None, "total_usd": 1.0})
    assert redo_form.main([OLD_ID, "--by", "Sam", "--source", "x", "--cap", "150"]) == 0
    assert got and got[0][-1] == 4321
    _staged, _sent, _seen = _command(tmp_path / "b", monkeypatch, {"checked": True}, cents=None)
    assert redo_form.main([OLD_ID, "--by", "Sam", "--source", "x", "--cap", "150"]) == 2  # no spend said: refused


def test_the_command_stages_nothing_when_the_broker_check_refuses(tmp_path, monkeypatch, capsys):
    no_reply = "redo_refused:no_reply: the delivered job's request email is not in this seat's Inbox"
    staged, sent, seen = _command(tmp_path, monkeypatch, {"checked": False, "reason": no_reply})
    assert redo_form.main([OLD_ID, "--by", "Sam", "--source", "x", "--cap", "150"]) == 2
    assert sent == [] and not staged.exists()
    assert "no_reply" in capsys.readouterr().err
    checked = [r for r in seen if (r.get("redo") or {}).get("check_only")]
    assert len(checked) == 1 and "work" not in checked[0]  # where root staged from is never the broker's


def test_a_dry_run_also_asks_the_broker_check(tmp_path, monkeypatch):
    from jobs.medchron import redo_plan

    _command(tmp_path, monkeypatch, {"checked": False, "reason": "redo_refused:no_reply: gone"})
    monkeypatch.setattr(redo_form, "estimate", lambda *a, **k: {})
    monkeypatch.setattr(redo_form, "old_envelope", lambda *a, **k: {})
    monkeypatch.setattr(redo_plan, "project", lambda *a, **k: {"refused": None, "total_usd": 1.0})
    assert redo_form.main([OLD_ID, "--by", "Sam", "--source", "x", "--cap", "150", "--dry-run"]) == 2


def test_failed_redos_are_the_brokers_to_judge_by_its_handled_marks(tmp_path, monkeypatch, capsys):
    """Redo A failed and SMD marked it handled on an earlier run (the broker
    keeps that mark); redo B failed since. ``--handled B`` alone goes through:
    the runner never refuses a failed redo itself, and the broker's check (which
    reads every mark) decides. A broker refusal is relayed, nothing staged."""
    earlier, failed = "01JZZZZZZZZZZZZZZZZZZZZZZA", NEWER
    rows = [{"id": earlier, "redo_of": OLD_ID, "state": "failed"}, {"id": failed, "redo_of": OLD_ID, "state": "failed"}]
    _staged, sent, seen = _command(tmp_path, monkeypatch, {"checked": True, "jobs": rows})
    assert redo_form.main([OLD_ID, "--by", "Sam", "--source", "x", "--cap", "150", "--handled", failed]) == 0
    assert sent and sent[0]["redo"]["handled"] == [failed]
    assert [r["redo"]["handled"] for r in seen if (r.get("redo") or {}).get("check_only")] == [[failed]]
    blocked = f"redo_refused:in_flight: job {failed} already redoes job {OLD_ID}"
    staged, sent, _seen = _command(tmp_path / "b", monkeypatch, {"checked": False, "reason": blocked, "jobs": rows})
    assert redo_form.main([OLD_ID, "--by", "Sam", "--source", "x", "--cap", "150"]) == 2
    assert sent == [] and not staged.exists() and "in_flight" in capsys.readouterr().err


# -- fix 7: the lane never holds a filed redo on a failed read ---------------------------


class _Lane:
    """The lane's state methods over a dict, around the real ``_report`` pieces."""

    def __init__(self, tmp_path: Path, reads: list[str]) -> None:
        self.jobs = tmp_path / "jobs"
        (self.jobs / "J2").mkdir(parents=True)
        self.state: dict[str, dict[str, Any]] = {}
        self.reads = reads
        self.reported: list[tuple[str, int, str]] = []
        self.alerts: list[str] = []
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    def _daemon_state(self, job_id: str) -> dict[str, Any]:
        return dict(self.state.get(job_id, {}))

    def _write_state(self, job_id: str, **fields: Any) -> None:
        self.state.setdefault(job_id, {}).update(fields)

    def _report(self, job_id: str, code: int, out: str) -> str:
        self.reported.append((job_id, code, out))
        state = MedchronLane._redo_still_newest(self, job_id, "delivered", {"delivery": {"redo": {"of": OLD_ID}}})  # type: ignore[arg-type]
        if state == "unconfirmed":
            return redo_live.defer(self, job_id, code, out)
        redo_live.confirmed(self, job_id)
        return state

    def _redo_newer(self, _job_id: str) -> str:
        return self.reads.pop(0)


def test_a_failed_newer_read_parks_the_ending_and_a_later_poll_records_it(tmp_path, monkeypatch):
    from jobs.proof import watch

    lane = _Lane(tmp_path, ["unknown", "unknown", "none"])
    monkeypatch.setattr(watch, "alert", lambda _d, job_id, code, detail, unit: lane.alerts.append(code) or True)
    assert lane._report("J2", 0, "the child's output") == "waiting"
    parked = lane.state["J2"]
    assert parked["state"] == "held" and parked["held_paused"] is False  # never run again by itself
    assert parked[redo_live.UNCONFIRMED]["out"] == "the child's output" and "reason" not in parked
    lane.now = 40 * 60.0  # past the bound: SMD is paged once, and the reads go on
    assert redo_live.retry(lane) == 1 and lane.alerts == ["ending_unrecorded"]
    assert lane.state["J2"][redo_live.UNCONFIRMED]["first_at"] == 0.0
    assert redo_live.retry(lane) == 1  # the read now says none newer: recorded
    assert lane.reported[-1] == ("J2", 0, "the child's output")
    assert lane.state["J2"][redo_live.UNCONFIRMED] is None and redo_live.retry(lane) == 0
    assert lane.alerts == ["ending_unrecorded"]


def test_only_a_named_newer_job_holds_a_filed_redo():
    lane = NS(_redo_newer=lambda _j: NEWER)
    fields: dict[str, Any] = {"delivery": {"redo": {"of": OLD_ID}}}
    assert MedchronLane._redo_still_newest(lane, "J2", "delivered", fields) == "held"  # type: ignore[arg-type]
    assert f"is job {NEWER}" in fields["reason"]
    lane = NS(_redo_newer=lambda _j: "unknown")
    fields = {"delivery": {"redo": {"of": OLD_ID}}}
    assert MedchronLane._redo_still_newest(lane, "J2", "delivered", fields) == "unconfirmed"  # type: ignore[arg-type]
    assert "reason" not in fields


def test_the_lane_report_parks_and_poll_reads_again():
    import inspect

    report = inspect.getsource(MedchronLane._report)
    assert "return redo_live.defer(self, job_id, code, out)" in report
    assert "redo_live.retry(self)" in inspect.getsource(MedchronLane.poll_requests)


OLD_ID = "01M8TBR8000000000000000000"
