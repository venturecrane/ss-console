"""A drafting task's ledger row carries what the task really cost.

The 2026-11-06 answer key: a runner killed with -15 during a release wrote no
verdict, and the kind of work recorded the row failed at 0 cents while the task's usage
ledgers showed $2.22 and $7.07. The firm's allowance and SMD's cost read low.
Each test fails if the rule it defends is removed from ``drafting_work_kind.py``.
"""

from __future__ import annotations

import json

import pytest
from tasks import budget, requeue, resume
from jobs_testkit import PRICING
from test_drafting_work_kind import FakeClient, _work_kind, _submit

# One million Opus input tokens at 500 cents per million: $5.00.
ROW = {"model": "claude-opus-5", "in": 1_000_000, "out": 0, "stage": "draft"}

KILLED = """
import json, os, pathlib, signal, sys
jd = pathlib.Path(sys.argv[1])
(jd / 'data').mkdir(exist_ok=True)
(jd / 'data' / 'usage-ledger.jsonl').write_text(json.dumps(%s) + '\\n')
os.kill(os.getpid(), signal.SIGTERM)
""" % repr(ROW)

CRASHED = KILLED.replace("os.kill(os.getpid(), signal.SIGTERM)", "sys.exit(1)")

FAILED_AT_ZERO = KILLED.replace(
    "os.kill(os.getpid(), signal.SIGTERM)",
    'print(json.dumps([{"unit": "drafting", "outcome": "failed", "stage": "gate", "reason": "x", "dollars": 0}]))',
)

FAILED_ABOVE_LEDGER = KILLED.replace(
    "os.kill(os.getpid(), signal.SIGTERM)",
    'print(json.dumps([{"unit": "drafting", "outcome": "failed", "stage": "gate", "reason": "x", "dollars": 12.5}]))',
)


@pytest.fixture(autouse=True)
def _pricing(tmp_path, monkeypatch):
    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    monkeypatch.setenv(budget.PRICING_ENV, str(p))
    monkeypatch.setattr(resume, "STOP_FLAG_GRACE_SECONDS", 0.2)


def _last(client: FakeClient) -> tuple[str, dict]:
    _jid, state, fields = client.records[-1]
    return state, fields


def _killed_out_of_retries(tmp_path):
    """A killed runner, requeued until its retries are spent, then recorded."""
    work_kind, client = _work_kind(tmp_path, script=KILLED)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "requeued"
    work_kind._write_state(jid, infra_requeues=requeue.MAX_REQUEUES, retry_after=0)
    assert work_kind.tick() == "failed"
    return work_kind, client, jid


def test_a_runner_killed_without_a_verdict_records_its_ledger_spend(tmp_path):
    """MUTATION: record cents from the verdict alone and this reads 0."""
    work_kind, client, jid = _killed_out_of_retries(tmp_path)
    state, fields = _last(client)
    assert state == "failed" and fields["reason"].startswith("no_verdict: ")
    assert fields["cents"] == 500
    assert "Spend cents: 500." in work_kind._daemon_state(jid)["wake"]["task"]


def test_a_runner_killed_without_a_verdict_runs_again_instead_of_failing(tmp_path):
    """2026-11-04/05: two mediation briefs whose runner was killed with -15
    ended no_verdict, failed, for a person. A kill no stop explains says
    nothing about the request or the file: the task stays claimed, its ledger
    row gets a running note, and it runs again after the delay.
    MUTATION: drop ``_requeue_killed`` and the first tick records failed."""
    work_kind, client = _work_kind(tmp_path, script=KILLED)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "requeued"
    state, fields = _last(client)
    assert state == "running" and fields["reason"].startswith("retried after runner killed by a signal")
    assert fields["cents"] == 500
    st = work_kind._daemon_state(jid)
    assert st["state"] == "running" and st["claimed"] and st["infra_requeues"] == 1
    assert "wake" not in st  # nothing is said to anyone while it retries
    assert work_kind._in_progress() == [jid]


def test_a_killed_runner_waits_out_its_delay_before_the_next_try(tmp_path):
    """Review 2026-12-03: the back-off cleared the retry delay on "requeued",
    so every retry fired within seconds. MUTATION: clear retry_after on a
    requeue in ``back_off._run_backing_off`` and the next tick runs again."""
    work_kind, client = _work_kind(tmp_path, script=KILLED)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "requeued"
    assert float(work_kind._daemon_state(jid).get("retry_after") or 0) > work_kind.clock()
    assert work_kind._ready() == []
    for _ in range(3):
        work_kind.tick()
    assert work_kind._daemon_state(jid)["infra_requeues"] == 1


def test_a_runner_killed_after_every_retry_fails_naming_the_retries(tmp_path):
    work_kind, client, _jid = _killed_out_of_retries(tmp_path)
    reason = _last(client)[1]["reason"]
    assert reason.startswith("no_verdict: the runner exited -15 without a verdict")
    assert f"retried after runner killed by a signal at an unnamed stage, {requeue.MAX_REQUEUES} time(s)" in reason


def test_a_crash_with_a_positive_exit_is_never_retried(tmp_path):
    """A runner that exited by itself decided; only a signal is retried."""
    work_kind, client = _work_kind(tmp_path, script=CRASHED)
    _submit(work_kind, client)
    assert work_kind.tick() == "failed"


def test_a_crash_without_a_verdict_records_its_ledger_spend(tmp_path):
    work_kind, client = _work_kind(tmp_path, script=CRASHED)
    _submit(work_kind, client)
    assert work_kind.tick() == "failed"
    assert _last(client)[1]["cents"] == 500


def test_a_failed_verdict_reporting_zero_records_the_ledger_spend(tmp_path):
    """MUTATION: apply the ledger only when there is no verdict and this reads 0."""
    work_kind, client = _work_kind(tmp_path, script=FAILED_AT_ZERO)
    _submit(work_kind, client)
    assert work_kind.tick() == "failed"
    assert _last(client)[1]["cents"] == 500


def test_a_verdict_above_the_ledger_keeps_its_own_figure(tmp_path):
    """MUTATION: replace the verdict's figure with the ledger's and this reads 500."""
    work_kind, client = _work_kind(tmp_path, script=FAILED_ABOVE_LEDGER)
    _submit(work_kind, client)
    assert work_kind.tick() == "failed"
    assert _last(client)[1]["cents"] == 1250


def test_an_unreadable_price_table_keeps_the_reported_figure(tmp_path, monkeypatch):
    monkeypatch.setenv(budget.PRICING_ENV, str(tmp_path / "absent.json"))
    work_kind, client = _work_kind(tmp_path, script=FAILED_ABOVE_LEDGER)
    _submit(work_kind, client)
    assert work_kind.tick() == "failed"
    assert _last(client)[1]["cents"] == 1250


def test_config_missing_on_a_task_that_already_spent_records_that_spend(tmp_path):
    """A resumed task whose inputs went missing keeps the spend of its earlier
    attempt. MUTATION: record 0 there and this reads 0."""
    work_kind, client = _work_kind(tmp_path, inputs=False)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "deferred"
    data = work_kind.task_dir(jid) / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "usage-ledger.jsonl").write_text(json.dumps(ROW) + "\n")
    work_kind._write_state(jid, retry_after=0)
    assert work_kind.tick() == "failed"
    state, fields = _last(client)
    assert state == "failed" and fields["reason"].startswith("config_missing: ")
    assert fields["cents"] == 500
    assert "Spend cents: 500." in work_kind._daemon_state(jid)["wake"]["task"]
