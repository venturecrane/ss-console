"""The runner's half of the redo review's fixes (2026-12-03). Synthetic values.

* ``redo_form`` reads the month's spend from the broker's allowance, asks the
  broker to run every submit check before it stages, and passes SMD's
  ``--handled`` marks; whether a failed redo blocks is the broker's check.
* The lane never holds a filed redo because the newer-delivery read failed: it
  leaves the ending unrecorded, parked, and reads again on a later poll.

The review's first three fixes held a redo at ``visit_once``, removed with
that stage (plan chron-visit-first): a redo now writes visit first, and
``render``'s backstop (``redo.not_once``, ``tests/test_medchron_redo.py``)
holds one whose record does not show each visit written once.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs.medchron import redo_form, redo_live
from jobs.medchron.lane import MedchronLane
from test_medchron_redo_guards import NEWER, _main_with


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
