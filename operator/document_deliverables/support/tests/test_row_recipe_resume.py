"""row_tools recipe: a run that did not finish keeps its work, and the recipe run again resumes it. The same task home
and runner task, settled calls replayed free, one clearance only (a ``work_failed`` stop), the reservation covering the
task's first cap less what it paid, settled at what it paid since; and the kept state deleted at ``done``, at a step-in
no resume can clear and with the row. The seat, the agent and the kind are stand-ins; every value is invented."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.coordinator import seat_task
from document_deliverables.seat.calls import seat_chron_task, seat_home
from document_deliverables.support import hand_closed, prepare_reads, row_recipe, row_tools, side_run
from document_deliverables.worker import worker_cli
from document_deliverables.support.tests import chron_fakes
from document_deliverables.support.tests.test_row_recipe import ChronSeat, _begun, _capped, _popen, _route, _sleeper
from document_deliverables.support.tests.test_row_tools import ROW, _home

STAND_IN = Path(__file__).parent / "chron_kind"
ROW_DATA = {"matter_id": "m-1", "matter_number": "FX-0412", "request_ref": "<req-1@firm.example>"}
#: The stand-in's read step, made to keep a save point after each file it read and to stop ``work_failed`` on a run
#: that failed, as the law pack's read step does on a model call that failed.
FAILING_READ = """        reply = ctx.work(f"read:{n}", brief, reads=[], timeout_s=30, max_cost_micros=CEILING_MICROS)
        if not reply["ok"]:
            return NeedHelp("work_failed", tried=f"read {n} failed")
        read.append(f)
        ctx.save({"read": n})
"""


@pytest.fixture(autouse=True)
def _not_a_rehearsal(monkeypatch) -> None:
    from document_deliverables.support import rehearse_seat

    monkeypatch.delenv(rehearse_seat.ENV, raising=False)
    monkeypatch.delenv(side_run.ENV, raising=False)


class Seat(chron_fakes.ChronSeat):
    """The chronology's seat stand-in, its client card carrying the card's own last name."""

    def op_client_names(self, matter_id: str) -> dict[str, Any]:
        got = super().op_client_names(matter_id)
        return {**got, "clients": [{**c, "surname": c["name"].split()[-1]} for c in got["clients"]]}


class Worker(chron_fakes.FakeWorker):
    """Each run paid; the runs listed in ``fail_on`` (1-based) come back failed."""

    def __init__(self, fail_on: tuple[int, ...] = ()) -> None:
        super().__init__()
        self.fail_on = fail_on

    def run(self, idem_key: str, task: Any) -> Any:
        if self.runs + 1 in self.fail_on:
            from document_deliverables.runs.ports.worker import WorkerReply

            self.runs += 1
            return WorkerReply(ok=False, usage_micros=0, error_code="invented_failure")
        return super().run(idem_key, task)


@pytest.fixture
def kind(tmp_path: Path, monkeypatch) -> Path:
    """The stand-in kind, its read step stopping ``work_failed`` when a run fails."""
    dest = tmp_path / "kinds"
    shutil.copytree(STAND_IN, dest)
    plugin = dest / "medical_chronology" / "plugin.py"
    text = plugin.read_text()
    old = """        reply = ctx.work(f"read:{n}", brief, reads=[], timeout_s=30, max_cost_micros=CEILING_MICROS)
        if not reply["ok"]:
            return Retry()
        read.append(f)
"""
    assert old in text
    text = text.replace(old, FAILING_READ).replace("Done, Outcome, Retry", "Done, NeedHelp, Outcome, Retry")
    plugin.write_text(text)
    monkeypatch.setattr(seat_task, "PACK_KINDS", dest)
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", chron_fakes.FakeTools)
    return dest


def _paid(given: Path) -> float:
    return float(json.loads(given.read_text())["total_cost_usd"])


def _run(home: Path, monkeypatch, worker: Worker, seat: Seat | None = None, limit: float | None = None) -> str:
    """One recipe run as its starter begins it: a resume reserves what its task may still pay, as ``start`` does."""
    monkeypatch.delenv(side_run.ENV, raising=False)
    kept = row_recipe._kept(home, "whitcombe")
    need = row_recipe._need(home, kept) if kept else prepare_reads.side_ceiling(home)
    given = prepare_reads.reserve(home, "recipe", need if limit is None else limit)
    monkeypatch.setenv(side_run.ENV, f"{home.name} {given.stem}")
    monkeypatch.setattr(worker_cli, "walled", lambda **_k: worker)
    return row_recipe.run(seat or Seat(), home, ROW_DATA, ["chronology"])


def test_a_run_that_failed_in_a_call_resumes_where_it_failed_and_pays_nothing_twice(
    tmp_path: Path, monkeypatch, kind: Path
) -> None:
    """FALSIFIER: delete the state when the run fails (as before 2026-12-21) and the recipe run again pays the
    first file's read again (4 runs, not 3); clear nothing and the resumed run ends ``help_work_failed`` again."""
    home = _home(tmp_path)
    _capped(home)
    worker = Worker(fail_on=(2,))
    assert _run(home, monkeypatch, worker) == "failed:help_work_failed"
    task_home = prepare_reads.matter_side(home) / "recipe" / "recipe-1"
    assert task_home.is_dir() and worker.runs == 2
    first = _paid(home / "worker-runs" / "recipe-1.json")
    assert first == pytest.approx(0.002)  # the one run that came back
    assert row_recipe.status(home) == "dana whitcombe failed:help_work_failed"

    end = _run(home, monkeypatch, worker)
    assert end.startswith("done ") and Path(end[5:]).is_relative_to(home / "recipe" / "recipe-2" / "filed")
    assert worker.runs == 3  # the first file's read replayed free; only the one that failed was asked again
    assert _paid(home / "worker-runs" / "recipe-2.json") == pytest.approx(0.002)  # since the resume, never the first
    assert not (prepare_reads.matter_side(home) / "recipe").exists() or not any(
        (prepare_reads.matter_side(home) / "recipe").iterdir()
    )  # done: the kept state deleted
    assert row_recipe.status(home) == f"dana whitcombe {end}"
    resume = json.loads((home / "recipe" / "recipe-2" / "resume.json").read_text())
    assert resume["origin"] == "recipe-1" and resume["cap_usd"] == 20.0


def test_a_first_run_that_finishes_is_as_before(tmp_path: Path, monkeypatch, kind: Path) -> None:
    home = _home(tmp_path)
    _capped(home)
    worker = Worker()
    end = _run(home, monkeypatch, worker)
    assert end.startswith("done ") and worker.runs == 2
    assert not (prepare_reads.matter_side(home) / "recipe" / "recipe-1").exists()


def _kept_state(task_home: Path, *, code: str, mode: str = "clear", state: str = "waiting_help") -> Path:
    """A kept run's runner state, by the runner's own schema: one task and its one open help request."""
    from document_deliverables.runs.core import store

    db = task_home / "state" / "whitcombe" / "state.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    (task_home / "listed.json").write_text('["f1"]')  # the matter as listed just before the pull (test_row_tools Seat)
    st = store.Store(db)
    try:
        st.conn.execute(
            "INSERT INTO jobs (kind, kind_version, routine_id, inputs_json, inputs_hash, state, reason_code, "
            "max_attempts, created_at, updated_at) VALUES ('invented', 1, 'r', '{}', 'h', ?, ?, 3, 1.0, 1.0)",
            (state, "stop_requested" if state in ("could_not", "stopped") else None))  # fmt: skip
        if code:
            st.conn.execute(
                "INSERT INTO help_requests (job_id, generation, step, stop_code, tried, mode, state, deadline, "
                "opened_at) VALUES (1, 1, 'read', ?, 'invented', ?, 'open', 9.0, 2.0)", (code, mode))  # fmt: skip
        st.conn.commit()
    finally:
        st.conn.close()
    return db


def _signals(db: Path) -> list[str]:
    conn = sqlite3.connect(db)
    try:
        return [r[0] for r in conn.execute("SELECT payload_json FROM signals")]
    finally:
        conn.close()


def _failed_once(home: Path, monkeypatch, code: str, *, mode: str = "clear", state: str = "waiting_help") -> Path:
    """A first run that ended on ``code`` with its state kept; its task home."""
    _route(monkeypatch, f"help_{code}", spent=0.5)
    given = _begun(home, monkeypatch)
    task_home = prepare_reads.matter_side(home) / "recipe" / given.stem
    _kept_state(task_home, code=code, mode=mode, state=state)
    row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    monkeypatch.delenv(side_run.ENV)
    return task_home


@pytest.mark.parametrize("code", ["bar_not_met", "measure_void", "invented_other_stop"])
def test_a_stop_other_than_a_failed_call_is_never_cleared_and_the_run_reports_it_again(
    tmp_path: Path, monkeypatch, code: str
) -> None:
    """FALSIFIER: clear any open stop and a chronology that missed the bar is filed as it stood (measure.py reads a
    clearance as checked by SMD)."""
    home = _home(tmp_path)
    _capped(home)
    task_home = _failed_once(home, monkeypatch, code)
    assert (home / "recipe" / "recipe-1" / "ending").read_text() == f"failed:help_{code}" and task_home.is_dir()
    seen = _route(monkeypatch, f"help_{code}", spent=0.5)
    _begun(home, monkeypatch)
    assert row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"]) == f"failed:help_{code}"
    resumed = prepare_reads.matter_side(home) / "recipe" / "recipe-2"
    assert seen[0]["home"] == resumed and resumed.is_dir() and not task_home.exists()  # the same state, moved, kept
    assert _signals(resumed / "state" / "whitcombe" / "state.db") == []  # nothing cleared
    assert seen[0]["task"].endswith(f"-recipe-1-{ROW}")  # the same task


def test_the_resume_clears_the_failed_call_once_by_the_runners_signal(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path)
    _capped(home)
    _failed_once(home, monkeypatch, "work_failed")
    _route(monkeypatch, "help_work_failed", spent=0.5)
    _begun(home, monkeypatch)
    row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    (sent,) = _signals(prepare_reads.matter_side(home) / "recipe" / "recipe-2" / "state" / "whitcombe" / "state.db")
    assert json.loads(sent) == {"type": "help_clear", "help": 1,
                                "clearance": "recipe run again: the run that failed is asked anew"}  # fmt: skip


def test_a_run_past_its_clears_keeps_its_paid_reading_and_is_asked_anew(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER: two stops of an outage, then one bad answer, and the state with every paid reading is deleted."""
    home = _home(tmp_path)
    _capped(home)
    task_home = _failed_once(home, monkeypatch, "work_failed", mode="step_in")
    assert (home / "recipe" / "recipe-1" / "ending").read_text() == "failed:help_work_failed"
    assert task_home.is_dir() and row_recipe._kept(home, "invented alpha person") == "recipe-1"
    _route(monkeypatch, "help_work_failed", spent=0.5)
    _begun(home, monkeypatch)
    row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    (sent,) = _signals(prepare_reads.matter_side(home) / "recipe" / "recipe-2" / "state" / "whitcombe" / "state.db")
    assert json.loads(sent)["type"] == "help_clear"


def test_a_step_in_no_resume_can_clear_ends_the_run_its_state_deleted(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path)
    _capped(home)
    task_home = _failed_once(home, monkeypatch, "invented_other_stop", mode="step_in")
    assert (home / "recipe" / "recipe-1" / "ending").read_text() == "failed:step_in:help_invented_other_stop"
    assert not task_home.exists() and row_recipe._kept(home, "invented alpha person") is None


@pytest.mark.parametrize("state", ["could_not", "finished", "stopped"])
def test_a_task_ended_for_good_is_not_kept(tmp_path: Path, monkeypatch, state: str) -> None:
    home = _home(tmp_path)
    _capped(home)
    assert not _failed_once(home, monkeypatch, "", state=state).exists()


def test_a_run_killed_outright_is_kept_settled_at_what_its_state_shows_and_resumes(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER (review): settle a killed kept run at its whole limit and the row is charged the gap twice (the resume
    is measured from the state), and here the resume no longer fits: ``refused:over_cap``."""
    home = _home(tmp_path)
    _capped(home)
    given = prepare_reads.reserve(home, "recipe", 20.0)
    (home / "recipe" / given.stem).mkdir(parents=True)
    (home / "recipe" / given.stem / "unit").write_text("invented alpha person")
    task_home = prepare_reads.matter_side(home) / "recipe" / given.stem
    _kept_state(task_home, code="", state="running")
    monkeypatch.setattr(row_recipe, "spent_usd", lambda h, reserved=False: 1.5 if reserved else 1.0)
    assert row_recipe.status(home) == "invented alpha person failed:no_ending" and task_home.is_dir()
    assert _paid(given) == pytest.approx(1.5)  # paid or reserved, as the kept state shows; not the 20 limit
    assert row_recipe._kept(home, "invented alpha person") == given.stem
    seen = _route(monkeypatch, "delivered", spent=1.5)
    _begun(home, monkeypatch)
    assert row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"]).startswith("done ")
    assert seen[0]["task"].endswith(f"-recipe-1-{ROW}") and not seen[0]["home"].exists()
    assert _paid(home / "worker-runs" / "recipe-2.json") == pytest.approx(0.0)  # nothing more paid since the resume


class _MoreFiles(ChronSeat):
    def __init__(self, listing: dict[str, Any]) -> None:
        super().__init__()
        self.listing = listing

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        return self.listing if op == "matter_listing" else super().__call__(op, args)


def test_a_kept_run_whose_matter_changed_is_dropped_and_begun_afresh(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER (review): resume regardless and a chronology is built from the files pulled the first time, the
    file that reached the matter since never read (the route lists the matter again only on a file question)."""
    home = _home(tmp_path)
    _capped(home)
    task_home = _failed_once(home, monkeypatch, "work_failed")
    seat = _MoreFiles({"ok": True, "files": [{"id": "f1"}, {"id": "f-new"}]})
    seen = _route(monkeypatch, "delivered", spent=0.5)
    _begun(home, monkeypatch)
    assert row_tools.run("recipe-run", seat, home, ROW, ["chronology", "alpha"]).startswith("done ")
    assert seen[0]["task"].endswith(f"-recipe-2-{ROW}") and not task_home.exists()  # a fresh task, the stale copy gone
    assert (home / "recipe" / "recipe-1" / "resumed").read_text() == "dropped:matter_changed"


def test_a_kept_run_whose_matter_cannot_be_listed_is_neither_resumed_nor_dropped(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path)
    _capped(home)
    task_home = _failed_once(home, monkeypatch, "work_failed")
    seat = _MoreFiles({"ok": False, "error": "invented_down"})
    monkeypatch.setattr(side_run, "start", lambda *_a, **_k: pytest.fail("a run was started"))
    assert row_tools.run("recipe", seat, home, ROW, ["chronology", "alpha"]) == "failed:matter_listing_invented_down"
    seen = _route(monkeypatch, "delivered", spent=0.5)
    _begun(home, monkeypatch)
    assert (
        row_tools.run("recipe-run", seat, home, ROW, ["chronology", "alpha"]) == "failed:matter_listing_invented_down"
    )
    assert seen == [] and task_home.is_dir() and row_recipe._kept(home, "invented alpha person") == "recipe-1"


def test_a_row_settled_while_prepare_holds_it_loses_its_matter_when_prepare_ends(tmp_path: Path) -> None:
    """FALSIFIER (review): leave it to the recipe alone and a prepare holding the row at delivery leaves the
    row's laid-out matter behind for good."""
    home = _home(tmp_path)
    side = prepare_reads.matter_side(home)
    (side / "records").mkdir(parents=True)
    (side / "records" / "page.txt").write_text("invented page text")
    given = prepare_reads.reserve(home, "prepare", 5.0)
    side_run.hold(home, "prepare", given)
    seat_home.keep_as_delivered(home)
    assert side.exists()  # held: left to the run
    side_run.release(home)
    assert not side.exists()


def test_a_resume_the_conversation_cannot_cover_is_refused_with_nothing_started(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER: reserve the usual ceiling and a resumed task, its cap fixed at first submit, pays past what the
    conversation has left."""
    home = _home(tmp_path)
    _capped(home)  # first run: ceiling 20, its cap 20
    task_home = _failed_once(home, monkeypatch, "work_failed")
    monkeypatch.setattr(row_recipe, "spent_usd", lambda _h, reserved=False: 2.0)
    _capped(home, cap="30.00")  # now 30 less the 0.5 settled: 29.5 left, half 14.75, short of 20 - 2
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: pytest.fail("a run was started"))
    monkeypatch.setattr(side_run, "started_at", lambda _pid: "invented")
    assert row_tools.run("recipe", ChronSeat(), home, ROW, ["chronology", "alpha"]).startswith("refused:over_cap")
    assert task_home.is_dir() and not (home / "worker-runs" / "recipe-2.given").exists()
    # and inside the run itself: a reservation short of it starts nothing and leaves the kept run alone
    seen = _route(monkeypatch, "delivered", spent=2.0)
    given = prepare_reads.reserve(home, "recipe", 5.0)
    monkeypatch.setenv(side_run.ENV, f"{home.name} {given.stem}")
    assert row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"]) == "refused:over_cap"
    assert seen == [] and task_home.is_dir() and row_recipe._kept(home, "invented alpha person") == "recipe-1"


def test_a_resume_reserves_the_first_cap_less_what_was_paid(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path)
    _capped(home)
    _failed_once(home, monkeypatch, "work_failed")
    monkeypatch.setattr(row_recipe, "spent_usd", lambda _h, reserved=False: 3.0)
    child = _sleeper()
    _popen(monkeypatch, lambda argv, **k: child)
    try:
        assert row_tools.run("recipe", ChronSeat(), home, ROW, ["chronology", "alpha"]) == "started"
        assert (home / "worker-runs" / "recipe-2.given").read_text().strip() == "17.000000"  # 20 less 3 paid
    finally:
        child.kill()
        child.wait()


def test_a_kept_run_never_stands_in_for_another_client(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path)
    _capped(home)
    task_home = _failed_once(home, monkeypatch, "work_failed")
    assert row_recipe._kept(home, "invented alpha person") == "recipe-1"
    assert row_recipe._kept(home, "ana del invented cruz") is None
    seen = _route(monkeypatch, "delivered", spent=0.5)
    _begun(home, monkeypatch)
    assert row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "cruz"]).startswith("done ")
    assert seen[0]["task"].endswith(f"-recipe-2-{ROW}") and task_home.is_dir()  # its own task; the first client's kept


@pytest.mark.parametrize("how", ["delivered", "closed"])
def test_the_kept_run_goes_with_the_row(tmp_path: Path, monkeypatch, how: str) -> None:
    """FALSIFIER: nothing removed ``.matter/<row>`` before 2026-12-21; leave it and a kept run's client text outlives
    the row for good (the sweep deletes the row's home alone)."""
    home = _home(tmp_path)
    _capped(home)
    _failed_once(home, monkeypatch, "work_failed")
    side = prepare_reads.matter_side(home)
    (side / "records").mkdir()
    (side / "records" / "page.txt").write_text("invented page text")
    if how == "delivered":
        seat_home.keep_as_delivered(home)
    else:
        hand_closed.close(ROW, home_root=home.parent, inbox=home.parent.parent / "inbox", why="invented_why")
    assert not side.exists()


def test_a_row_settled_while_its_recipe_runs_is_left_to_the_run_which_deletes_it(tmp_path: Path, monkeypatch) -> None:
    from document_deliverables.seat.calls import seat_chron_task as scj

    home = _home(tmp_path)
    _capped(home)
    side = prepare_reads.matter_side(home)

    def route(task: str, *, home: Path, **_k: Any) -> str:
        _kept_state(home, code="work_failed")
        seat_home.keep_as_delivered(row_home)  # delivered meanwhile: held by this run, so left
        assert side.exists()
        return "help_work_failed"

    row_home = home
    monkeypatch.setattr(scj, "run_chron", route)
    monkeypatch.setattr(row_recipe, "spent_usd", lambda _h, reserved=False: 0.5)
    _begun(home, monkeypatch)
    assert row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"]) == "failed:help_work_failed"
    assert not side.exists()
