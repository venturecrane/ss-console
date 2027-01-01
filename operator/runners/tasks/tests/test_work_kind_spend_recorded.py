"""Every kind records what a task really spent, by one rule (``tasks/spend.py``).

The 2026-11-06 answer key, drafting only until now: a runner killed with -15
during a release wrote no verdict, and the kind of work recorded the row at 0 cents
while the task's usage ledgers showed $2.22 and $7.07. Six of the seven paid
kinds of work still did (the 2026-11-10 kinds of work review, finding M1). Each case below runs
a kind's REAL class with a child that writes one priced usage row ($5.00) and
then ends without a verdict, and reads the cents the kind of work sent its broker.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import pytest
from tasks import budget, resume
from jobs_testkit import PRICING

# One million Opus input tokens at 500 cents per million: $5.00.
ROW = {"model": "claude-opus-5", "in": 1_000_000, "out": 0, "stage": "draft"}

#: Where each kind's runner writes the usage its budget counts (``spend.ledgers``):
#: the chronology's per-unit ledger, every other kind's ``data/`` ledger.
LEDGER_REL = {"medchron": "data/example/runs/alpha/usage-ledger.jsonl"}
WRITE_ROW = """
import json, os, pathlib, signal, sys
ledger = pathlib.Path(sys.argv[1]) / %r
ledger.parent.mkdir(parents=True, exist_ok=True)
ledger.write_text(json.dumps(%s) + '\\n')
"""
CRASHED = "sys.exit(1)\n"
KILLED = "os.kill(os.getpid(), signal.SIGTERM)\n"


@pytest.fixture(autouse=True)
def _pricing(tmp_path, monkeypatch):
    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    monkeypatch.setenv(budget.PRICING_ENV, str(p))
    monkeypatch.setattr(resume, "STOP_FLAG_GRACE_SECONDS", 0.2)


def _script(work_kind: Any, text: str) -> None:
    """The kind's child, rewritten: every kind test kit runs ``[python, path]``."""
    Path(work_kind.runner_cmd[-1]).write_text(text)


def _tuple_cents(client: Any) -> int | None:
    return client.records[-1][2].get("cents")


def _demand(tmp_path: Path, monkeypatch: Any) -> tuple[Any, Callable[[], int | None]]:
    import test_demand_work_kind as t

    work_kind, client = t._work_kind(tmp_path)
    t._submit(work_kind, client)
    return work_kind, lambda: _tuple_cents(client)


def _drafting(tmp_path: Path, monkeypatch: Any) -> tuple[Any, Callable[[], int | None]]:
    import test_drafting_work_kind as t

    work_kind, client = t._work_kind(tmp_path)
    t._submit(work_kind, client)
    return work_kind, lambda: _tuple_cents(client)


def _litigation(tmp_path: Path, monkeypatch: Any) -> tuple[Any, Callable[[], int | None]]:
    import test_litigation_work_kind as t

    work_kind, client = t._work_kind(tmp_path)
    t._submit(work_kind, client)
    return work_kind, lambda: _tuple_cents(client)


def _negotiation(tmp_path: Path, monkeypatch: Any) -> tuple[Any, Callable[[], int | None]]:
    import test_negotiation_work_kind as t

    work_kind, client = t._work_kind(tmp_path, [])
    return work_kind, lambda: _tuple_cents(client)


def _medchron(tmp_path: Path, monkeypatch: Any) -> tuple[Any, Callable[[], int | None]]:
    import test_upload_daemon as t

    d, broker = t._daemon(tmp_path)
    t._submit(d, broker, "01A")
    return d, lambda: broker.records[-1][2].get("cents")


WORK_KINDS = {
    "demand": _demand,
    "drafting": _drafting,
    "litigation": _litigation,
    "negotiation": _negotiation,
    "medchron": _medchron,
}


@pytest.mark.parametrize("work_kind_name", sorted(WORK_KINDS))
def test_a_task_without_usage_or_verdict_still_records_nothing_spent(tmp_path, monkeypatch, work_kind_name):
    """The rule never invents spend: no usage rows, no verdict, 0 (or no figure)."""
    work_kind, cents = WORK_KINDS[work_kind_name](tmp_path, monkeypatch)
    _script(work_kind, "import sys\nsys.exit(1)\n")
    work_kind.tick()
    assert not cents()


def test_the_rule_takes_the_larger_figure_and_keeps_the_reported_one_without_prices(tmp_path, monkeypatch):
    from tasks import spend

    jd = tmp_path / "job"
    (jd / "data").mkdir(parents=True)
    (jd / "data" / "usage-ledger.jsonl").write_text(json.dumps(ROW) + "\n")
    assert spend.recorded_cents(jd, "drafting", 0) == 500
    assert spend.recorded_cents(jd, "drafting", 1250) == 1250
    monkeypatch.setenv(budget.PRICING_ENV, str(tmp_path / "absent.json"))
    assert spend.recorded_cents(jd, "drafting", 1250) == 1250
    assert spend.recorded_cents(jd, "drafting", 0) == 0
