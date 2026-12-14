"""The quick pass picks right and its replays read right (2026-12-14). Invented ids, files and words only.

* A replay reads the firm's library as the seat holds it now, never a saved home's copy (a rehearsal's replay
  stopped ``help_base_not_short_form`` on the base its home kept): a runner-only home's base is replaced by the
  seat's, a sitting's home is laid out again by the lane's own code, and a library the seat could not give is
  the replay's input failure.
* A delivered records request rebuilt from its ledger row is planned from that envelope (the seat's own copy is
  wiped: ``plan_refused:no_envelope``).
* Seat ledger rows are tried first; hand work never outranks one.
* A candidate that ends on its inputs or at a fallback wall is followed by the next, up to three, and the best
  ending is the kind's result.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import readiness_entries, readiness_pick, readiness_quick, readiness_rebuild, readiness_replay
from workrunner_adapters import readiness_sweep, seat_job
from workrunner_adapters.readiness_disk import DISK_LOW
from workrunner_adapters.readiness_finder import Saved, rows_of

SAVED_BASE, TODAY_BASE = b"PK the base this home kept (invented)", b"PK the firm's base now (invented)"


def _library_seat(base: bytes, *, ok: bool = True) -> Any:
    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "library" and ok:
            (Path(args["base_dir"]) / "base.docx").write_bytes(base)
            return {"ok": True, "base": 1, "examples": 0}
        if op == "rules" and ok:
            Path(args["dest"]).write_text("1. Use the caption.\n", encoding="utf-8")
            return {"ok": True}
        return {"ok": False, "error": "library_unread"}

    return seat


def test_a_homes_saved_base_is_never_read_when_the_seats_library_was(tmp_path: Path) -> None:
    root, scratch = tmp_path / "home", tmp_path / "scratch"
    (root / "base").mkdir(parents=True)
    (root / "base" / "old.docx").write_bytes(SAVED_BASE)
    (root / "rules.txt").write_text("an old rule", encoding="utf-8")
    assert readiness_entries.todays_library(_library_seat(TODAY_BASE), seat_job.CHRONOLOGY, scratch) == "today"
    folders = readiness_entries._library(root, scratch)
    assert [p.read_bytes() for p in folders["firm_base"].iterdir()] == [TODAY_BASE]
    assert folders["rules"].read_text(encoding="utf-8") == "1. Use the caption.\n"
    # read again on a seat that cannot give it: the earlier read is not left standing as today's
    assert readiness_entries.todays_library(_library_seat(TODAY_BASE, ok=False), seat_job.CHRONOLOGY, scratch) == (
        "today_unread")  # fmt: skip
    assert readiness_entries._library(root, scratch)["firm_base"] == root / "base"


def test_a_library_the_seat_cannot_give_ends_the_replay_on_its_inputs(tmp_path: Path, monkeypatch: Any) -> None:
    from workrunner_adapters.tests.test_readiness_entries import STAND_IN, _chron_rehearsal

    monkeypatch.setattr(seat_job, "PACK_KINDS", STAND_IN)
    from workrunner_adapters import case_folder

    monkeypatch.setattr(case_folder, "PACK_KINDS", STAND_IN)
    db = _chron_rehearsal(tmp_path)
    (row,) = rows_of(db)
    line = readiness_replay.replay_runner(db, row.id, tmp_path / "replay", timeout_s=60,
                                          seat=_library_seat(TODAY_BASE, ok=False))  # fmt: skip
    assert line == {"ending": readiness_entries.LIBRARY_UNREAD}
    code = readiness_sweep.outcome(line, tmp_path / "replay")["code"]
    assert readiness_pick.input_failure({"outcome": "not_replayable", "code": code}) == code


def test_a_sitting_replay_copies_no_saved_inputs_only_the_kept_envelope(tmp_path: Path) -> None:
    saved, home = tmp_path / "saved", tmp_path / "home"
    (saved / "inputs" / "base").mkdir(parents=True)
    (saved / "inputs" / "base" / "old.docx").write_bytes(SAVED_BASE)
    (saved / "inputs" / ".ready").write_text("ready\n")
    (saved / "records-envelope.json").write_text("{}")
    readiness_replay.fresh_home(saved, home)
    assert not (home / "inputs").exists()  # the lane lays its inputs out again, the library with them
    assert (home / "records-envelope.json").is_file()


def test_a_rebuilt_records_envelope_reaches_the_seats_plan_read() -> None:
    planned: list[dict[str, Any]] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op in ("records_envelope", "kept_envelope"):
            return {"ok": False, "error": "not_queued"}
        if op == "ledger_row":
            return {"ok": True, "job_id": "01JREC", "matter_id": None, "requester": "a@firm.example",
                    "request_ref": "AAMkAGI2invented", "message_ref": "AAMkAGI2invented", "trigger": "request",
                    "ack": "turn", "state": "delivered"}  # fmt: skip
        if op == "request_text":
            return {"ok": True, "text": "please send the intake form for matter 24-0001", "subject": "Intake form"}
        if op == "records_plan":
            planned.append(args)
            return {"ok": True, "matter": {"id": "m-1", "number": "24-0001", "client": "Pat Example"}}
        return {"ok": False, "error": "no_such_op"}

    door = readiness_rebuild.RebuiltEnvelope(seat, "01JREC", {"job": "01JREC"}, "", revise=False, lane="records")
    env = door("records_envelope", {"job": "01JREC"})["job"]
    assert door.rebuilt == "from_record" and env["subject"] == "Intake form"
    assert door("records_plan", {"job": "01JREC", "dry": True})["ok"]
    assert planned == [{"job": "01JREC", "dry": True, "envelope": env}]


def test_seat_ledger_rows_come_first_and_hand_work_never_outranks_one() -> None:
    requests = [
        Saved("01JZ", "demand_letter", "runner_only", True, 900.0),  # hand work, the newest
        Saved("01JA", "demand_letter", "seat_ledger", False, 0.0, lane="demand"),
        Saved("01JB", "demand_letter", "seat_ledger", False, 0.0, lane="demand"),
    ]
    assert [s.job_id for s in readiness_quick.quick_pick(requests, "demand_letter")] == ["01JB", "01JA", "01JZ"]


def _quick(monkeypatch: Any, tmp_path: Path, endings: list[dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    """The quick pass of one kind over ``len(endings)`` candidates, each replay answered by the next ending."""
    ran: list[str] = []
    picks = [Saved(f"01J{n}", "memo", "seat_ledger", False, 0.0, lane="drafting") for n in range(len(endings))]

    def fake_try(kind: str, n: int, s: Saved, *_rest: Any) -> dict[str, Any]:
        ran.append(s.job_id)
        if endings[n - 1] is DISK:  # the run's disk fell below its floor before this replay
            return {"replays": [], DISK_LOW: True}
        return {"replays": [endings[n - 1]]}

    monkeypatch.setattr(readiness_quick, "_try", fake_try)
    monkeypatch.setattr(readiness_pick, "rebuildable", lambda s, seat: "")
    monkeypatch.setattr(readiness_pick, "coverage", lambda s, registry: (0, 1))
    monkeypatch.setattr(readiness_sweep, "kind_entry", lambda kind, head, swept, *_r: {"best": swept["replays"][0]})
    monkeypatch.setattr(readiness_sweep, "kind_gates", lambda *_a: {})
    p = readiness_sweep.Prepared({}, tmp_path / "r.json", picks, None, {}, ["memo"], tmp_path, 1e18)  # type: ignore[arg-type]
    got = readiness_quick.quick_kind("memo", {"load": {"state": "loaded"}}, picks, p, None, tmp_path, 10.0, None)
    return got, ran


WALL = {"outcome": "reached_fallback_wall", "code": "reached_fallback_wall:draft"}
#: A candidate whose replay found the disk below its floor (readiness_disk ``DISK_LOW``).
DISK: dict[str, Any] = {}
INPUTS = {"outcome": "not_replayable", "code": "missing_input:library_today"}
STOP = {"outcome": "stopped", "code": "help_work_failed"}


def test_a_wall_or_an_input_failure_moves_on_and_the_best_of_three_is_the_result(
    monkeypatch: Any, tmp_path: Path
) -> None:
    got, ran = _quick(monkeypatch, tmp_path, [INPUTS, WALL, WALL, STOP])
    assert ran == ["01J0", "01J1", "01J2"]  # three tried, the fourth never
    assert got["best"] == WALL and got["selection"]["picked"] == "01J1"
    assert [t["code"] for t in got["selection"]["tried"]] == [INPUTS["code"], WALL["code"], WALL["code"]]
    assert got["selection"]["skipped"]["not_tried:max_tries"] == 1


def test_a_stop_is_followed_by_the_next_candidate_and_stays_the_kinds_verdict(monkeypatch: Any, tmp_path: Path) -> None:
    got, ran = _quick(monkeypatch, tmp_path, [WALL, STOP, {"outcome": "reached_filing"}])
    assert ran == ["01J0", "01J1", "01J2"]  # the stop did not end the tries
    assert got["best"] == STOP and got["selection"]["picked"] == "01J1"  # nor did the pass after it outrank it


def test_a_pass_ends_the_tries(monkeypatch: Any, tmp_path: Path) -> None:
    got, ran = _quick(monkeypatch, tmp_path, [{"outcome": "reached_filing"}, STOP])
    assert ran == ["01J0"] and got["best"] == {"outcome": "reached_filing"}


def test_the_demand_shape_hand_work_with_no_coverage_ranks_below_ledger_rows_and_a_stop_moves_on(
    monkeypatch: Any, tmp_path: Path
) -> None:
    """The 12-14 demand sweep: a runner-only hand-work job covering 0 of 6 steps was picked over 11 seat ledger
    rows, tried alone, and stopped ``needs_smd:work_failed``. Ledger rows come first; a stop is followed by the
    next candidate, up to three."""
    requests = [Saved("01JHW", "demand_letter", "runner_only", True, 900.0)]
    requests += [Saved(f"01JL{n:02d}", "demand_letter", "seat_ledger", False, 0.0, lane="demand") for n in range(11)]
    order = [s.job_id for s in readiness_quick.quick_pick(requests, "demand_letter")]
    assert order[-1] == "01JHW" and len(order) == 12
    smd = {"outcome": "stopped", "code": "needs_smd:work_failed"}
    got, ran = _quick(monkeypatch, tmp_path, [smd, WALL, STOP, {"outcome": "reached_filing"}])
    assert ran == ["01J0", "01J1", "01J2"] and got["best"] == smd
    assert [t["code"] for t in got["selection"]["tried"]] == [smd["code"], WALL["code"], STOP["code"]]


@pytest.mark.parametrize("held", ["needs_smd:work_failed", "plan_refused:refused", "help_base_not_short_form",
                                  "deliver_refused_locally"])  # fmt: skip
def test_a_stop_a_live_job_ends_on_too_stays_the_jobs_own_after_an_unrelated_fallback(
    held: str, tmp_path: Path
) -> None:
    """No help request dates the stop to a step a fallback fed: it would happen live, so it is the job's verdict and
    can never be turned into a pass by a later candidate (review of #4623)."""
    line = {"ending": held, "fallback_steps": {"n": 2, "steps": {"transcribe": 1, "second-1": 1}},
            "fallback_marks": [[2.0, "transcribe"], [5.0, "second-1"]]}  # fmt: skip
    assert readiness_sweep.outcome(line, tmp_path) == {"outcome": "stopped", "code": held}


def test_a_real_stop_on_any_candidate_is_the_kinds_verdict_never_a_later_pass(monkeypatch: Any, tmp_path: Path) -> None:
    """Candidate 1 is fed a fallback at "pick" and then ends on its own refusal to deliver; candidate 2 would
    reach filing. The kind reads the stop."""
    line = {"ending": "deliver_refused_locally", "fallback_steps": {"n": 1, "steps": {"pick": 1}},
            "fallback_marks": [[1.0, "pick"]]}  # fmt: skip
    stop = readiness_sweep.outcome(line, tmp_path)
    assert stop == {"outcome": "stopped", "code": "deliver_refused_locally"}
    got, ran = _quick(monkeypatch, tmp_path, [stop, {"outcome": "reached_filing"}])
    assert got["best"] == stop and got["selection"]["picked"] == "01J0" and ran == ["01J0", "01J1"]
    tried = [(0, "pass", {"outcome": "reached_filing"}), (2, "stop", stop), (3, "wall", WALL)]
    assert readiness_quick._result(tried)[1] == "stop"  # whatever order they were tried in
    assert readiness_quick._result([(3, "wall", WALL), (0, "pass", {"outcome": "reached_filing"})])[1] == "pass"


def test_low_disk_after_an_earlier_candidate_gives_the_kind_no_verdict(monkeypatch: Any, tmp_path: Path) -> None:
    """Candidate 1 ends at a fallback wall, which alone would be the kind's result; candidate 2 finds the disk below
    its floor. The kind is untested: a low disk never yields a verdict, not even an earlier candidate's."""
    got, ran = _quick(monkeypatch, tmp_path, [WALL, DISK, STOP])
    assert ran == ["01J0", "01J1"] and got.get(DISK_LOW) is True
    assert "best" not in got and got["verdict"] == "untested" and got["selection"]["picked"] is None
    assert got["selection"]["skipped"][DISK_LOW] == 1


#: The chronology's stop on the firm's base, with the base the seat holds NOW failing the kind's own check.
BASE_REFUSED = {"ending": "help_base_not_short_form",
                "base": {"saved": "present=yes,docx=1,picks=no", "today": "present=yes,docx=1,picks=no"}}  # fmt: skip


def _base(saved: str, today: str) -> dict[str, Any]:
    return {"ending": "help_base_not_short_form", "base": {"saved": saved, "today": today}}


def test_a_base_the_seat_holds_now_that_fails_is_the_kinds_blocked_verdict(tmp_path: Path) -> None:
    """Every chronology would stop there today, live: a real stop with its own code, never a skip (review of #4623)."""
    got = readiness_sweep.outcome(dict(BASE_REFUSED), tmp_path)
    assert got["outcome"] == "stopped" and got["code"] == readiness_entries.BLOCKED_BASE, got
    assert not readiness_pick.input_failure(got) and readiness_quick._real(got)
    swept = {"replays": [{"outcome": "reached_filing"}, got]}
    assert readiness_sweep.blocked_of(swept) == "blocked:base_not_short_form"


def test_a_base_stop_the_replay_cannot_judge_is_its_input(tmp_path: Path) -> None:
    yes, no = "present=yes,docx=1,picks=yes", "present=yes,docx=1,picks=no"
    unread = readiness_sweep.outcome(_base(no, "unread"), tmp_path)
    unknown = readiness_sweep.outcome(_base(no, "present=yes,docx=1,picks=unknown"), tmp_path)
    differs = readiness_sweep.outcome(_base(no, yes), tmp_path)
    assert [g["code"] for g in (unread, unknown, differs)] == ["base_unread_today", "base_unread_today",
                                                               "base_saved_differs"]  # fmt: skip
    assert all(g["outcome"] == "not_replayable" and readiness_pick.input_failure(g) for g in (unread, unknown, differs))
    own = readiness_sweep.outcome(_base("present=no,docx=0,picks=no", yes), tmp_path)  # today's passes, none saved
    assert own == {"outcome": "stopped", "code": "help_base_not_short_form", "base": own["base"]}


def test_a_base_whose_check_cannot_run_reads_unknown_never_failing(tmp_path: Path, monkeypatch: Any) -> None:
    from packs.law_ca.chronology import short_form

    folder = tmp_path / "base"
    folder.mkdir()
    (folder / "base.docx").write_bytes(b"PK")

    def broken(_folder: Path) -> Any:
        raise KeyError("word/document.xml")

    monkeypatch.setattr(short_form, "choose_base", broken)
    assert readiness_entries.base_facts(folder) == "present=yes,docx=1,picks=unknown"


def test_the_chronology_shape_a_refused_base_is_the_verdict_with_ledger_rows_behind_it(
    monkeypatch: Any, tmp_path: Path
) -> None:
    """The sweep's shape (2026-12-14): one rehearsal-source pick that stops on the firm's base, ledger candidates
    available. The ledger rows are tried first; the base the seat holds today failing the kind's check is the kind's
    verdict, never turned into a pass by a later candidate."""
    requests = [
        Saved("01JRH", "memo", "rehearsal", False, 900.0),
        Saved("01JL1", "memo", "seat_ledger", False, 0.0, lane="drafting"),
        Saved("01JL2", "memo", "seat_ledger", False, 0.0, lane="drafting"),
    ]
    order = [s.job_id for s in readiness_quick.quick_pick(requests, "memo")]
    assert order[-1] == "01JRH" and set(order[:2]) == {"01JL1", "01JL2"}
    refused = readiness_sweep.outcome(dict(BASE_REFUSED), tmp_path)
    got, ran = _quick(monkeypatch, tmp_path, [refused, {"outcome": "reached_filing"}])
    assert ran == ["01J0", "01J1"] and got["best"]["code"] == "blocked:base_not_short_form"


def test_an_input_failure_that_reads_stopped_never_hides_a_later_pass(monkeypatch: Any, tmp_path: Path) -> None:
    """Review of #4623: an input code arriving as ``stopped`` was taken for the kind's real stop."""
    for ending in ("inputs_not_pulled", "kind_not_built:memo", "continue:envelope", "disk_low",
                   "replay_timeout:before_runner"):  # fmt: skip
        assert readiness_sweep.outcome({"ending": ending}, tmp_path)["outcome"] == "not_replayable", ending
    as_stopped = {"outcome": "stopped", "code": "inputs_not_pulled"}  # however it arrives
    assert readiness_quick._rank(as_stopped) == 4 and not readiness_quick._real(as_stopped)
    got, _ran = _quick(monkeypatch, tmp_path, [as_stopped, {"outcome": "reached_filing"}])
    assert got["best"] == {"outcome": "reached_filing"}
    got, ran = _quick(monkeypatch, tmp_path, [as_stopped, INPUTS, as_stopped])
    assert ran == ["01J0", "01J1", "01J2"] and got["verdict"] == "untested" and "best" not in got


def test_low_disk_keeps_a_completed_real_stop_and_makes_no_verdict_of_the_tail(
    monkeypatch: Any, tmp_path: Path
) -> None:
    got, ran = _quick(monkeypatch, tmp_path, [STOP, DISK, {"outcome": "reached_filing"}])
    assert ran == ["01J0", "01J1"] and got["best"] == STOP and got.get(DISK_LOW) is True


def test_the_records_shape_a_planners_missing_envelope_is_an_input_that_moves_on(
    monkeypatch: Any, tmp_path: Path
) -> None:
    """The 12-14 records sweep: a seat ledger row, its envelope rebuilt from its record, stopped
    ``plan_refused:no_envelope`` (the planner never saw it). With the envelope handed to the plan read that cannot
    recur on a seat that knows ``--envelope-stdin``; where it still does (or the seat's release does not know the
    read yet), it is the replay's input, never the job's verdict, and the next candidate is tried."""
    for ending in ("plan_refused:no_envelope", "plan_dry_read_unknown"):
        got = readiness_sweep.outcome({"ending": ending, "envelope": "from_record"}, tmp_path)
        assert got == {"outcome": "not_replayable", "code": ending}, got
        assert readiness_pick.input_failure(got) == ending
    no_env = readiness_sweep.outcome({"ending": "plan_refused:no_envelope"}, tmp_path)
    got, ran = _quick(monkeypatch, tmp_path, [no_env, {"outcome": "reached_filing"}])
    assert ran == ["01J0", "01J1"] and got["best"] == {"outcome": "reached_filing"}
    assert got["selection"]["skipped"]["plan_refused:no_envelope"] == 1
