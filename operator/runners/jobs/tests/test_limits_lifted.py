"""A job queued under the seat's ``limits: proceed`` (Captain, 2026-12-08): its limits are lifted, kept as
they stood, and what it went past is recorded when its turn ends. Without the queue file's stamp every
limit binds and nothing is recorded (``test_limits.py`` holds the limits themselves)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from jobs import daemon, limit_report, limits as limits_mod, paid
from jobs.limits import LimitHold, Limits


def _limits(**kw: Any) -> Limits:
    base: dict[str, Any] = dict(
        cap_usd=10.0, monthly_budget_usd=50.0, usd_per_scanned_page=0.02, usd_per_audit_claim=0.05
    )
    base.update(kw)
    return Limits(**base)


def test_lifted_limits_raise_on_none_of_the_three(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(limits_mod.FILE_ENV, str(tmp_path / "kept.json"))
    lim = _limits(month_cents_used=4900, allowance_remaining_pages=100, allowance_month="2026-12", lifted=True)
    lim.check_before_first_paid(pages=400, projected_usd=20.0, spent_usd=0.0, stage="extract")
    lim.check_before_paid(projected_usd=20.0, spent_usd=12.0, stage="compose")
    lim.check_each_call(spent_usd=60.0, stage="compose")
    kept = json.loads((tmp_path / "kept.json").read_text())
    assert kept == {"cap_cents": 1000, "budget_cents": 5000, "month_cents_used": 4900, "month": "2026-12",
                    "pages_left": 100, "pages": 400}  # fmt: skip


@pytest.mark.parametrize(
    "check",
    [
        lambda lim: lim.check_before_first_paid(pages=400, projected_usd=0.0, spent_usd=0.0, stage="s"),
        lambda lim: lim.check_before_paid(projected_usd=20.0, spent_usd=0.0, stage="s"),
        lambda lim: lim.check_each_call(spent_usd=60.0, stage="s"),
    ],
)
def test_the_same_limits_unlifted_still_hold(check) -> None:
    with pytest.raises(LimitHold):
        check(_limits(month_cents_used=4900, allowance_remaining_pages=100))


def test_caps_read_the_daemons_variable_and_keep_the_limits(tmp_path, monkeypatch) -> None:
    caps = paid.Caps(cap_usd=10.0, monthly_budget_usd=50.0, month_cents_used=0)
    assert caps.limits().lifted is False
    monkeypatch.setenv(limits_mod.LIFT_ENV, limits_mod.LIFT)
    monkeypatch.setenv(limits_mod.FILE_ENV, str(tmp_path / "kept.json"))
    lim = caps.limits()
    assert lim.lifted is True and lim.with_cap(3.0).lifted is True
    assert json.loads((tmp_path / "kept.json").read_text())["cap_cents"] == 1000
    monkeypatch.setenv(limits_mod.LIFT_ENV, "yes")  # any other value binds
    assert caps.limits().lifted is False


@pytest.mark.parametrize(
    ("stood", "cents", "want"),
    [
        ({"cap_cents": 1000, "budget_cents": 5000, "month_cents_used": 4500}, 1600, (600, 1100)),
        ({"cap_cents": 1000, "budget_cents": 5000, "month_cents_used": 5200}, 300, (0, 300)),
        ({"cap_cents": 1000, "budget_cents": 5000, "month_cents_used": 0}, 900, (0, 0)),
    ],
)
def test_what_a_job_went_past_is_priced_against_its_limits_as_they_stood(stood, cents, want) -> None:
    got = limit_report.overs(stood, cents)
    assert (got["cents_over_cap"], got["cents_over_month"]) == want and got["cents"] == cents


def test_pages_over_the_allowance_are_counted() -> None:
    got = limit_report.overs({"pages": 900, "pages_left": 500, "cap_cents": 1}, 0)
    assert (got["pages"], got["pages_over"]) == (900, 400)


class _Broker:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.sent.append(payload)
        return {"ok": True, "written": True}

    def record(self, job_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        return {}


class _Lane(daemon.Daemon):
    LANE = "drafting"

    def _write_job(self, job_id: str) -> Path:
        return self.job_dir(job_id)

    def _report(self, job_id: str, code: int, out: str) -> str:
        return "delivered"


def _run(tmp_path: Path, monkeypatch, stamp: dict[str, Any]) -> tuple[_Broker, dict[str, str]]:
    broker = _Broker()
    lane = _Lane(run_dir=tmp_path, broker=broker, runner_cmd=["runner"], customer_slug="example")
    jd = lane.job_dir("J1")
    jd.mkdir(parents=True)
    (jd / "envelope.json").write_text(json.dumps({"job_id": "J1", **stamp}))
    seen: dict[str, str] = {}

    def child(_lane, _job, _argv, *, cwd, env, log, pidfile, preexec):
        seen.update(env)
        if env.get(limits_mod.FILE_ENV):  # the child's paid calls kept its limits as they stood
            Path(env[limits_mod.FILE_ENV]).write_text(json.dumps({"cap_cents": 1000, "budget_cents": 5000,
                                                                  "month_cents_used": 0}))  # fmt: skip
        return 0, ""

    monkeypatch.setattr(daemon.child_mod, "run_child", child)
    monkeypatch.setattr(daemon.resume_mod, "start_run", lambda _d, _j, base: base)
    monkeypatch.setattr(daemon.resume_mod, "cut_short_by_stop", lambda *a: False)
    monkeypatch.setattr(daemon.release_drain, "settle", lambda *a, **k: None)
    monkeypatch.setattr(limit_report.spend, "recorded_cents", lambda *_a: 1600)
    monkeypatch.setattr(lane, "_cgroup_preexec", lambda: None)
    assert lane.run_job("J1") == "delivered"
    return broker, seen


def test_a_stamped_job_runs_lifted_and_records_what_it_went_past(tmp_path, monkeypatch) -> None:
    broker, env = _run(tmp_path, monkeypatch, {"limits": "proceed"})
    assert env[limits_mod.LIFT_ENV] == limits_mod.LIFT
    (sent,) = broker.sent
    assert sent["action"] == "limits_crossed_record" and (sent["lane"], sent["job_id"]) == ("drafting", "J1")
    assert (sent["cents"], sent["cents_over_cap"], sent["cents_over_month"]) == (1600, 600, 0)


def test_an_unstamped_job_binds_and_records_nothing(tmp_path, monkeypatch) -> None:
    broker, env = _run(tmp_path, monkeypatch, {})
    assert limits_mod.LIFT_ENV not in env and limits_mod.FILE_ENV not in env
    assert broker.sent == []


def test_a_broker_that_cannot_be_reached_never_breaks_the_ending(tmp_path, monkeypatch) -> None:
    class Down(_Broker):
        def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("socket gone")

    jd = tmp_path / "J2"
    jd.mkdir()
    (jd / "envelope.json").write_text(json.dumps({"limits": "proceed"}))
    (jd / limit_report.KEPT).write_text(json.dumps({"cap_cents": 1}))
    monkeypatch.setattr(limit_report.spend, "recorded_cents", lambda *_a: 5)

    class D:
        LANE, broker, clock = "records", Down(), staticmethod(lambda: 0.0)

    assert limit_report.send(D(), "J2", jd) is None
