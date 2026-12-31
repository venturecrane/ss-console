"""An idle pass of the negotiation watch costs the same however many old runs its folder holds, so its tick stays
fresh, and a watch that really stopped still goes stale. A finished run's saved plan lists every file of every open
matter; kept, every look read it again (2026-12-31). Made-up matters, files and words only (``negotiation_ws_kit``).
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from records_contract import both_names

from negotiation_ws_kit import M1, both, event
from test_negotiation_give_way import OFFER, Killed, Watch, cut_short, emails, lose_the_delivered_answer, seat  # noqa: F401 - ``seat`` is the fixture

from tasks import arrivals, task_lock, task_state, workspace_take, workspace_write as ww

FILES = 3000
CHECKS = Path(__file__).resolve().parents[3] / "templates" / "seat-checks.sh"


def many_files(seat: Watch) -> None:
    """A matter of many files the watch has seen before, with the one new offer."""
    for n in range(FILES):
        seat.sb.add_file(f"old{n}", "Intake", b"intake", "2026-09-01T00:00:00Z", ext=".pdf")
    seen = [f for f in seat.sb.files[M1] if f["id"] != "f1"]
    arrivals.commit("negotiation", M1, seen, data=seat.state)


def finished(seat: Watch, capsys: Any) -> str:
    """One run entered and delivered by the real confirm."""
    task = seat.taken(7)
    rec = seat.record(task, seat.plan(task, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    assert seat.enter(task, rec, capsys)[0] == ww.DONE
    return task


def copies(seat: Watch, task: str, n: int) -> None:
    for i in range(n):
        shutil.copytree(seat.work_kind.task_dir(task), seat.work_kind.tasks / f"01OLD{i:021d}")


def read_in_a_pass(seat: Watch, monkeypatch: pytest.MonkeyPatch) -> int:
    """The bytes of saved state one pass reads."""
    read, real = [0], both_names.read_json

    def counted(path: Path) -> Any:
        read[0] += path.stat().st_size
        return real(path)

    with monkeypatch.context() as m:
        m.setattr(both_names, "read_json", counted)
        seat.work_kind.tick()
    return read[0]


def test_old_finished_runs_do_not_make_a_pass_longer(seat, capsys, monkeypatch) -> None:
    """FALSIFIER: keep the finished plan, and every pass reads it eight times for each run in the folder."""
    many_files(seat)
    task = finished(seat, capsys)
    size = (seat.work_kind.task_dir(task) / "daemon.json").stat().st_size
    assert size > 50 * FILES  # the plan is in it: these are the folders a seat already holds
    copies(seat, task, 12)
    seat.work_kind._spend_swept_at = seat.work_kind.clock()  # the hourly spend sweep has its own reads
    first = read_in_a_pass(seat, monkeypatch)
    assert first < 13 * 3 * size  # the pass that drops the plans reads each of them twice, not at every look
    assert read_in_a_pass(seat, monkeypatch) < size  # all thirteen, at every look, for less than one plan
    for path in seat.work_kind.tasks.iterdir():
        st = seat.work_kind._daemon_state(path.name)
        assert "plan" not in (st.get(ww.WRITING) or {})
    assert len(seat.notices(task)) == 1 and len(seat.sb.writes) == 1


def test_a_finished_run_without_its_plan_still_answers_its_confirm_run_again(seat, capsys) -> None:
    task = seat.taken(7)
    rec = seat.record(task, seat.plan(task, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(task, rec, capsys)
    assert seat.enter(task, rec, capsys, dry=dry)[0] == ww.DONE
    seat.work_kind.wipe_expired()
    held = seat.work_kind._daemon_state(task)
    assert "plan" not in held[ww.WRITING] and ww.busy(held) == ""
    code, said = seat.enter(task, rec, capsys, dry=dry)
    assert (code, said["already"]) == (ww.DONE, True) and seat.work_kind._daemon_state(task) == held
    assert len(seat.sb.writes) == 1 and len(seat.notices(task)) == 1 and len(emails(seat, task)) == 1


def test_a_run_cut_short_keeps_its_plan_until_the_later_slot_has_it_finished(seat, capsys, monkeypatch) -> None:
    """FALSIFIER: drop an unfinished write's plan, and the second offer is never entered."""
    old, _rec, _dry, down = cut_short(seat, capsys, monkeypatch)
    seat.work_kind.wipe_expired()
    assert seat.work_kind._daemon_state(old)[ww.WRITING]["plan"]["matters"]
    down["on"] = False
    assert seat.fire(8)["accepted"] is False
    seat.work_kind._later_slot_came()
    assert seat.row(old)["state"] == "delivered" and len(seat.sb.writes) == 2 and len(seat.notices(old)) == 2
    seat.work_kind.wipe_expired()
    assert set(seat.work_kind._daemon_state(old)[ww.WRITING]) == {"digest"}


def test_a_delivered_run_whose_emails_are_not_asked_for_keeps_its_plan(seat, capsys, monkeypatch) -> None:
    """FALSIFIER: take a delivered row for a finished write, and its email is never sent."""
    task = seat.taken(7)
    rec = seat.record(task, seat.plan(task, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    lose_the_delivered_answer(seat, monkeypatch)
    assert seat.enter(task, rec, capsys)[0] == ww.PARTWAY
    seat.work_kind.wipe_expired()
    st = seat.work_kind._daemon_state(task)
    assert seat.row(task)["state"] == "delivered" and ww.WRITTEN not in st and st[ww.WRITING]["plan"]["matters"]
    assert emails(seat, task) == []
    monkeypatch.setattr(seat.client.verbs, "_now", lambda: datetime(2026, 12, 7, 20, tzinfo=timezone.utc))
    seat.work_kind.tick()
    seat.work_kind.tick()
    assert len(emails(seat, task)) == 1 and len(seat.sb.writes) == 1
    assert "plan" not in seat.work_kind._daemon_state(task)[ww.WRITING]


def test_a_state_the_release_before_wrote_is_dropped_too(seat, capsys) -> None:
    """A release before the stored names moved wrote the names before (``json.dumps(st, indent=1)``), the plan with them."""
    task = finished(seat, capsys)
    path, held = seat.work_kind.task_dir(task) / "daemon.json", seat.work_kind._daemon_state(task)
    assert held["work_kind_key"] and held[ww.WRITING]["plan"]
    raw = json.dumps(held, indent=1)
    for name, was in both_names.FIELDS.items():
        raw = raw.replace(f'"{name}": ', f'"{was}": ')
    path.write_text(raw, encoding="utf-8")
    assert both_names.FIELDS["work_kind_key"] in json.loads(raw) and seat.work_kind._daemon_state(task) == held
    seat.work_kind.tick()
    after = seat.work_kind._daemon_state(task)
    assert after[ww.WRITING] == {"digest": held[ww.WRITTEN]} and after["work_kind_key"] == held["work_kind_key"]
    assert {k: v for k, v in after.items() if k in held and k != ww.WRITING} == {
        k: v for k, v in held.items() if k != ww.WRITING
    }


def test_a_drop_cut_off_leaves_the_state_before_and_is_made_under_the_tasks_lock(seat, capsys, monkeypatch) -> None:
    task = finished(seat, capsys)
    path = seat.work_kind.task_dir(task) / "daemon.json"
    before, whole = path.read_bytes(), []

    def dies(part: Path, _target: Path) -> None:
        whole.append(json.loads(part.read_text(encoding="utf-8"))[ww.WRITING])
        fd = os.open(path.parent / task_lock.NAME, os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
        raise Killed

    with monkeypatch.context() as m, pytest.raises(Killed):
        m.setattr(task_state.Path, "replace", dies)
        ww.drop_finished_plan(seat.work_kind, task, seat.work_kind._daemon_state(task))
    assert path.read_bytes() == before and whole == [{"digest": json.loads(before)[ww.WRITTEN]}]
    assert ww.drop_finished_plan(seat.work_kind, task, seat.work_kind._daemon_state(task))
    assert "plan" not in seat.work_kind._daemon_state(task)[ww.WRITING]


def test_a_plan_another_run_holds_is_dropped_at_the_next_pass(seat, capsys) -> None:
    task = finished(seat, capsys)
    seat.work_kind._spend_swept_at = seat.work_kind.clock()  # the hourly spend sweep is not what is looked at
    fd = os.open(seat.work_kind.task_dir(task) / task_lock.NAME, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        seat.work_kind.wipe_expired()  # it neither waits nor raises
        assert "plan" in seat.work_kind._daemon_state(task)[ww.WRITING]
    finally:
        os.close(fd)
    seat.work_kind.wipe_expired()
    assert "plan" not in seat.work_kind._daemon_state(task)[ww.WRITING]


def test_a_run_closed_too_late_to_answer_drops_its_plan_too(seat, capsys, monkeypatch) -> None:
    old, _rec, _dry, _down = cut_short(seat, capsys, monkeypatch)
    row = {"state": "delivered", "updated_at": "2026-01-01T00:00:00Z", "reply_sent_at": "2026-01-01T00:00:01Z"}
    assert workspace_take.settled(seat.work_kind, old, row)
    seat.work_kind.wipe_expired()
    assert "plan" not in seat.work_kind._daemon_state(old)[ww.WRITING]


#: The seat's own list of checks, run with every check but the watch's tick passed over; ``stat`` as the seat has it.
ONE_CHECK = r"""
for verb in check_script check_idle check_vendor check_vendor_strict check_note check_broken check_file check_report check_lever; do
  eval "$verb() { :; }"
done
kind_authored() { :; }; kind_runs() { :; }; any_kind_runs() { :; }
stat() { "$PYTHON" -c 'import os,sys; print(int(os.stat(sys.argv[1]).st_mtime))' "$3"; }
check() { [ "$1" = negotiation-kind-ticking ] || return 0; if eval "$2"; then echo ok; else echo stale; fi; }
EXPECTED_HERMES_SHA=0 APP_NAME=example
source "$1"
seat_checks
"""


def ticking(seat: Watch) -> bool:
    root = seat.work_kind.run_dir.parent / "seat-root"
    (root / "run").mkdir(parents=True, exist_ok=True)
    if not (root / "run/smd-tasks").exists():
        (root / "run/smd-tasks").symlink_to(seat.work_kind.run_dir)
    env = {"PATH": "/usr/bin:/bin", "PYTHON": sys.executable, "SEAT_ROOT": str(root)}
    ran = subprocess.run(  # noqa: S603 - the repo's own self-check script, run as the seat runs it
        ["bash", "-c", ONE_CHECK, "one", str(CHECKS)], env=env, capture_output=True, text=True, check=True
    )
    assert ran.stdout in ("ok\n", "stale\n"), ran.stdout + ran.stderr
    return ran.stdout == "ok\n"


def test_a_watch_that_stopped_still_fails_the_self_check(seat, monkeypatch) -> None:
    """FALSIFIER: touch the tick before a pass's work, and a watch that gets nowhere reads as well."""
    seat.work_kind.tick()
    assert ticking(seat)
    tick = seat.work_kind.run_dir / "negotiation-tick"
    long_ago = time.time() - 91
    os.utime(tick, (long_ago, long_ago))
    assert not ticking(seat)  # the thread is gone: nothing writes it again

    def stuck() -> None:
        raise RuntimeError("the pass gets nowhere")

    monkeypatch.setattr(seat.work_kind, "_later_slot_came", stuck)
    turns = iter([False, True, True])
    seat.work_kind.run_forever(lambda: next(turns, True), 0)
    assert not ticking(seat)  # alive, and every pass fails before it ends


def test_the_plan_is_what_made_the_state_large(seat, capsys) -> None:
    """What a finished run keeps does not grow with the firm's files."""
    many_files(seat)
    task = finished(seat, capsys)
    seat.work_kind.wipe_expired()
    assert len(json.dumps(seat.work_kind._daemon_state(task))) < 5000
