"""A negotiation plan read whose work grows with the firm: bounded per try, kept between tries, and seen.

The incident (2026-12-14): the plan read listed every open matter, read tabs and fetched documents one call
after another, ran past the seat call's bound three tries in a row, started again from nothing each time, and
printed nothing anyone could read. Each test here was seen failing with its guard switched off. Made-up
matters, files and words only (``negotiation_ws_kit``); the sentinel below stands for a client's words.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from negotiation_ws_kit import M1, Seat, both, carrier_email, event

from records_contract import progress_lines as progress_vocab

from tasks import arrivals, retention, workspace_plan
from tasks.negotiation import plan_budget, plan_by_workspace as pbw, workspace_task as wj

SENTINEL = "ZEBRAQUILL"
OFFER = "We are authorized to offer $15,000 to resolve all claims."


def _mid(n: int) -> str:
    return f"{n:08d}-1111-4111-8111-111111111111"


def _firm(tmp_path, monkeypatch, matters: int = 6) -> Seat:
    """``matters`` matters the watch has seen, each with one new offer email; titles carry the sentinel."""
    seat = Seat(tmp_path, monkeypatch)
    for n in range(1, matters + 1):
        mid = _mid(n)
        seat.sb.matter(mid=mid, number=f"97{n:04d}", title=f"{SENTINEL} v. Example {n}")
        seat.sb.add_file(f"i{n}", "Intake", b"intake", "2026-09-01T00:00:00Z", mid=mid, ext=".pdf")
        arrivals.commit("negotiation", mid, seat.sb.list_files(mid), data=seat.state)
        body = f"{OFFER} {SENTINEL} {n}"
        seat.sb.add_file(
            f"f{n}", f"Offer {SENTINEL} {n}", carrier_email(body, n), f"2026-10-{n:02d}T17:00:00Z", mid=mid
        )
    return seat


class Clock:
    """The read's clock, moved one second by each matter listed: a budget of N lets N listings through."""

    def __init__(self, seat: Seat, monkeypatch) -> None:
        self.now = 0.0
        self.listed: list[str] = []
        inner = seat.sb.list_files

        def listed(mid: str) -> list[dict[str, Any]]:
            self.now += 1.0
            self.listed.append(mid)
            return inner(mid)

        monkeypatch.setattr(seat.sb, "list_files", listed)
        monkeypatch.setattr(plan_budget, "CLOCK", lambda: self.now)


def _try(seat: Seat, task: str, budget: float | None, capsys) -> tuple[int, dict[str, Any], str]:
    code = workspace_plan.run(seat.work_kind, task, pbw.reader_for(budget, dry=False), by="workrunner")
    got = capsys.readouterr()
    return code, json.loads(got.out.strip().splitlines()[-1]), got.err


def test_a_plan_read_out_of_budget_mid_scan_resumes_on_the_next_try_and_finishes(tmp_path, monkeypatch, capsys):
    seat = _firm(tmp_path, monkeypatch)
    clock = Clock(seat, monkeypatch)
    task = seat.submit()
    seat.take(task)
    tries, kept = [], -1
    for _ in range(10):
        code, out, _err = _try(seat, task, 2.5, capsys)
        tries.append(code)
        if code == workspace_plan.DONE:
            break
        assert code == workspace_plan.RETRY and out["resume"] is True and out["retry"] is True
        assert out["kept"] > kept, "every try keeps more than the last"
        kept = out["kept"]
    assert tries[-1] == workspace_plan.DONE and len(tries) >= 3, tries
    # Each matter was listed once across all the tries: a try goes on from what the last one kept.
    assert sorted(clock.listed) == sorted(_mid(n) for n in range(1, 7))
    plan = out
    # The same plan a read with no budget makes, on a fresh seat of the same firm.
    other = _firm(tmp_path / "again", monkeypatch)
    job2 = other.submit()
    other.take(job2)
    code, fresh, _ = _try(other, job2, None, capsys)
    assert code == workspace_plan.DONE
    assert plan["planned"] == fresh["planned"] == [f"f{n}" for n in range(1, 7)]
    assert plan["seen"] == fresh["seen"]


def test_a_resumed_plan_is_entered_and_its_checkpoint_goes_with_the_delivery(tmp_path, monkeypatch, capsys):
    seat = _firm(tmp_path, monkeypatch, matters=2)
    Clock(seat, monkeypatch)
    task = seat.submit()
    seat.take(task)
    code, out, _ = _try(seat, task, 1.5, capsys)
    assert code == workspace_plan.RETRY and out["resume"]
    code, plan, _ = _try(seat, task, 1.5, capsys)
    assert code == workspace_plan.DONE, plan
    ck = seat.work_kind.task_dir(task) / plan_budget.CHECKPOINT
    assert ck.is_dir()
    rec = seat.record(
        task, plan, both(*(event([(f"f{n}", 0)], OFFER, "offer", 15000, f"2026-10-{n:02d}") for n in (1, 2)))
    )
    code, done = seat.enter(task, rec, capsys)
    assert code == 0, done
    assert seat.sb.tabs[_mid(1)][0]["rows"][0]["offer_amount"] == "15000"
    assert not ck.exists()


def test_the_writer_reads_fresh_what_its_same_run_check_rests_on(tmp_path, monkeypatch, capsys):
    """The writer reads the listings back from the checkpoint, but a planned matter's tab changed since the
    plan is read fresh: nothing written, it reads again."""
    seat = _firm(tmp_path, monkeypatch, matters=1)
    task = seat.submit()
    seat.take(task)
    code, plan, _ = _try(seat, task, None, capsys)
    assert code == workspace_plan.DONE
    seat.sb.tabs[_mid(1)][0]["rows"][3] = {"demand_amount": "50000", "demand_date": "2026-09-30"}
    rec = seat.record(task, plan, both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    code, out = seat.enter(task, rec, capsys)
    assert code == 5 and out.get("changed"), out


def test_the_checkpoint_is_removed_when_the_task_ends_or_is_given_back(tmp_path, monkeypatch, capsys):
    seat = _firm(tmp_path, monkeypatch, matters=1)
    task = seat.submit()
    seat.take(task)
    assert _try(seat, task, None, capsys)[0] == workspace_plan.DONE
    ck = seat.work_kind.task_dir(task) / plan_budget.CHECKPOINT
    assert ck.is_dir() and any(ck.glob("*/*.json"))
    wj.release(seat.work_kind, task, by="workrunner")
    assert not ck.exists()
    seat.take(task)
    assert _try(seat, task, None, capsys)[0] == workspace_plan.DONE and ck.is_dir()
    wj.end(seat.work_kind, task, by="workrunner", code="no_capacity")
    assert not ck.exists()


def test_a_stale_checkpoint_is_read_fresh(tmp_path, monkeypatch, capsys):
    seat = _firm(tmp_path, monkeypatch, matters=2)
    clock = Clock(seat, monkeypatch)
    task = seat.submit()
    seat.take(task)
    assert _try(seat, task, None, capsys)[0] == workspace_plan.DONE
    stamp = seat.work_kind.task_dir(task) / plan_budget.CHECKPOINT / "started"
    stamp.write_text(str(float(stamp.read_text()) - plan_budget.MAX_AGE_S - 1))
    clock.listed.clear()
    assert _try(seat, task, None, capsys)[0] == workspace_plan.DONE
    assert len(clock.listed) == 2  # listed again, not read back


def test_a_dry_read_and_a_waiting_task_keep_nothing(tmp_path, monkeypatch, capsys):
    seat = _firm(tmp_path, monkeypatch, matters=1)
    task = seat.submit()  # waiting: no task dir yet
    assert _try(seat, task, None, capsys)[0] == workspace_plan.DONE
    assert not seat.work_kind.task_dir(task).exists()
    seat.take(task)
    code = workspace_plan.run(seat.work_kind, task, pbw.reader_for(None, dry=True), by="workrunner", dry=True)
    capsys.readouterr()
    assert code == workspace_plan.DONE
    assert not (seat.work_kind.task_dir(task) / plan_budget.CHECKPOINT).exists()


def test_progress_lines_carry_counts_and_seconds_and_never_a_clients_words(tmp_path, monkeypatch, capsys):
    seat = _firm(tmp_path, monkeypatch, matters=3)
    Clock(seat, monkeypatch)
    task = seat.submit()
    seat.take(task)
    errs = []
    for _ in range(6):
        code, _out, err = _try(seat, task, 1.5, capsys)
        errs.append(err)
        if code == workspace_plan.DONE:
            break
    progress = [ln for err in errs for ln in err.splitlines() if ln.startswith("progress ")]
    phases = {ln.split()[1] for ln in progress}
    assert {"start", "listing", "spent", "listed", "docs", "done"} <= phases, phases
    assert all(progress_vocab.valid(ln) for ln in progress), progress
    assert all(SENTINEL not in ln and M1 not in ln for ln in progress)
    assert any(re.search(r" rl_s=[0-9]", ln) for ln in progress)


def test_a_rate_limit_cut_at_the_deadline_is_never_kept_as_knowing_nobody(tmp_path, monkeypatch, capsys):
    """The connector stopped a call in a step whose caller swallows errors (the other side's read): the step's
    empty answer is not kept, and the try ends for the budget, never planned on "nobody known"."""
    from smokeball_connector import client as sb_client

    seat = _firm(tmp_path, monkeypatch, matters=1)
    task = seat.submit()
    seat.take(task)
    inner = seat.sb.get

    def cut(path: str, **kw: Any) -> Any:
        if path.endswith("/roles"):
            sb_client.RATE_LIMITED["cut"] = sb_client.RATE_LIMITED.get("cut", 0) + 1
            raise RuntimeError("rate limit outlasts the deadline")
        return inner(path, **kw)

    monkeypatch.setattr(seat.sb, "get", cut)
    code, out, _ = _try(seat, task, 600, capsys)
    assert code == workspace_plan.RETRY and out["resume"], out
    monkeypatch.setattr(seat.sb, "get", inner)
    code, plan, _ = _try(seat, task, 600, capsys)
    assert code == workspace_plan.DONE
    assert plan["matters"][0]["known"] == {
        "other_parties": ["Sample Mutual"],
        "claim_numbers": [],
        "dates_of_loss": [],
        "other_matters": [],
    }


def test_a_budget_spent_on_a_matter_is_never_taken_for_a_matter_that_cannot_be_read(tmp_path, monkeypatch, capsys):
    """Matters with nothing new: the budget runs out while listing them and no later step would notice. The
    try ends for the budget (and a later one finishes), never as a plan that skipped what it had no time for."""
    seat = Seat(tmp_path, monkeypatch)
    for n in range(1, 4):
        seat.sb.matter(mid=_mid(n), number=f"97{n:04d}", title=f"Example {n}")
        seat.sb.add_file(f"i{n}", "Intake", b"intake", "2026-09-01T00:00:00Z", mid=_mid(n), ext=".pdf")
        arrivals.commit("negotiation", _mid(n), seat.sb.list_files(_mid(n)), data=seat.state)
    Clock(seat, monkeypatch)
    task = seat.submit()
    seat.take(task)
    codes = []
    for _ in range(4):
        code, out, _ = _try(seat, task, 1.5, capsys)
        codes.append(code)
        if code == workspace_plan.DONE:
            break
        assert out["resume"], out
    assert codes[0] == workspace_plan.RETRY and codes[-1] == workspace_plan.DONE, codes
    assert out["skipped"] == 0, out


def test_a_taken_task_never_ended_loses_its_checkpoint_to_the_hourly_wipe(tmp_path, monkeypatch, capsys):
    """Review of #4645: the 2 h age was read only when the same task read again, so a task never ended or given
    back kept its document texts and contacts indefinitely. The kind's wipe removes it whatever the state."""
    seat = _firm(tmp_path, monkeypatch, matters=1)
    task = seat.submit()
    seat.take(task)
    assert _try(seat, task, None, capsys)[0] == workspace_plan.DONE
    ck = seat.work_kind.task_dir(task) / plan_budget.CHECKPOINT
    began = float((ck / "started").read_text())
    assert retention.wipe_stale_plan_checkpoints(seat.work_kind, now=began + 60) == [] and ck.is_dir()
    seat.work_kind.wipe_expired()  # the kind's own hourly wipe: a young checkpoint stays, the task is untouched
    assert ck.is_dir()
    assert retention.wipe_stale_plan_checkpoints(seat.work_kind, now=began + plan_budget.MAX_AGE_S + 1) == [task]
    assert not ck.exists() and seat.work_kind.task_dir(task).is_dir() and seat.row(task)["state"] == "running"


def test_the_work_kinds_wipe_runs_the_checkpoint_sweep(tmp_path, monkeypatch, capsys):
    seat = _firm(tmp_path, monkeypatch, matters=1)
    task = seat.submit()
    seat.take(task)
    assert _try(seat, task, None, capsys)[0] == workspace_plan.DONE
    ck = seat.work_kind.task_dir(task) / plan_budget.CHECKPOINT
    (ck / "started").write_text("0")
    seat.work_kind.wipe_expired()
    assert not ck.exists() and seat.row(task)["state"] == "running"


_KILLED = """
import os, signal, sys
from pathlib import Path
from types import SimpleNamespace
from tasks import retention
with retention.workspace_scratch(SimpleNamespace(run_dir=Path(sys.argv[1])), sys.argv[2]) as tmp:
    (Path(tmp) / "letter.txt").write_text("a client's letter")
    os.kill(os.getpid(), getattr(signal, sys.argv[3]))
"""


@pytest.mark.parametrize(
    ("what", "sig"), [("plan-01J", "SIGTERM"), ("plan-given", "SIGKILL"), ("enter-hold-check", "SIGKILL")]
)
def test_the_work_kinds_wipe_removes_the_documents_a_killed_workspace_call_left(tmp_path, monkeypatch, what, sig):
    """A call that is killed never removes its own folder, and the run dir is on the volume (12 found 2026-12-29)."""
    seat = _firm(tmp_path, monkeypatch, matters=1)
    run_dir = Path(seat.work_kind.run_dir)
    kept = run_dir / "wsnotes"  # not a workspace call's folder
    kept.mkdir()
    argv = [sys.executable, "-c", _KILLED, str(run_dir), what, sig]
    assert subprocess.run(argv, check=False).returncode < 0  # noqa: S603 - this file's own program
    (left,) = run_dir.glob("ws-*")
    assert (left / "letter.txt").is_file()
    seat.work_kind.wipe_expired()  # it may be a call still running: a young folder stays
    assert left.is_dir()
    old = time.time() - retention.PLAN_CHECKPOINT_MAX_AGE_S - 60
    os.utime(left, (old, old))
    os.utime(kept, (old, old))
    seat.work_kind.wipe_expired()
    assert not left.exists() and kept.is_dir()
