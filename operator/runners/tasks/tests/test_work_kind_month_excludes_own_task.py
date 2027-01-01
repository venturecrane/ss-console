"""A resumed task is counted once against the month, in every kind of work.

Each kind of work stamps ``month_cents_used`` into the task before its child runs, and
the child adds its OWN spend (its usage ledgers) to it before every paid call
(``limits.Limits``). A failed task already recorded its spend at the broker, so
a resume whose month read included that row counted the task twice: a wrong
budget refusal (never an overspend). Litigation, negotiation and records
sent no task id to exclude (the 2026-11-10 kinds of work review, finding M2);
demand, drafting and the chronology always did.

Each case runs a kind's REAL class against its REAL broker verbs and ledger
(``workspace_broker``): task A spends and fails, a second task B records its own
spend, A is resumed, and its child writes down the month figure it was handed.
The arithmetic is proved both ways: month + own equals the true total (no
double count) and is never below it (no under count), and the monthly limit
still binds at the true total.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

import pytest
from tasks import budget, resume, spend
from tasks.limits import BUDGET_SETTING, LimitHold, Limits
from jobs_testkit import PRICING

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

# One million Opus input tokens at 500 cents per million: $5.00.
ROW = {"model": "claude-opus-5", "in": 1_000_000, "out": 0, "stage": "read"}
OWN = 500

CHILD = """
import json, pathlib, sys
jd = pathlib.Path(sys.argv[1])
(jd / 'data').mkdir(exist_ok=True)
job = json.loads((jd / 'job.json').read_text())
with (jd / 'month-seen.txt').open('a') as fh:
    fh.write(str(job['month_cents_used']) + '\\n')
ledger = jd / 'data' / 'usage-ledger.jsonl'
if not ledger.exists():
    ledger.write_text(json.dumps(%s) + '\\n')
v = {"verdict": "failed", "stage": "report", "reason": "gate_refused: a test failure", "cents": %d}
(jd / 'verdict.json').write_text(json.dumps(v))
print(json.dumps(v))
""" % (repr(ROW), OWN)


@pytest.fixture(autouse=True)
def _pricing(tmp_path, monkeypatch):
    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    monkeypatch.setenv(budget.PRICING_ENV, str(p))
    monkeypatch.setattr(resume, "STOP_FLAG_GRACE_SECONDS", 0.2)


class RootClient:
    """The daemon's broker socket, as root, onto the real verbs."""

    def __init__(self, prefix: str, verbs: Any) -> None:
        self.prefix, self.verbs = prefix, verbs

    def _request(self, req: dict) -> dict:
        a = req["action"]
        if a.startswith(self.prefix):
            return self.verbs.handle(a, {k: v for k, v in req.items() if k != "action"}, 0)
        if a.startswith("delivery_") or a.startswith("job_note"):
            return {"ok": True, "replies": []}
        raise AssertionError(f"unexpected verb {a}")


def _common(tmp_path: Path) -> dict[str, Any]:
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    p = tmp_path / "runner.py"
    p.write_text(CHILD)
    return {
        "run_dir": run_dir,
        "runner_cmd": [sys.executable, str(p)],
        "customer_slug": "example",
        "sticky_db": str(tmp_path / "sticky.db"),
        "cgroup_root": tmp_path / "cg",
        "child_uid": None,
        "clock": lambda: 1_000_000.0,
    }


def _litigation(tmp_path: Path, monkeypatch: Any) -> tuple[Any, Any, Callable[[int], str]]:
    from litigation_testkit import make_inputs
    from tasks.litigation_work_kind import LitigationBroker, LitigationWorkKind
    from workspace_broker.litigation_ledger import LitigationLedger
    from workspace_broker.litigation_verbs import LitigationVerbs

    q = tmp_path / "run" / "litigation-queue"
    ledger = LitigationLedger(str(tmp_path / "audit.db"), q)
    y = tmp_path / "customer.yaml"
    y.write_text("{}\n")
    firm = tmp_path / "broker-firm.yaml"
    firm.write_text("monthly_budget_usd: 750\nper_job_cap_usd: 500\n")
    verbs = LitigationVerbs(ledger, customer_yaml=str(y), audit_append=lambda row: "id", firm_config_path=str(firm))
    work_kind = LitigationWorkKind(
        **_common(tmp_path),
        broker=LitigationBroker(RootClient("litigation_", verbs)),
        queue_dir=q,
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
        state_dir=str(tmp_path / "state"),
    )

    def submit(n: int) -> str:
        return ledger.submit(
            {
                "trigger": "request",
                "requester": "admin@firm.example",
                "message_ref": f"<list-{n}@firm.example>",
                "request_text": "status list please",
                "scope": {"paralegal_staff_ids": [f"11111111-2222-3333-4444-55555555555{n}"]},
                "file_to_matter_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                "file_to_matter_number": "OPS-OPERATOR-LIBRARY",
                "folder_name": "Litigation Status",
            }
        )

    return work_kind, verbs, submit


def _negotiation(tmp_path: Path, monkeypatch: Any) -> tuple[Any, Any, Callable[[int], str]]:
    from tasks.negotiation_work_kind import NegotiationBroker, NegotiationWorkKind
    from workspace_broker.negotiation_ledger import NegotiationLedger
    from workspace_broker.negotiation_verbs import NegotiationVerbs

    q = tmp_path / "run" / "negotiation-queue"
    ledger = NegotiationLedger(str(tmp_path / "audit.db"), q)
    verbs = NegotiationVerbs(ledger, customer_yaml=str(tmp_path / "customer.yaml"), audit_append=lambda row: "id")
    work_kind = NegotiationWorkKind(
        **_common(tmp_path),
        broker=NegotiationBroker(RootClient("negotiation_", verbs)),
        queue_dir=q,
        state_dir=str(tmp_path / "state"),
    )

    def submit(n: int) -> str:
        return ledger.submit(
            {
                "trigger": "scheduled",
                "requester": "admin@firm.example",
                "message_ref": f"scheduled:2026-10-1{n}T08",
                "request_text": "negotiation watch",
                "matter_statuses": ["Open"],
                "negotiation_design": "",
                "firm_words": ["example"],
                "seed_saved_before": "",
                "per_job_cap_usd": 8,
                "monthly_budget_usd": 25,
            }
        )

    return work_kind, verbs, submit


WORK_KINDS = {"litigation": _litigation, "negotiation": _negotiation}


def _fail_with_spend(work_kind: Any, verbs: Any, submit: Callable[[int], str], n: int) -> str:
    jid = submit(n)
    assert work_kind.tick() == "failed", work_kind._daemon_state(jid)
    return jid


@pytest.mark.parametrize("work_kind_name", sorted(WORK_KINDS))
def test_a_resumed_task_is_metered_against_the_month_once(tmp_path, monkeypatch, work_kind_name):
    """MUTATION: drop the task id from the kind's month read and the resumed
    child is handed both tasks' spend, so month + own reads 1500 for a true 1000."""
    work_kind, verbs, submit = WORK_KINDS[work_kind_name](tmp_path, monkeypatch)
    a = _fail_with_spend(work_kind, verbs, submit, 1)
    b = _fail_with_spend(work_kind, verbs, submit, 2)
    # Both tasks' spend is at the broker: A's and the other task B's.
    true_total = verbs.month_cents("")[1]
    assert true_total == 2 * OWN
    assert verbs.handle(f"{work_kind_name}_task_resume", {"task_id": a, "reason": "fixed the gate"}, 0)["ok"]
    assert work_kind.tick() == "failed"
    seen = [int(x) for x in (work_kind.task_dir(a) / "month-seen.txt").read_text().split()]
    own = spend.priced_cents(work_kind.task_dir(a), work_kind.WORK_KIND)
    assert own == OWN
    # Run 1 saw nothing spent yet; the resume sees every task's spend but its own.
    assert seen[0] == 0
    assert seen[1] == true_total - OWN == verbs.month_cents(a)[1]
    assert seen[1] + own == true_total, "a resumed job's own spend was counted twice"
    # The limit still binds at the true total: no path under-counts.
    at_limit = Limits(
        cap_usd=100.0,
        monthly_budget_usd=true_total / 100.0,
        usd_per_scanned_page=0.0,
        usd_per_audit_claim=0.0,
        month_cents_used=seen[1],
    )
    with pytest.raises(LimitHold) as held:
        at_limit.check_each_call(own / 100.0, "read")
    assert held.value.setting == BUDGET_SETTING
    under = Limits(
        cap_usd=100.0,
        monthly_budget_usd=(true_total + 1) / 100.0,
        usd_per_scanned_page=0.0,
        usd_per_audit_claim=0.0,
        month_cents_used=seen[1],
    )
    under.check_each_call(own / 100.0, "read")
    assert b != a
