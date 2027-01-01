"""SMD's decision on a chronology held at the cycle page allowance (2026-10-28).

The hold pages SMD with the figures and the two commands; ``approve`` resumes
the task with an approved overage through the broker's resume; ``decline`` ends
it and tells SMD the requester has not been told (the chronology skill has no
authored wording for a stopped chronology, so no wake is written). Every other
hold pages exactly as it did.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import test_proof_daemon as pd
import test_upload_daemon as ud
from tasks.medchron import allowance

TASK = "01A"
HOLD = (
    "chronology_package_page_allowance_per_month: the matter's file is 4,210 pages and 3,000 pages "
    "remain in the cycle ending Nov 14's allowance; the package was not started"
)
FIG = {"pages": 4210, "remaining": 3000, "over": 1210, "projected_cents": 1834}  # under the test task's 25 USD cap


class _Broker(ud.FakeBroker):
    """Also answers the root resume verb, as the real broker would."""

    def __init__(self) -> None:
        super().__init__()
        self.resumes: list[dict] = []
        self.refuse_resume = False
        #: Set to the kind's queue to write the resume marker there, as the real broker does
        #: (``workspace_broker/medchron_verbs.py``, ``.resume-<task>.json``).
        self.queue_dir: Path | None = None

    def _request(self, req):
        if req["action"] == "medchron_task_resume":
            if self.refuse_resume:
                raise ValueError("refused for the test")
            self.resumes.append(req)
            if self.queue_dir is not None:
                payload = {k: v for k, v in req.items() if k != "action"}
                (self.queue_dir / f".resume-{req['task_id']}.json").write_text(json.dumps(payload, sort_keys=True))
            return {"ok": True, "queued": True}
        return super()._request(req)


def _held(tmp_path: Path, *outcomes: dict):
    """A task the daemon ran to an allowance hold, through the real settle."""
    outs = outcomes or (pd._unit(outcome="held", reason=HOLD, stage="vision", allowance=FIG),)
    d, broker = ud._daemon(tmp_path, pd._runner(*outs))
    real = _Broker()
    real.rows, real.records, real.proof_requests = broker.rows, broker.records, broker.proof_requests
    d.broker = real
    real.rows[TASK] = {"state": "submitted"}
    (d.queue / f"{TASK}.json").write_text(json.dumps(ud._envelope(TASK)))
    state = d.tick()
    real.rows[TASK].update(reason=real.records[-1][2].get("reason"))
    # The real runner also writes its verdict as a file (verdict.py); the
    # fake one only prints it.
    (d.task_dir(TASK) / "verdict.json").write_text(json.dumps(list(outs)))
    return d, real, state


def _alerts(broker) -> list[dict]:
    return [r for r in broker.proof_requests if r["action"] == "delivery_proof_alert"]


# ---- the page ----------------------------------------------------------------
def test_the_allowance_hold_pages_smd_with_the_figures_and_both_commands(tmp_path):
    d, broker, state = _held(tmp_path)
    assert state == "held"
    (a,) = _alerts(broker)
    assert a["code"] == "limit_held"
    detail = a["detail"]
    assert detail == (
        "allowance hold: matter 2026-PI-102; the task reads 4,210 pages, 3,000 remain, over by 1,210; "
        "projected_cents 1,834. Approve: python -m tasks.medchron.allowance approve 01A --by NAME | "
        "Decline: python -m tasks.medchron.allowance decline 01A --by NAME"
    )
    # Nothing a client reads: no name, no DOB, no dollar text, and within the
    # broker's 300-character detail even for a real 26-character task id.
    assert "Example" not in detail and "1980" not in detail and "$" not in detail and "USD" not in detail
    assert len(allowance.alert_detail("0" * 26, "2026-PI-102", {**FIG, "pages": 99_999})) <= 300
    # No wake: a held chronology sends the firm nothing.
    st = d._daemon_state(TASK)
    assert "wake" not in st
    assert st["allowance_hold"] == {**FIG, "attempt": 1}
    # The ledger's reason stays the dollar-free hold sentence.
    assert broker.records[-1][2]["reason"] == HOLD


def test_a_non_allowance_hold_pages_exactly_as_it_did(tmp_path):
    reason = "per_job_cap_usd: the run's spend reached the task's cost cap during vision; the run stopped"
    d, broker, _state = _held(tmp_path, pd._unit(outcome="held", reason=reason, stage="vision"))
    (a,) = _alerts(broker)
    assert a["code"] == "limit_held" and a["detail"] == reason
    assert "allowance_hold" not in d._daemon_state(TASK)
    with pytest.raises(allowance.Refused, match="not held on the page allowance"):
        allowance.plan_approve(d, TASK, by="Scott", pages=10)
    with pytest.raises(allowance.Refused, match="not held on the page allowance"):
        allowance.plan_decline(d, TASK, by="Scott")


# ---- approve -----------------------------------------------------------------
def test_approve_resumes_through_the_broker_with_the_overrun_by_default(tmp_path):
    d, broker, _ = _held(tmp_path)
    p = allowance.plan_approve(d, TASK, by="Scott", pages=None)
    allowance.apply_approve(d, p)
    (req,) = broker.resumes
    assert req["allowance_approved_pages"] == 1210 and req["allowance_approved_by"] == "Scott"
    assert req["redo"] == [] and req["reason"].startswith("allowance overage approved by SMD: 1,210 pages")
    assert allowance.approved_pages(d.task_dir(TASK)) == 1210
    assert d._daemon_state(TASK)["allowance_decision"]["decision"] == "approved"


def test_approve_takes_an_explicit_page_count(tmp_path):
    d, broker, _ = _held(tmp_path)
    allowance.apply_approve(d, allowance.plan_approve(d, TASK, by="Scott", pages=2000))
    assert broker.resumes[0]["allowance_approved_pages"] == 2000
    assert allowance.approved_pages(d.task_dir(TASK)) == 2000


def test_approve_refuses_twice_on_the_same_hold(tmp_path):
    d, _broker, _ = _held(tmp_path)
    allowance.apply_approve(d, allowance.plan_approve(d, TASK, by="Scott", pages=None))
    # The marker the real broker writes is in the queue now, and the decision
    # is recorded: either alone refuses a second approval.
    (d.queue / f".resume-{TASK}.json").write_text("{}")
    with pytest.raises(allowance.Refused, match="already queued"):
        allowance.plan_approve(d, TASK, by="Scott", pages=None)
    (d.queue / f".resume-{TASK}.json").unlink()
    with pytest.raises(allowance.Refused, match="already has a decision"):
        allowance.plan_approve(d, TASK, by="Scott", pages=None)


def test_approve_refuses_a_running_task(tmp_path):
    d, _broker, _ = _held(tmp_path)
    d._write_state(TASK, state="running")
    with pytest.raises(allowance.Refused, match="does not hold"):
        allowance.plan_approve(d, TASK, by="Scott", pages=None)


def test_approve_refuses_without_a_name_or_a_positive_count(tmp_path):
    d, _broker, _ = _held(tmp_path)
    with pytest.raises(allowance.Refused, match="--by"):
        allowance.plan_approve(d, TASK, by="  ", pages=None)
    with pytest.raises(allowance.Refused, match="--pages"):
        allowance.plan_approve(d, TASK, by="Scott", pages=0)


def test_a_refused_resume_takes_the_approval_back_out(tmp_path):
    d, broker, _ = _held(tmp_path)
    broker.refuse_resume = True
    with pytest.raises(allowance.Refused, match="taken back out"):
        allowance.apply_approve(d, allowance.plan_approve(d, TASK, by="Scott", pages=None))
    assert allowance.approved_pages(d.task_dir(TASK)) == 0
    assert "allowance_decision" not in d._daemon_state(TASK)


# ---- a request queued on a spent allowance (2026-12-05) -------------------------
SPENT_HOLD = (
    "chronology_package_page_allowance_per_month: the matter's file is 900 pages and 0 pages "
    "remain in the cycle ending Dec 14's allowance; the package was not started"
)
SPENT_FIG = {"pages": 900, "remaining": 0, "over": 900, "projected_cents": 1900}


def _spent(tmp_path: Path):
    return _held(tmp_path, pd._unit(outcome="held", reason=SPENT_HOLD, stage="vision", allowance=SPENT_FIG))


def test_approve_on_a_spent_allowance_releases_the_whole_read(tmp_path):
    d, broker, state = _spent(tmp_path)
    assert state == "held"
    allowance.apply_approve(d, allowance.plan_approve(d, TASK, by="Scott", pages=None))
    (req,) = broker.resumes
    assert req["allowance_approved_pages"] == 900
    assert allowance.approved_pages(d.task_dir(TASK)) == 900


def test_an_approval_the_monthly_budget_cannot_pay_for_is_refused_until_the_budget_is_raised(tmp_path):
    """Approved anyway, the task would hold on monthly_budget_usd, which nothing
    can release (2026-12-05). So the approval is refused and the task stays in
    the page-allowance hold; with the budget raised the same approval goes."""
    import yaml

    d, broker, _ = _spent(tmp_path)
    broker.month["cents_used"] = 49_000  # 490 of the synthetic firm's 500 USD; reading costs 19
    with pytest.raises(allowance.Refused, match="Raise monthly_budget_usd"):
        allowance.plan_approve(d, TASK, by="Scott", pages=None)
    assert broker.resumes == [] and allowance.approved_pages(d.task_dir(TASK)) == 0
    assert broker.rows[TASK]["reason"] == SPENT_HOLD and d._daemon_state(TASK)["state"] == "held"
    firm = Path(d.firm_config)
    cfg = yaml.safe_load(firm.read_text(encoding="utf-8"))
    cfg["budget"]["monthly_budget_usd"] = 600.0
    firm.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    allowance.apply_approve(d, allowance.plan_approve(d, TASK, by="Scott", pages=None))
    assert broker.resumes[0]["allowance_approved_pages"] == 900


# ---- a hold on a dollar limit (2026-12-06) -----------------------------------------
BUDGET_HOLD = (
    "monthly_budget_usd: this run's projected cost added to the month's spend to date would exceed "
    "the monthly cost budget; the package was not started before compose"
)
# The synthetic firm's 500 USD budget, the test task's own 25 USD cap; it spent 5, its next step projects 10.
COST = {"projected_cents": 1000, "spent_cents": 500, "budget_cents": 50000, "cap_cents": 2500}


def _budget_held(tmp_path: Path, month_cents_of_others: int):
    d, broker, state = _held(tmp_path, pd._unit(outcome="held", reason=BUDGET_HOLD, stage="compose", cost=COST))
    broker.month["cents_used"] = month_cents_of_others
    return d, broker, state


def test_resume_limit_resumes_a_dollar_hold_once_the_raised_limit_fits(tmp_path):
    d, broker, state = _budget_held(tmp_path, 40_000)  # 400 + 5 spent + 10 next = 415 of 500
    assert state == "held"
    allowance.apply_resume_limit(d, allowance.plan_resume_limit(d, TASK, by="Scott"))
    (req,) = broker.resumes
    assert req["limit_raised_by"] == "Scott" and req["redo"] == []


def test_resume_limit_refuses_while_the_held_step_still_does_not_fit(tmp_path):
    d, broker, _ = _budget_held(tmp_path, 49_000)  # 490 + 5 + 10 = 505 of 500
    with pytest.raises(allowance.Refused, match="Raise monthly_budget_usd"):
        allowance.plan_resume_limit(d, TASK, by="Scott")
    assert broker.resumes == []
    with pytest.raises(allowance.Refused, match="not held on a dollar limit"):
        allowance.plan_resume_limit(_spent(tmp_path / "other")[0], TASK, by="Scott")


@pytest.mark.parametrize("decide", ["approve", "resume-limit"])
def test_a_held_chronology_runs_again_once_smd_decides(tmp_path, decide):
    """The live path past a hold (2026-12-13): the hold ended the attempt (``held`` with
    ``finished_at``), which the claim refuses as an ended task. SMD's approve, or resume-limit
    once the limit is raised, goes through the broker's resume marker, whose re-queue clears
    ``finished_at``: the same task is claimed again, not set aside."""
    from tasks import resume as resume_mod, smd_stop

    if decide == "approve":
        d, broker, state = _held(tmp_path)
    else:
        d, broker, state = _budget_held(tmp_path, 40_000)
    assert state == "held"
    st = d._daemon_state(TASK)
    assert st["state"] == "held" and st.get("finished_at") is not None, "the hold ended the attempt"
    broker.queue_dir = d.queue
    if decide == "approve":
        allowance.apply_approve(d, allowance.plan_approve(d, TASK, by="Scott", pages=None))
    else:
        allowance.apply_resume_limit(d, allowance.plan_resume_limit(d, TASK, by="Scott"))
    assert resume_mod.take_requests(d) == [TASK]
    assert d.claim_next() == TASK
    assert not (d.queue / smd_stop.ENDED_DIR / f"{TASK}.json").exists()
    assert d._daemon_state(TASK)["claimed"] is True


def test_a_refusal_names_the_one_limit_that_binds(tmp_path):
    """A budget hold is lifted by the budget alone; a cap hold on a task whose own
    cap_usd (a redo's) is below the firm's is lifted only by that cap_usd, since
    the envelope can only lower the firm's cap. Before, every refusal said
    "raise <setting> in medchron-firm.yaml (or the task's own cap_usd)": wrong
    for a budget hold, and for this task raising per_job_cap_usd does nothing."""
    d, _broker, _ = _budget_held(tmp_path, 49_000)
    with pytest.raises(allowance.Refused) as budget:
        allowance.plan_resume_limit(d, TASK, by="Scott")
    assert "monthly_budget_usd in the firm's medchron-firm.yaml" in str(budget.value)
    assert "cap_usd" not in str(budget.value)
    cap_hold = "per_job_cap_usd: the run's spend reached the task's cost cap during compose; the run stopped"
    spent_all = {"projected_cents": 0, "spent_cents": 2500, "budget_cents": 50000, "cap_cents": 2500}
    d2, _b, _ = _held(tmp_path / "cap", pd._unit(outcome="held", reason=cap_hold, stage="compose", cost=spent_all))
    with pytest.raises(allowance.Refused) as cap:
        allowance.plan_resume_limit(d2, TASK, by="Scott")
    assert "per_job_cap_usd" in str(cap.value) and "the task's own cap_usd (in its envelope.json" in str(cap.value)
    assert "Raise per_job_cap_usd in" not in str(cap.value)


def test_decline_on_a_spent_allowance_ends_the_task_with_nothing_charged(tmp_path):
    d, broker, _ = _spent(tmp_path)
    allowance.apply_decline(d, allowance.plan_decline(d, TASK, by="Scott"))
    task, state, fields = broker.records[-1]
    assert (task, state, fields["pages"]) == (TASK, "failed", 0)


# ---- decline -----------------------------------------------------------------
def test_decline_ends_the_task_tells_smd_and_writes_no_wake(tmp_path):
    d, broker, _ = _held(tmp_path)
    allowance.apply_decline(d, allowance.plan_decline(d, TASK, by="Scott"))
    task, state, fields = broker.records[-1]
    assert (task, state) == (TASK, "failed")
    assert fields["reason"].startswith("chronology_package_page_allowance_per_month: declined by SMD")
    assert "has not been told" in fields["reason"]
    # The held unit read nothing it is charged for.
    assert fields["pages"] == 0
    st = d._daemon_state(TASK)
    assert st["state"] == "failed" and "wake" not in st
    last = _alerts(broker)[-1]
    assert last["code"] == "limit_held" and "DECLINED by Scott" in last["detail"]
    assert "NOT been told" in last["detail"]
    # Nothing can approve it afterwards.
    broker.rows[TASK].update(reason=fields["reason"])
    with pytest.raises(allowance.Refused):
        allowance.plan_approve(d, TASK, by="Scott", pages=None)


def test_decline_keeps_the_pages_of_a_unit_that_finished(tmp_path):
    done = pd._unit(unit="alpha", outcome="delivered")
    held = pd._unit(unit="beta", outcome="held", reason=HOLD, stage="map", allowance=FIG)
    d, broker, state = _held(tmp_path, done, held)
    assert state == "held"
    allowance.apply_decline(d, allowance.plan_decline(d, TASK, by="Scott"))
    assert broker.records[-1][2]["pages"] == done["pages"]


def test_the_decline_reason_classifies_as_a_limit_hold_for_smd():
    from tasks.proof import holds

    assert holds.classify("medchron", allowance.DECLINED_REASON) == (holds.SMD_FINISHING, "limit_held")


# ---- the task's metering: a shared file counts once ----------------------------
def test_a_joint_task_records_its_shared_file_once(tmp_path):
    """Two clients' chronologies built from one 2,048-page file read 2,048
    pages. Each unit reports the task's whole read and the task's whole spend
    (driver.Budget reads every unit's ledger), so the task's figures are the
    largest any unit saw, never the sum. FALSIFIER: the summing ``_report``
    recorded 4,096 pages and the first unit's spend twice."""
    alpha = pd._unit(unit="alpha", outcome="delivered", pages=2048, dollars=40.0, proof=pd.PROOF)
    beta = pd._unit(unit="beta", outcome="delivered", pages=2048, dollars=75.5, proof=pd.PROOF)
    d, broker = ud._daemon(tmp_path, pd._runner(alpha, beta))
    broker.rows[TASK] = {"state": "submitted"}
    (d.queue / f"{TASK}.json").write_text(json.dumps(ud._envelope(TASK)))
    assert d.tick() == "delivered"
    fields = broker.records[-1][2]
    assert (fields["pages"], fields["cents"]) == (2048, 7550)


def test_the_deliver_skill_reads_the_joint_folder_line_and_names_every_client():
    """The seat reads SKILL.md at turn time: DELIVER must know the joint line
    the daemon writes and must say to name every client's chronology."""
    skill = Path(__file__).resolve().parents[3] / "skills" / "medical-chronology-maintainer" / "SKILL.md"
    deliver = " ".join(skill.read_text(encoding="utf-8").split("## DELIVER", 1)[1].split("## ANSWER", 1)[0].split())
    assert "`Delivered folder ids (one chronology per client, <n> clients):`" in deliver
    assert "never name one client of a joint delivery alone" in deliver
    assert "never add, split or repeat a count per client" in deliver


# ---- credit (2026-10-29): SMD waives pages; a person's act, never the runner's --


class _CreditBroker(ud.FakeBroker):
    def __init__(self) -> None:
        super().__init__()
        self.credits: list[dict] = []
        self.refuse_credit = False

    def _request(self, req):
        if req["action"] == "medchron_allowance_credit":
            if self.refuse_credit:
                raise ValueError("refused for the test")
            self.credits.append(req)
            return {"ok": True, "credit": {"id": "C1"}, "allowance": {"used": 1, "remaining": 2}}
        return super()._request(req)


def _credit_daemon(tmp_path: Path):
    d, _ = ud._daemon(tmp_path)
    b = _CreditBroker()
    b.rows[TASK] = {"state": "running"}
    d.broker = b
    return d, b


@pytest.mark.parametrize(
    ("kw", "says"),
    [
        ({"pages": 0, "by": "S", "why": "w", "task_id": None}, "--pages"),
        ({"pages": -1, "by": "S", "why": "w", "task_id": None}, "--pages"),
        ({"pages": True, "by": "S", "why": "w", "task_id": None}, "--pages"),
        ({"pages": 856, "by": " ", "why": "w", "task_id": None}, "--by"),
        ({"pages": 856, "by": "S", "why": " ", "task_id": None}, "--why"),
        ({"pages": 856, "by": "S", "why": "w", "task_id": "NOPE"}, "no chronology task NOPE"),
    ],
)
def test_credit_refusals_send_nothing(tmp_path, kw, says):
    d, b = _credit_daemon(tmp_path)
    with pytest.raises(allowance.Refused, match=says):
        allowance.plan_credit(d, **kw)
    assert b.credits == []


def test_credit_plan_then_apply_sends_the_root_verb(tmp_path):
    d, b = _credit_daemon(tmp_path)
    p = allowance.plan_credit(d, pages=856, by=" Scott ", why=" SMD's miss ", task_id=TASK)
    assert p["request"] == {
        "action": "medchron_allowance_credit",
        "pages": 856,
        "by": "Scott",
        "why": "SMD's miss",
        "task_id": TASK,
    }
    assert b.credits == []  # planning (the dry run) writes nothing
    assert allowance.apply_credit(d, p)["credit"]["id"] == "C1"
    assert b.credits == [p["request"]]


def test_credit_without_a_task_carries_no_task_id(tmp_path):
    d, _b = _credit_daemon(tmp_path)
    assert "task_id" not in allowance.plan_credit(d, pages=5, by="S", why="w", task_id=None)["request"]


def test_a_refused_credit_is_reported_as_refused(tmp_path):
    d, b = _credit_daemon(tmp_path)
    b.refuse_credit = True
    p = allowance.plan_credit(d, pages=5, by="S", why="w", task_id=None)
    with pytest.raises(allowance.Refused, match="nothing was credited"):
        allowance.apply_credit(d, p)


def test_the_cli_dry_run_sends_nothing_and_refuses_with_exit_2(tmp_path, monkeypatch, capsys):
    from tasks.medchron import work_kind as kind_mod

    d, b = _credit_daemon(tmp_path)
    monkeypatch.setattr(kind_mod, "build", lambda: d)
    argv = ["credit", "--pages", "856", "--by", "Scott", "--why", "SMD's miss", "--job", TASK]
    assert allowance.main([*argv, "--dry-run"]) == 0 and b.credits == []
    assert json.loads(capsys.readouterr().out)["dry_run"] is True
    assert allowance.main(["credit", "--pages", "0", "--by", "Scott", "--why", "w"]) == 2
    assert allowance.main(argv) == 0
    assert len(b.credits) == 1


def test_the_delivery_wake_nets_the_tasks_credit_out_of_consumed(tmp_path):
    d, broker = ud._daemon(tmp_path, pd._runner(pd._unit(folder_id="fold-a", proof=pd.PROOF)))
    broker.month["job_pages_credited"] = 2
    broker.rows[TASK] = {"state": "submitted"}
    (d.queue / f"{TASK}.json").write_text(json.dumps(ud._envelope(TASK)))
    assert d.tick() == "delivered"
    pages = int(broker.records[-1][2]["pages"])
    task = d._daemon_state(TASK)["wake"]["task"]
    want = f"Pages not charged against the allowance (SMD's correction): 2. Consumed: {max(0, pages - 2)} pages."
    assert want in task


def test_no_credit_no_line_and_the_runner_writes_no_credit(tmp_path):
    d, broker = ud._daemon(tmp_path, pd._runner(pd._unit(folder_id="fold-a", proof=pd.PROOF)))
    broker.rows[TASK] = {"state": "submitted"}
    (d.queue / f"{TASK}.json").write_text(json.dumps(ud._envelope(TASK)))
    assert d.tick() == "delivered"
    assert "not charged against the allowance" not in d._daemon_state(TASK)["wake"]["task"]
    assert all(r["action"] != "medchron_allowance_credit" for r in broker.proof_requests)
