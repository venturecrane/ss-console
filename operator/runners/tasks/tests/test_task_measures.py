"""Every task keeps the limits it ran under and its pages, and the daemon puts them on its row; a task queued
under the seat's ``limits.mode: proceed`` also runs with its limits lifted (Captain, 2026-12-08). Without
the queue file's stamp every limit binds (``test_limits.py`` holds the limits themselves)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.matter_file import paid
from tasks import daemon, task_measures, limits as limits_mod
from tasks.limits import LimitHold, Limits
from document_deliverables.matter_file.papers import store as page_store_mod


def _limits(**kw: Any) -> Limits:
    base: dict[str, Any] = dict(
        cap_usd=10.0, monthly_budget_usd=50.0, usd_per_scanned_page=0.02, usd_per_audit_claim=0.05
    )
    base.update(kw)
    return Limits(**base)


def test_lifted_limits_raise_on_none_of_the_three(tmp_path, monkeypatch) -> None:
    lim = _limits(month_cents_used=4900, allowance_remaining_pages=100, lifted=True)
    lim.check_before_first_paid(pages=400, projected_usd=20.0, spent_usd=0.0, stage="extract")
    lim.check_before_paid(projected_usd=20.0, spent_usd=12.0, stage="compose")
    lim.check_each_call(spent_usd=60.0, stage="compose")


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


def test_every_task_keeps_its_limits_as_they_stood_and_the_pages_it_counted(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(limits_mod.FILE_ENV, str(tmp_path / "kept.json"))
    lim = paid.Caps(
        cap_usd=10.0, monthly_budget_usd=50.0, month_cents_used=4900, allowance_remaining_pages=100
    ).limits()
    assert lim.lifted is False
    with pytest.raises(LimitHold):  # bound, and kept all the same
        lim.check_before_first_paid(pages=400, projected_usd=0.0, spent_usd=0.0, stage="extract")
    kept = json.loads((tmp_path / "kept.json").read_text())
    assert kept == {"cap_cents": 1000, "budget_cents": 5000, "month_cents_used": 4900, "pages_left": 100, "pages": 400}


def test_a_tasks_paid_session_keeps_its_limits_with_no_page_check(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(limits_mod.FILE_ENV, str(tmp_path / "kept.json"))
    paid.Caps(cap_usd=2.5, monthly_budget_usd=50.0, month_cents_used=120).limits()
    assert json.loads((tmp_path / "kept.json").read_text()) == {
        "cap_cents": 250,
        "budget_cents": 5000,
        "month_cents_used": 120,
    }


def test_caps_read_the_daemons_lift(tmp_path, monkeypatch) -> None:
    caps = paid.Caps(cap_usd=10.0, monthly_budget_usd=50.0, month_cents_used=0)
    assert caps.limits().lifted is False
    monkeypatch.setenv(limits_mod.LIFT_ENV, limits_mod.LIFT)
    assert caps.limits().lifted is True and caps.limits().with_cap(3.0).lifted is True
    monkeypatch.setenv(limits_mod.LIFT_ENV, "yes")  # any other value binds
    assert caps.limits().lifted is False


class _Broker:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.sent.append(payload)
        return {"ok": True, "written": True}

    def record(self, task_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        return {}


class _WorkKind(daemon.Daemon):
    WORK_KIND = "drafting"

    def _write_task(self, task_id: str) -> Path:
        return self.task_dir(task_id)

    def _report(self, task_id: str, code: int, out: str) -> str:
        return "delivered"


def _run(
    tmp_path: Path, monkeypatch, stamp: dict[str, Any], kept: dict[str, Any] | None
) -> tuple[_Broker, dict[str, str]]:
    broker = _Broker()
    work_kind = _WorkKind(run_dir=tmp_path, broker=broker, runner_cmd=["runner"], customer_slug="example")
    jd = work_kind.task_dir("J1")
    jd.mkdir(parents=True)
    (jd / "envelope.json").write_text(json.dumps({"task_id": "J1", **stamp}))
    seen: dict[str, str] = {}

    def child(_work_kind, _task, _argv, *, cwd, env, log, pidfile, preexec):
        seen.update(env)
        if kept is not None:  # the child's paid session kept its limits as they stood
            Path(env[limits_mod.FILE_ENV]).write_text(json.dumps(kept))
        return 0, ""

    monkeypatch.setattr(daemon.child_mod, "run_child", child)
    monkeypatch.setattr(daemon.resume_mod, "start_run", lambda _d, _j, base: base)
    monkeypatch.setattr(daemon.resume_mod, "cut_short_by_stop", lambda *a: False)
    monkeypatch.setattr(daemon.release_drain, "settle", lambda *a, **k: None)
    monkeypatch.setattr(work_kind, "_cgroup_preexec", lambda: None)
    assert work_kind.run_task("J1") == "delivered"
    return broker, seen


KEPT = {"cap_cents": 1000, "budget_cents": 5000, "month_cents_used": 0}


@pytest.mark.parametrize("stamp", [{}, {"limits": "proceed"}])
def test_every_task_ends_with_its_limits_on_its_row_and_only_a_stamped_one_is_lifted(
    tmp_path, monkeypatch, stamp
) -> None:
    broker, env = _run(tmp_path, monkeypatch, stamp, KEPT)
    assert env[limits_mod.FILE_ENV].endswith(task_measures.KEPT)
    assert (env.get(limits_mod.LIFT_ENV) == limits_mod.LIFT) is bool(stamp)
    (sent,) = broker.sent
    assert sent == {"action": "task_measures_record", "work_kind": "drafting", "task_id": "J1", "limits": KEPT}


def test_a_task_that_read_pages_from_the_store_reports_them(tmp_path, monkeypatch) -> None:
    jd = tmp_path / "J3"
    jd.mkdir()
    page_store_mod.record(jd / page_store_mod.RECORD, "drafting", True, 7, 5)
    assert task_measures.measured(jd) == ({"pages": 12}, {})


def test_a_task_that_kept_nothing_sends_nothing(tmp_path, monkeypatch) -> None:
    broker, _env = _run(tmp_path, monkeypatch, {}, None)
    assert broker.sent == []


def test_a_broker_that_cannot_be_reached_never_breaks_the_ending(tmp_path) -> None:
    class Down(_Broker):
        def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("socket gone")

    jd = tmp_path / "J2"
    jd.mkdir()
    (jd / task_measures.KEPT).write_text(json.dumps({"cap_cents": 1}))

    class D:
        WORK_KIND, broker = "demand", Down()

    assert task_measures.send(D(), "J2", jd) is None
