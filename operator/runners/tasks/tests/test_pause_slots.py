"""A pause holds the runs the seat queues for the firm's workspace: while the client has the Operator paused a waiting
run is offered to nobody and taken by nobody, and once the pause lifts it is taken once.

Over the real kind gate, kinds, take and broker, with the rows they write read by the real ops machine pickup
(document_deliverables/pickup/candidates.py). Every matter, name and word is made up (the kits' own)."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from negotiation_ws_kit import both, event
from test_litigation_workspace import seat as litigation_seat  # noqa: F401 - the litigation seat fixture, which pytest finds by name
from test_negotiation_give_way import OFFER, Watch

from tasks import task_notes, work_kind_proof, negotiation_work_kind, workspace_take
from tasks.litigation import workspace_task as litigation_task
from workspace_broker import work_kind_take, negotiation_verbs
from workspace_broker.tests import test_litigation_verbs as lv

pytestmark = pytest.mark.usefixtures("real_work_kind_gate")
CANDIDATES = Path(__file__).resolve().parents[3] / "document_deliverables" / "pickup" / "candidates.py"
STOPS = ["HARD_STOP", "unreadable"]


def stop(work_kind, level: str) -> None:
    """The seat's persisted stop, as the Pause button leaves it (``unreadable``: a file that is no database)."""
    db = Path(work_kind.sticky_db)
    db.unlink(missing_ok=True)
    if level == "unreadable":
        db.write_bytes(b"not a database" * 100)
        return
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE sticky_stop_state (level TEXT)")
    conn.execute("INSERT INTO sticky_stop_state VALUES (?)", (level,))
    conn.commit()
    conn.close()


def close_route(work_kind, key: str) -> None:
    """The seat's own route for this kind closed, the firm's workspace takes it: how a seat's file says it."""
    doc = {
        "schema": 1,
        "lanes": {},
        "revoked": [{"key": key, "why": "the workspace runs it", "taken_by": "workrunner"}],
    }
    (Path(work_kind.run_dir) / work_kind_proof.AUTHORED_NAME).write_text(yaml.safe_dump(doc))


def offered(tmp: Path, rows: list[dict], kind: str) -> list[str]:
    """The tasks the ops machine's pickup would start, an hour after these audit rows were written."""
    ws = {"app": "ops-x", "seat_app": "hermes-x", "finisher": {"enabled_kinds": []}}
    ws["workrunner"] = {"enabled_kinds": [kind]}
    (tmp / "ws.json").write_text(json.dumps({"workspaces": {"x": ws}}))
    (tmp / "rows").mkdir(exist_ok=True)
    stamped = [{**r, "ts": f"2031-03-04T11:00:{n:02d}Z"} for n, r in enumerate(rows)]
    (tmp / "rows" / "x.json").write_text(json.dumps(stamped))
    argv = [sys.executable, str(CANDIDATES), "--workspaces", str(tmp / "ws.json"), "--rows-dir", str(tmp / "rows")]
    done = subprocess.run([*argv, "--now", "2031-03-04T12:00:00Z"], capture_output=True, text=True, check=True)  # noqa: S603 - this interpreter, the script under test and temp paths; no shell
    return [line.split("\t")[3] for line in done.stdout.splitlines()]


@pytest.fixture
def seat(tmp_path, monkeypatch) -> Watch:
    made = Watch(tmp_path, monkeypatch)
    close_route(made.work_kind, "negotiation-watch")
    return made


def ticks(work_kind, n: int = 3) -> None:
    for _ in range(n):
        assert work_kind.tick() is None


def test_the_two_sides_name_the_pause_alike():
    assert negotiation_verbs.HEARTBEAT == f"{negotiation_work_kind.NegotiationWorkKind.HEARTBEAT}.json"
    assert work_kind_take.note_kind("queued", "queued", {"reason": ""}, {"reason": work_kind_proof.SEAT_PAUSED}) is None


@pytest.mark.parametrize("level", STOPS)
def test_a_slot_due_while_paused_waits_and_is_taken_and_entered_once_after(seat, tmp_path, capsys, level):
    stop(seat.work_kind, level)
    task = seat.fire(7)["task_id"]
    ticks(seat.work_kind)
    assert seat.row(task)["state"] == "queued" and (seat.queue / f"{task}.json").is_file()
    assert offered(tmp_path, seat.client.audit, "negotiation_offers") == []
    with pytest.raises(workspace_take.Paused):
        seat.take(task)
    assert seat.sb.writes == [] and seat.wakes() == [] and seat.owed() == [] and seat.pages() == []

    stop(seat.work_kind, "OK")
    ticks(seat.work_kind)
    assert offered(tmp_path, seat.client.audit, "negotiation_offers") == [task]
    assert seat.client.audit_types().count("NEGOTIATION_TASK_KIND_HELD") == 1
    seat.take(task)
    with pytest.raises(workspace_take.Already):
        seat.take(task)
    rec = seat.record(task, seat.plan(task, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    assert seat.enter(task, rec, capsys)[0] == workspace_take.DONE
    assert len(seat.sb.writes) == 1 and len(seat.notices(task)) == len(seat.wakes()) == 1
    assert seat.owed() == []


def test_every_later_slot_of_a_long_pause_leaves_the_first_one_waiting_and_tells_smd_nothing(seat, tmp_path):
    """FALSIFIER: let a paused run give way as a stuck one does, and SMD gets one item for each slot of the pause."""
    stop(seat.work_kind, "HARD_STOP")
    task = seat.fire(7)["task_id"]
    ticks(seat.work_kind)
    for day in (8, 9, 10):
        assert seat.fire(day)["accepted"] is False
        ticks(seat.work_kind)
    assert seat.row(task)["state"] == "queued" and seat.owed() == [] and seat.pages() == []
    stop(seat.work_kind, "OK")
    ticks(seat.work_kind)
    assert offered(tmp_path, seat.client.audit, "negotiation_offers") == [task]
    # The pause is over: one nobody takes gives way to the next slot as before.
    assert seat.fire(11)["accepted"] is True and seat.row(task)["state"] == "failed" and len(seat.owed()) == 1


def test_a_slot_offered_just_before_the_pause_is_not_taken_during_it(seat):
    task = seat.fire(7)["task_id"]
    ticks(seat.work_kind)
    stop(seat.work_kind, "HARD_STOP")
    said = workspace_take.run(seat.work_kind, lambda _d: seat.take(task), None)
    assert said == workspace_take.REFUSED and seat.row(task)["state"] == "queued"
    stop(seat.work_kind, "OK")
    seat.take(task)
    assert seat.row(task)["state"] == "running"


@pytest.mark.parametrize("level", ["OK", "WARN", "SOFT_STOP", None])
def test_only_a_pause_holds_a_slot(seat, tmp_path, level):
    if level:
        stop(seat.work_kind, level)
    task = seat.fire(7)["task_id"]
    ticks(seat.work_kind)
    assert offered(tmp_path, seat.client.audit, "negotiation_offers") == [task]


@pytest.mark.parametrize("level", STOPS)
def test_a_litigation_run_the_seat_queues_waits_the_same_way(litigation_seat, tmp_path, monkeypatch, level):
    broker, work_kind, db = litigation_seat
    close_route(work_kind, "litigation-status")
    pages: list[str] = []
    monkeypatch.setattr(task_notes, "tell", lambda _d, task_id, **_k: pages.append(task_id))

    def rows() -> list[dict]:
        return [{"action_type": t, "metadata": json.dumps(m)} for t, m in lv.audit_rows(db)]

    stop(work_kind, level)
    task = lv.submit(broker, message_ref="<req-9@mail.firm.example>")["task_id"]
    ticks(work_kind)
    assert offered(tmp_path, rows(), "litigation_status") == [] and pages == []
    with pytest.raises(workspace_take.Paused):
        workspace_take.take(work_kind, task, by="workrunner", b=litigation_task.BINDING)
    assert broker.litigation._db.read(task)["state"] == "queued"

    stop(work_kind, "OK")
    ticks(work_kind)
    assert offered(tmp_path, rows(), "litigation_status") == [task] and pages == [task]
    workspace_take.take(work_kind, task, by="workrunner", b=litigation_task.BINDING)
    assert broker.litigation._db.read(task)["state"] == "running"
    ticks(work_kind)
    assert pages == [task]


def test_a_run_already_taken_is_not_gone_on_with_during_a_pause_and_is_after(seat):
    """A program started again, or asking whether it may go on, is told of the pause; the run stays its own."""
    task = seat.fire(7)["task_id"]
    ticks(seat.work_kind)
    seat.take(task)
    stop(seat.work_kind, "HARD_STOP")
    with pytest.raises(workspace_take.Paused):
        seat.take(task)
    assert seat.row(task)["state"] == "running" and seat.owed() == []
    stop(seat.work_kind, "OK")
    with pytest.raises(workspace_take.Already):
        seat.take(task)


@pytest.mark.parametrize("level", STOPS)
def test_a_taken_run_keeps_its_place_through_three_slots_of_a_pause_and_is_entered_once_after(seat, capsys, level):
    """FALSIFIER: exempt only a run nobody was offered, and the first slot of the pause ends the taken one: SMD gets an
    item and the same offer is read, and paid for, again by the next run."""
    task = seat.fire(7)["task_id"]
    ticks(seat.work_kind)
    seat.take(task)
    rec = seat.record(task, seat.plan(task, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(task, rec, capsys)
    stop(seat.work_kind, level)
    ticks(seat.work_kind)
    before = seat.row(task)
    for day in (8, 9, 10):
        assert seat.fire(day)["accepted"] is False
        ticks(seat.work_kind)
        assert seat.enter(task, rec, capsys, dry=dry)[0] == workspace_take.PARTWAY
    assert (seat.row(task)["state"], seat.row(task)["reason"]) == (before["state"], before["reason"])
    assert seat.owed() == [] and seat.pages() == [] and seat.sb.writes == []

    stop(seat.work_kind, "OK")
    ticks(seat.work_kind)
    assert seat.enter(task, rec, capsys, dry=dry)[0] == workspace_take.DONE
    assert len(seat.sb.writes) == 1 and len(seat.notices(task)) == 1 and seat.owed() == []
    assert seat.fire(11)["accepted"] is True


def test_a_run_offered_and_not_yet_taken_keeps_its_place_too(seat):
    task = seat.fire(7)["task_id"]
    ticks(seat.work_kind)
    stop(seat.work_kind, "HARD_STOP")
    for day in (8, 9, 10):
        ticks(seat.work_kind)
        assert seat.fire(day)["accepted"] is False
    assert seat.row(task)["state"] == "queued" and seat.owed() == []
    stop(seat.work_kind, "OK")
    seat.take(task)


@pytest.mark.parametrize("said", ["not paused", "nothing", "long ago", "no JSON", "a list"])
def test_a_stuck_run_gives_way_as_before_unless_the_seat_says_now_that_it_is_paused(seat, said):
    task = seat.fire(7)["task_id"]
    seat.take(task)
    beat = seat.queue.parent / negotiation_verbs.HEARTBEAT
    if said == "not paused":
        ticks(seat.work_kind)
    elif said == "long ago":
        stop(seat.work_kind, "HARD_STOP")
        ticks(seat.work_kind)
        old = time.time() - work_kind_take.HEARTBEAT_FRESH_S - 1
        os.utime(beat, (old, old))
    elif said != "nothing":
        beat.write_text({"no JSON": "{", "a list": "[1]"}[said])
    assert seat.fire(8)["accepted"] is True
    assert seat.row(task)["state"] == "failed" and seat.row(task)["reason"].startswith("gave_way: ")
    assert len(seat.owed()) == len(seat.pages()) == 1
