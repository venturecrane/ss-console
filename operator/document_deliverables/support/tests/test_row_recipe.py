"""row_tools recipe: the Operator's own chronology route run for the lead, detached, one paid side run per row,
inside half of what the conversation has left, filing and sending nothing, run to its own end, and never in a
rehearsal. The seat and the route are stand-ins; every value is invented."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import prepare_reads, recipe_state, row_recipe, row_tools, side_run
from document_deliverables.support.tests.test_row_tools import ROW, Seat, _home

CLIENTS = [
    {"name": "Invented Alpha Person", "surname": "Person", "birth_date": "1980-02-03"},
    {"name": "Ana Del Invented Cruz", "surname": "Del Invented Cruz", "birth_date": ""},
]


class ChronSeat(Seat):
    """The row's seat, with the matter's client cards; any write reaching it is recorded as one."""

    def __init__(self, clients: list[dict[str, Any]] | None = None) -> None:
        super().__init__()
        self.clients = CLIENTS if clients is None else clients

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "client_names":
            self.calls.append((op, args))
            return {"ok": True, "clients": self.clients}
        return super().__call__(op, args)


@pytest.fixture(autouse=True)
def _not_a_rehearsal(monkeypatch) -> None:
    from document_deliverables.support import rehearse_seat

    monkeypatch.delenv(rehearse_seat.ENV, raising=False)
    monkeypatch.delenv(side_run.ENV, raising=False)


def _capped(home: Path, cap: str = "40.00", spent: float = 0.0) -> None:
    (home / "cap_usd").write_text(cap + "\n")
    if spent:
        (home / "worker-runs").mkdir(exist_ok=True)
        (home / "worker-runs" / "lead-read-1.json").write_text(json.dumps({"total_cost_usd": spent}) + "\n")


def _begun(home: Path, monkeypatch, kind: str = "recipe") -> Path:
    """The reservation a starter makes, and the run's environment naming it, as side_run.start gives them."""
    given = prepare_reads.reserve(home, kind, prepare_reads.side_ceiling(home))
    monkeypatch.setenv(side_run.ENV, f"{home.name} {given.stem}")
    return given


def _route(monkeypatch, ending: str, spent: float = 1.25, approve: bool = False) -> list[dict]:
    """The seat route as a stand-in: it pulls into its home, files, records and replies through the seat it is
    given, as the real one does, then ends ``ending`` (``approve``: it asks for the standing approval first)."""
    from document_deliverables.seat.calls import seat_chron_task

    given: list[dict] = []

    def run_chron(task: str, *, home: Path, seat: Any, make_worker: Any, envelope: dict, pause_at: float) -> str:
        given.append({"task": task, "home": home, "envelope": envelope})
        doc = home / "pulled" / "chronology.docx"
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_bytes(b"invented chronology")
        if approve and not seat("chron_approve_standing", {"task": task, "need": 9, "pages": 20, "left": 11})["ok"]:
            return "waiting_allowance:20_pages,11_left"
        seat("chron_take", {"task": task})
        seat("file", {"matter_id": "m-1", "folder_id": "", "folder_name": "F", "name": "Chron.docx", "path": str(doc)})
        seat("handover_deliver", {"owed_id": ROW})
        seat("job_note_send", {"text": "invented"})
        return ending

    monkeypatch.setattr(seat_chron_task, "run_chron", run_chron)
    monkeypatch.setattr(row_recipe, "spent_usd", lambda _h, reserved=False: spent)
    return given


def _popen(monkeypatch, fake: Any) -> None:
    """``subprocess.Popen`` replaced for the run's start alone; ``ps`` (the claim's start time) still runs."""
    real = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **k: real(argv, **k) if argv[0] == "ps" else fake(argv, **k))


def _sleeper() -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)


def test_the_recipe_runs_the_route_files_and_sends_nothing_and_settles_its_metered_spend(
    tmp_path: Path, monkeypatch
) -> None:
    """FALSIFIER: pass the real seat to the route and the filing, the delivery and the reply reach the firm."""
    home = _home(tmp_path)
    _capped(home, spent=4.0)
    given = _route(monkeypatch, "delivered")
    _begun(home, monkeypatch)
    seat = ChronSeat()
    end = row_tools.run("recipe-run", seat, home, ROW, ["chronology", "alpha"])
    assert end.startswith("done ") and Path(end[5:]).read_bytes() == b"invented chronology"
    assert Path(end[5:]).is_relative_to(home / "recipe" / "recipe-1" / "filed")
    assert [op for op, _a in seat.calls] == ["handover_row", "client_names"]  # reads only: nothing filed or sent
    (env,) = [g["envelope"] for g in given]
    assert env["cap_usd"] == 18.0 and env["matter"]["id"] == "m-1" and env["request_ref"] == "ref-invented-1"
    assert [(u["client_name"], u.get("dob")) for u in env["units"]] == [("Invented Alpha Person", "02/03/1980")]
    runs = home / "worker-runs"
    assert json.loads((runs / "recipe-1.json").read_text()) == {"total_cost_usd": 1.25}


def test_the_pulled_copy_is_deleted_once_the_run_is_settled_and_its_output_stays(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER (review 2, item 7): keep the task home and every run leaves a whole copy of the matter behind."""
    home = _home(tmp_path)
    _capped(home)
    given = _route(monkeypatch, "delivered")
    _begun(home, monkeypatch)
    end = row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    assert not given[0]["home"].exists() and not given[0]["home"].is_relative_to(home)
    assert Path(end[5:]).is_file()


def test_the_firms_page_allowance_holds_a_standing_approval_is_refused(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER (item 4): answer the standing approval as done and a matter past the allowance is read in full."""
    home = _home(tmp_path)
    _capped(home)
    _route(monkeypatch, "delivered", approve=True)
    _begun(home, monkeypatch)
    end = row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    assert end == "failed:waiting_allowance:20_pages,11_left"


def test_a_failed_route_is_reported_and_settled_at_what_it_paid(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path)
    _capped(home)
    _route(monkeypatch, "needs_smd:invented_code", spent=0.5)
    _begun(home, monkeypatch)
    end = row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    assert end == "failed:needs_smd:invented_code"
    assert json.loads((home / "worker-runs" / "recipe-1.json").read_text()) == {"total_cost_usd": 0.5}
    assert row_recipe.status(home) == "invented alpha person failed:needs_smd:invented_code"


def _state(task_home: Path, name: str, *, state: str, helps: list[tuple[str, str, str]], events: int) -> None:
    """A run's real runner state, as the runner's own schema makes it, holding invented stops and events."""
    from document_deliverables.runs.core import store

    db = task_home / "state" / name / "state.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    st = store.Store(db)
    try:
        st.conn.execute(
            "INSERT INTO jobs (kind, kind_version, routine_id, inputs_json, inputs_hash, state, max_attempts, "
            "created_at, updated_at) VALUES ('invented', 1, 'r', '{}', 'h', ?, 3, 1.0, 1.0)", (state,))  # fmt: skip
        for step, code, tried in helps:
            st.conn.execute(
                "INSERT INTO help_requests (job_id, generation, step, stop_code, tried, mode, state, deadline, "
                "opened_at) VALUES (1, 1, ?, ?, ?, 'clear', 'open', 9.0, 2.0)", (step, code, tried))  # fmt: skip
        for n in range(events):
            st.conn.execute("INSERT INTO events (job_id, type, at, data_json) VALUES (1, 'step_started', ?, ?)",
                            (float(n), json.dumps({"n": n})))  # fmt: skip
        for key, content in (("alpha:0", {"error": "InventedError"}), ("alpha:1", {"json": {}})):
            st.conn.execute(
                "INSERT INTO calls (job_id, generation, step, step_input_hash, call_key, request_hash, price, "
                "reply_json, created_at) VALUES (1, 1, 'alpha_step', 'h', ?, 'r', 1, ?, 1.0)",
                (key, json.dumps({"content": content, "cost_micros": 0, "usage": {}})),
            )
        st.conn.execute(
            "INSERT INTO calls (job_id, generation, step, step_input_hash, call_key, request_hash, price, "
            "reply_json, created_at) VALUES (1, 1, 'alpha_step', 'h', 'alpha:2', 'r', 1, 'not json', 1.0)"
        )
        st.conn.commit()
    finally:
        st.conn.close()


@pytest.mark.parametrize(
    ("helps", "events", "tasks"),
    [
        ([("alpha_step", "invented_stop", "alpha batch 3: invented_error")], 3, 1),
        ([("alpha_step", "invented_stop", "one"), ("beta_step", "other_stop", "two")], 55, 2),
        ([], 0, 1),
    ],
)
def test_a_run_that_did_not_finish_keeps_what_its_state_said_and_the_state_itself(
    tmp_path: Path, monkeypatch, helps: list[tuple[str, str, str]], events: int, tasks: int
) -> None:
    home = _home(tmp_path)
    _capped(home)
    _route(monkeypatch, "help_invented_stop", spent=0.5)
    given = _begun(home, monkeypatch)
    task_home = prepare_reads.matter_side(home) / "recipe" / given.stem
    for n in range(tasks):
        _state(task_home, f"job-{n}", state="waiting_help" if helps else "running", helps=helps, events=events)
    assert row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"]) == "failed:help_invented_stop"
    assert task_home.is_dir()  # kept: the next recipe resumes it (test_row_recipe_resume.py)
    kept = json.loads((home / "recipe" / given.stem / "why.json").read_text())
    assert [k["state_db"] for k in kept] == [f"job-{n}" for n in range(tasks)]
    for k in kept:
        assert [(h["step"], h["stop_code"], h["tried"]) for h in k["help"]] == helps
        assert k["jobs"] == [{"id": 1, "state": "waiting_help" if helps else "running"}]
        assert [(c["call_key"], c["error"]) for c in k["failed_calls"]] == [("alpha:0", "InventedError")]
        assert len(k["events"]) == min(events, recipe_state.WHY_EVENTS)
        assert [json.loads(e["data_json"])["n"] for e in k["events"]] == list(range(events))[-recipe_state.WHY_EVENTS :]


def test_a_finished_run_and_a_state_that_does_not_read_keep_no_false_record(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path)
    _capped(home)
    _route(monkeypatch, "delivered")
    given = _begun(home, monkeypatch)
    row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    assert not (home / "recipe" / given.stem / "why.json").exists()
    bad = tmp_path / "bad" / "state" / "job-0" / "state.db"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"not a database")
    assert [set(k) for k in row_recipe.why(tmp_path / "bad")] == [{"state_db", "unread"}]


def test_nothing_stops_a_recipe_from_outside(tmp_path: Path) -> None:
    """FALSIFIER (item 1, 5): a stop that settles at the whole limit takes the half from prepare for the row's life,
    and one that settles at the runner's spend undercounts a walled run still paying."""
    assert not hasattr(row_recipe, "stop") and not hasattr(row_recipe, "Stopped")  # ops-supervisor: test_ops_monitor.py


@pytest.mark.parametrize("paid", [3.5, 25.0])
def test_a_run_killed_outright_is_settled_as_a_killed_prepare_is(tmp_path: Path, monkeypatch, paid: float) -> None:
    """FALSIFIER (review 3, item 1): settle a dead run at its metered spend alone and a walled call it reserved and
    never settled, or one still paying, is never counted."""
    home = _home(tmp_path)
    _capped(home)
    given = prepare_reads.reserve(home, "recipe", 20.0)
    task = prepare_reads.matter_side(home) / "recipe" / given.stem
    task.mkdir(parents=True)
    monkeypatch.setattr(row_recipe, "spent_usd", lambda h, reserved=False: paid if h == task and reserved else 0.0)
    assert row_recipe.status(home) == "client failed:no_ending"
    assert json.loads(given.read_text()) == {"total_cost_usd": max(paid, 20.0)} and not task.exists()


def test_a_run_that_raises_is_settled_at_its_whole_limit(tmp_path: Path, monkeypatch) -> None:
    from document_deliverables.seat.calls import seat_chron_task

    home = _home(tmp_path)
    _capped(home)
    _route(monkeypatch, "delivered", spent=1.0)

    def boom(*_a: Any, **_k: Any) -> str:
        raise RuntimeError("invented")

    monkeypatch.setattr(seat_chron_task, "run_chron", boom)
    given = _begun(home, monkeypatch)
    with pytest.raises(RuntimeError):
        row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    assert json.loads(given.read_text()) == {"total_cost_usd": 20.0}
    assert (home / "recipe" / "recipe-1" / "ending").read_text() == "failed:recipe_error"


@pytest.mark.parametrize("endings, want", [(["continue:a", "continue:b", "continue:a"], "failed:stalled"),
                                           (["continue:a", "continue:b", "continue:c"], "failed:deadline")])  # fmt: skip
def test_the_route_is_run_again_only_while_it_moves_and_inside_one_wall(
    tmp_path: Path, monkeypatch, endings: list[str], want: str
) -> None:
    """FALSIFIER (item 2): stop only on the ending just before and a route that cycles between two runs for ever;
    give each sitting a wall of its own and one that keeps moving is never ended."""
    from document_deliverables.coordinator import seat_task
    from document_deliverables.support import sitting
    from document_deliverables.seat.calls import seat_chron_task

    home = _home(tmp_path)
    _capped(home)
    _route(monkeypatch, "", spent=0.5)
    left = list(endings)
    clock = iter(range(0, 10_000, 1000))
    monkeypatch.setattr(row_recipe.time, "monotonic", lambda: float(next(clock)))
    monkeypatch.setattr(seat_task, "WALL_S", 2500 if want == "failed:deadline" else 10**6)
    monkeypatch.setattr(sitting, "PAUSE_BEFORE_S", 0)
    monkeypatch.setattr(seat_chron_task, "run_chron", lambda *_a, **_k: left.pop(0))
    _begun(home, monkeypatch)
    assert row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"]) == want


def test_the_run_writes_its_own_claim_and_never_settles_below_one_written(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER (item 5): leave the claim to the starter and a run begun before the starter wrote it reads as dead
    (settled under it); overwrite a settle and what a status already counted is lost."""
    from document_deliverables.seat.calls import seat_chron_task

    home = _home(tmp_path)
    _capped(home)
    _route(monkeypatch, "needs_smd:invented_code", spent=1.25)
    given = _begun(home, monkeypatch)
    (home / side_run.CLAIM).write_text(
        "999999999|Thu Jan  1 00:00:00 2001|recipe|\n"
    )  # the starter's, not yet the run's
    seen: list[Any] = []

    def route(*_a: Any, **_k: Any) -> str:
        seen.append(side_run.holder(home))
        prepare_reads.settle(given, 0.5)  # a status meanwhile, and the run's metered spend is more
        return "needs_smd:invented_code"

    monkeypatch.setattr(seat_chron_task, "run_chron", route)
    row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    assert seen == [("recipe", "recipe-1")]
    assert json.loads(given.read_text()) == {"total_cost_usd": 1.25}


def test_each_run_has_its_own_task_home_and_output(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path)
    _capped(home)
    given = _route(monkeypatch, "needs_smd:invented_code", spent=0.5)
    for _ in (1, 2):
        _begun(home, monkeypatch)
        row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    assert [g["home"].name for g in given] == ["recipe-1", "recipe-2"] and given[0]["task"] != given[1]["task"]


def test_the_ceiling_is_half_what_the_conversation_has_left(tmp_path: Path) -> None:
    """FALSIFIER (item 3): reckon from the row's cap alone and the lead's spend and another row's are not counted."""
    home = _home(tmp_path)
    _capped(home, cap="100.00")
    other = home.parent / "01HOOOOOOOOOOOOOOOOOOOOOOO"
    other.mkdir()
    (other / "worker-runs").mkdir()
    (other / "worker-runs" / "prepare-1.json").write_text(json.dumps({"total_cost_usd": 10.0}) + "\n")
    (home / "conversation").write_text("conv:invented\n")
    lead = tmp_path / "state" / "monitor" / "lead-conv:invented"
    (lead / "runs").mkdir(parents=True)
    (lead / "cap").write_text("100.00\n")
    (lead / "homes").write_text(f"{home}\n{other}\n")
    (lead / "runs" / "1.given").write_text("100.00\n")
    (lead / "runs" / "1.since").write_text("2026-12-16T00:00:00Z\n")  # no transcript: counted at all it was given
    assert prepare_reads.side_ceiling(home) == 0.0
    (lead / "base").write_text("1\n")  # delivered since: that run counts no more
    assert prepare_reads.side_ceiling(home) == pytest.approx(45.0)


def test_side_runs_since_the_leads_run_began_share_half_its_limit(tmp_path: Path) -> None:
    """FALSIFIER (item 4): reckon each side run alone and, one after another, they take more than the lead's half."""
    import os

    home = _home(tmp_path)
    _capped(home, cap="200.00")
    lead = tmp_path / "state" / "monitor" / f"lead-{ROW}"
    (lead / "runs").mkdir(parents=True)
    (lead / "cap").write_text("200.00\n")
    (lead / "homes").write_text(f"{home}\n")
    (lead / "runs" / "1.given").write_text("40.00\n")
    (lead / "runs" / "1.since").write_text("2026-12-16T00:00:00Z\n")
    (lead / "runs" / "2.given").write_text("40.00\n")  # the lead's current run
    (lead / "runs" / "2.since").write_text("2026-12-16T01:00:00Z\n")
    old = prepare_reads.reserve(home, "prepare", 15.0).with_suffix(".given")
    os.utime(old, (1797379200, 1797379200))  # 2026-12-16T00:00Z: before the current run began
    prepare_reads.reserve(home, "recipe", 15.0)
    # the lead's runs counted at what they were given (no transcript): 200 - 80 - 30 = 90 left, half 45; but the
    # current run's half (20) less the 15 reserved since is 5
    assert prepare_reads.side_ceiling(home) == pytest.approx(5.0)


def test_the_checks_independent_read_counts_as_a_side_run(tmp_path: Path) -> None:
    """FALSIFIER: leave ``verify`` out of BESIDE and a reading the check reserved is not taken from the lead's half."""
    home = _home(tmp_path)
    _capped(home, cap="200.00")
    lead = tmp_path / "state" / "monitor" / f"lead-{ROW}"
    (lead / "runs").mkdir(parents=True)
    (lead / "cap").write_text("200.00\n")
    (lead / "homes").write_text(f"{home}\n")
    (lead / "runs" / "1.given").write_text("40.00\n")
    (lead / "runs" / "1.since").write_text("2026-12-16T00:00:00Z\n")
    given = prepare_reads.reserve(home, "verify", 6.0)
    assert given.name == "verify-1.json"
    assert prepare_reads.row_spent(home) == pytest.approx(6.0)  # unsettled: counted whole
    # 200 - 40 - 6 = 154 left, half 77; the lead's run's half (20) less the 6 reserved since is 14
    assert prepare_reads.side_ceiling(home) == pytest.approx(14.0)


def test_spend_that_cannot_be_read_refuses_the_side_runs_alone(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER (review 4): the lead goes on when spend is unread (bin/ops-supervisor); a side run must not."""
    from document_deliverables.support import lead_spend

    home = _home(tmp_path)
    _capped(home, cap="200.00")
    lead = tmp_path / "state" / "monitor" / f"lead-{ROW}"
    lead.mkdir(parents=True)
    (lead / "cap").write_text("200.00\n")
    (lead / "homes").write_text(f"{home}\n")
    assert prepare_reads.side_ceiling(home) == pytest.approx(100.0)
    (lead / "spend-unread").write_text("")
    assert prepare_reads.side_ceiling(home) == 0.0
    (lead / "spend-unread").unlink()

    def unread(*_a: Any, **_k: Any) -> float:
        raise RuntimeError("invented")

    monkeypatch.setattr(lead_spend, "conversation", unread)
    assert prepare_reads.side_ceiling(home) == 0.0


def test_a_reservation_whose_result_does_not_read_is_counted_whole(tmp_path: Path) -> None:
    """FALSIFIER (item 3): raise on it and every count of the conversation's spend fails, and no lead starts."""
    home = _home(tmp_path)
    given = prepare_reads.reserve(home, "recipe", 20.0)
    given.write_text('{"total_cost_usd": "not a number"}\n')
    assert prepare_reads.row_spent(home) == pytest.approx(20.0)


def test_one_paid_side_run_per_row_and_its_ceiling_reserved_before_it_starts(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER (item 2): give prepare and the recipe a claim each and, racing, they take the whole of what is left."""
    home = _home(tmp_path)
    _capped(home)
    child = _sleeper()
    began: list[list[str]] = []

    def fake(argv: list[str], **k: Any) -> subprocess.Popen:
        assert sorted(p.name for p in (home / "worker-runs").iterdir()) == ["recipe-1.given"]  # reserved first
        began.append(argv)
        return child

    _popen(monkeypatch, fake)
    try:
        assert row_tools.run("recipe", ChronSeat(), home, ROW, ["chronology", "alpha"]) == "started"
        assert row_tools.run("prepare", ChronSeat(), home, ROW, []) == "refused:recipe_running"
        assert row_tools.run("recipe", ChronSeat(), home, ROW, ["chronology", "alpha"]) == "running"
        assert len(began) == 1 and (home / "worker-runs" / "recipe-1.given").read_text().strip() == "20.000000"
    finally:
        child.kill()
        child.wait()
    assert side_run.holder(home) is None  # its run gone: the claim is stale, and the next starter clears it


def test_a_claim_is_taken_whole_by_one_starter(tmp_path: Path) -> None:
    home = _home(tmp_path)
    assert side_run._claim(home, "prepare") == ""
    assert side_run._claim(home, "recipe") == "refused:prepare_running"  # this process holds it, alive
    (home / side_run.CLAIM).write_text("999999999|Thu Jan  1 00:00:00 2001|prepare|prepare-1\n")
    assert side_run._claim(home, "recipe") == ""


def test_a_joint_matter_runs_each_client_and_a_finished_one_blocks_no_other(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER (item 6): keep one ending per row and the second client's chronology is answered with the first's."""
    home = _home(tmp_path)
    _capped(home)
    _route(monkeypatch, "delivered")
    _begun(home, monkeypatch)
    row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    monkeypatch.delenv(side_run.ENV)
    child, began = _sleeper(), []
    _popen(monkeypatch, lambda argv, **k: began.append(argv) or child)
    try:
        assert row_tools.run("recipe", ChronSeat(), home, ROW, ["chronology", "alpha"]).startswith("done ")
        assert row_tools.run("recipe", ChronSeat(), home, ROW, ["chronology", "-cruz"]) == "failed:no_client"
        assert row_tools.run("recipe", ChronSeat(), home, ROW, ["chronology", "cruz"]) == "started"
    finally:
        child.kill()
        child.wait()
    assert began[0][-4:] == [ROW, "--", "chronology", "cruz"]  # its words after --: a "-word" is never a flag


@pytest.mark.parametrize(
    "clients",
    [
        [("Dana Invented", "Invented"), ("Lionel Invented", "Invented")],
        [("Dana Invented", "Invented"), ("Lionel Invented-Other", "Invented-Other")],  # a surname beside its half
        [("Dana Invented Other", "Invented Other"), ("Lionel Invented-Other", "Invented-Other")],
    ],
)
def test_clients_who_share_a_surname_each_get_their_own_chronology(tmp_path: Path, monkeypatch, clients) -> None:
    """FALSIFIER: tell runs apart by the surname and the second client is answered with the first one's chronology."""
    home = _home(tmp_path)
    _capped(home)
    given = _route(monkeypatch, "delivered")
    seat = ChronSeat([{"name": n, "surname": s, "birth_date": ""} for n, s in clients])
    _begun(home, monkeypatch)
    first = row_tools.run("recipe-run", seat, home, ROW, ["chronology", "dana"])
    monkeypatch.delenv(side_run.ENV)
    child = _sleeper()
    _popen(monkeypatch, lambda *_a, **_k: child)
    try:
        assert row_tools.run("recipe", seat, home, ROW, ["chronology", "lionel"]) == "started"
        # while it runs, the other client is not told that this run is theirs
        (home / "recipe" / "recipe-1" / "ending").write_text("failed:invented")
        busy = row_tools.run("recipe", seat, home, ROW, ["chronology", "dana"])
        assert busy == "refused:recipe_running_for_another_client"
        (home / "recipe" / "recipe-1" / "ending").write_text(first)
    finally:
        child.kill()
        child.wait()
    monkeypatch.setenv(side_run.ENV, f"{ROW} recipe-2")
    second = row_tools.run("recipe-run", seat, home, ROW, ["chronology", "lionel"])
    monkeypatch.delenv(side_run.ENV)
    assert first.startswith("done ") and second.startswith("done ") and first != second
    assert [g["envelope"]["units"][0]["client_name"] for g in given] == [n for n, _s in clients]
    assert row_tools.run("recipe", seat, home, ROW, ["chronology", "dana"]) == first
    assert row_tools.run("recipe", seat, home, ROW, ["chronology", "lionel"]) == second
    status = row_tools.run("recipe", seat, home, ROW, ["status"])
    assert status == f"{clients[0][0].lower()} {first}; {clients[1][0].lower()} {second}"


def test_the_unit_is_the_cards_own_surname_and_names_match_word_for_word() -> None:
    seat = ChronSeat()
    (unit,) = row_recipe.units(seat, "m-1", ["cruz"])
    assert (unit["unit"], unit["surname"], unit["name_token"]) == ("del-invented-cruz",) + ("Del Invented Cruz",) * 2
    assert row_recipe.units(seat, "m-1", ["an"]) == "no_client"
    assert row_recipe.units(seat, "m-1", []) == "more_than_one_client_name_one"
    assert row_recipe.units(ChronSeat([{"name": "Solo Invented", "birth_date": ""}]), "m-1", []) == "client_no_surname"


def test_news_says_running_then_each_ending_once(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path)
    _capped(home)
    _route(monkeypatch, "needs_smd:invented_code", spent=0.5)
    _begun(home, monkeypatch)
    row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology", "alpha"])
    assert row_recipe.news([home]) == f"{ROW} invented alpha person failed:needs_smd:invented_code"
    assert row_recipe.news([home]) == ""
    child = _sleeper()
    try:
        side_run._write(home, child.pid, "recipe", "recipe-2", new=False)
        assert row_recipe.news([home]) == "running"
    finally:
        child.kill()
        child.wait()


def test_the_run_verbs_are_only_the_runs_a_starter_began(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER: let the lead call a -run verb and it runs the paid route attached, outside the claim and the ceiling."""
    from document_deliverables.seat.calls import seat_chron_task

    home = _home(tmp_path)
    _capped(home)
    monkeypatch.setattr(seat_chron_task, "run_chron", lambda *_a, **_k: pytest.fail("the lead ran the route"))
    assert (
        row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology"]) == "refused:recipe_run_is_started_by_recipe"
    )
    assert row_tools.run("prepare-run", ChronSeat(), home, ROW, []) == "refused:prepare_run_is_started_by_prepare"
    _begun(home, monkeypatch, "prepare")
    assert (
        row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology"]) == "refused:recipe_run_is_started_by_recipe"
    )


@pytest.mark.parametrize("how", ["switch", "case_home"])
def test_a_rehearsal_never_reaches_the_paid_route(tmp_path: Path, monkeypatch, how: str) -> None:
    """FALSIFIER: drop the rehearsal check and a rehearsed lead's recipe runs the walled worker on the firm's key."""
    from document_deliverables.support import rehearse_seat
    from document_deliverables.worker import worker_cli
    from document_deliverables.seat.calls import seat_chron_task

    home = _home(tmp_path)
    _capped(home)
    if how == "switch":
        monkeypatch.setenv(rehearse_seat.ENV, str(tmp_path))
    else:
        (tmp_path / rehearse_seat.MARKER).write_text("rh-invented\n")

    def never(*_a: Any, **_k: Any) -> None:
        pytest.fail("a rehearsal reached the paid route")

    _popen(monkeypatch, never)
    monkeypatch.setattr(seat_chron_task, "run_chron", never)
    monkeypatch.setattr(worker_cli, "walled", never)
    assert row_tools.run("recipe", ChronSeat(), home, ROW, ["chronology"]) == row_recipe.REHEARSAL
    monkeypatch.setenv(side_run.ENV, f"{ROW} recipe-1")
    assert row_tools.run("recipe-run", ChronSeat(), home, ROW, ["chronology"]) == row_recipe.REHEARSAL
    assert not (home / "worker-runs").exists()


def test_status_before_any_start_and_a_kind_with_no_recipe(tmp_path: Path) -> None:
    home = _home(tmp_path)
    assert row_tools.run("recipe", ChronSeat(), home, ROW, ["status"]) == "not_started"
    assert row_tools.run("recipe", ChronSeat(), home, ROW, ["memo"]).startswith("usage:")
