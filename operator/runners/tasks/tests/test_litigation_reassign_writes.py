"""What the review of the yes and the writes put to the move, one test an input (2026-12-28): the real broker, the real
runner and the real kind report on the fake firm of ``test_litigation_reassign_yes``. Every name, number and id is
invented."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace
from typing import Any

import pytest

from document_deliverables.seat.wire.broker_client import BrokerError
from document_deliverables.seat.wire.workspace_seat import SeatNotPermitted
from reassign_testkit import (
    DANA,
    OTHER,
    PAT,
    Vendor,
    again,
    assignees,
    assisting,
    attendees,
    eid,
    make_run,
    mid,
    tid,
    verdict,
    world,
)
from test_litigation_reassign_yes import (  # noqa: F401 - pytest finds the imported fixtures by name
    ADMIN,
    ALL,
    LOPEZ,
    LOPEZ_ASKED,
    MOVE_ALL,
    SECOND,
    Firm,
    firm,
    seat,
    tag,
    who,
)
from core.knowledge_base import pending_rule_store
from workspace_broker import litigation_asks
from workspace_broker.establishment import EstablishmentValidationError


class Killed(BaseException):
    """The process stopped here."""


def go(firm: Firm, email: str) -> dict[str, Any]:
    """A yes whose end was never recorded: the claim, then the tool. The tool alone when the act is not open."""
    if litigation_asks.is_open(firm.held(email)):
        firm.claim(email)
    return firm.go(email)


def moves(firm: Firm) -> list[dict[str, Any]]:
    conn = sqlite3.connect(firm.db)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM litigation_tasks WHERE json_extract(reassign_json, '$.approved') IS NOT NULL")
    return [dict(r) for r in rows]


def audited(firm: Firm, action: str) -> dict[str, Any]:
    conn = sqlite3.connect(firm.db)
    rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type=? ORDER BY rowid", (action,)).fetchall()
    return json.loads(rows[-1][0])


def record(firm: Firm, task: str, state: str, **fields: Any) -> dict[str, Any]:
    req = {"action": "litigation_task_record", "task_id": task, "state": state, "fields": fields}
    return firm.broker.handle(req, peer_pid=1, peer_uid=0)


def queued_but_not_closed(firm: Firm, monkeypatch: pytest.MonkeyPatch) -> str:
    """The broker stopped after the move was queued and before its list was closed; the list's email."""
    email = firm.list_for(MOVE_ALL, ALL)
    with monkeypatch.context() as m:
        m.setattr(litigation_asks, "end", lambda *_a, **_k: (_ for _ in ()).throw(Killed()))
        with pytest.raises(Killed):
            go(firm, email)
    assert firm.task(firm.first)["state"] == "held"
    return email


# ---- one yes, one move -----------------------------------------------------------------------


def test_one_yes_never_moves_twice(firm: Firm, monkeypatch) -> None:
    email = queued_but_not_closed(firm, monkeypatch)
    (task,) = moves(firm)
    assert go(firm, email)["task_id"] == task["id"]
    firm.run(task["id"])
    firm.vendor.w["matters"][mid(1)][0]["personAssistingStaffId"] = PAT  # given back on purpose
    assert go(firm, email) == {
        "ok": True, "accepted": True, "task_id": task["id"], "state": "delivered", "report": "reassign",
    }  # fmt: skip
    assert len(moves(firm)) == 1 and assisting(firm.vendor, mid(1)) == PAT


def test_the_database_holds_one_task_for_a_yes(firm: Firm) -> None:
    out = firm.yes(firm.list_for(MOVE_ALL, ALL))
    ask = firm.task(out["task_id"])["answers_ask"]
    conn = sqlite3.connect(firm.db)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE litigation_tasks SET answers_ask=? WHERE id=?", (ask, firm.first))


def test_a_list_whose_move_is_queued_never_ends_as_unanswered(firm: Firm, monkeypatch) -> None:
    queued_but_not_closed(firm, monkeypatch)
    now = litigation_asks.time.time() + 86_401
    for m in (litigation_asks, pending_rule_store):
        monkeypatch.setattr(m.time, "time", lambda: now)
    firm.call("establish_pending", sender=ADMIN, for_administrator=True)
    firm.ask(MOVE_ALL, ALL)  # any ask settles the lists first
    assert firm.task(firm.first)["close_reason"] == litigation_asks.ENDED["approved"]


@pytest.mark.parametrize("lost", ["the commit", "the audit row"])
def test_a_no_after_the_move_is_queued_is_refused(firm: Firm, monkeypatch, lost: str) -> None:
    """A tool that failed after it queued the move says it did nothing: the broker records the act done."""
    email = firm.list_for(MOVE_ALL, ALL)
    if lost == "the commit":
        assert go(firm, email)["accepted"] is True
    else:
        verbs = firm.broker.litigation
        with monkeypatch.context() as m:
            locked = sqlite3.OperationalError("database is locked")
            m.setattr(verbs, "_audit_submitted", lambda *_a, **_k: (_ for _ in ()).throw(locked))
            run = firm.claim(email)
            with pytest.raises(sqlite3.OperationalError):
                firm.go(email)
        assert firm.commit(email, run, "not_done") == "done"
    with pytest.raises(EstablishmentValidationError):
        firm.no(email)
    assert firm.held(email)["declined_at"] is None and len(moves(firm)) == 1
    firm.ask(MOVE_ALL, ALL)
    assert firm.task(firm.first)["close_reason"] == litigation_asks.ENDED["approved"]


def test_a_yes_taken_before_its_tool_runs_still_moves(firm: Firm) -> None:
    """The seat takes the act, then runs the tool: a taken act is under way, not over."""
    email = firm.list_for(MOVE_ALL, ALL)
    firm.claim(email)
    litigation_asks.settle(firm.broker)
    assert firm.task(firm.first)["state"] == "held"
    assert firm.go(email)["accepted"] is True
    assert firm.task(firm.first)["close_reason"] == litigation_asks.ENDED["approved"]


def test_no_move_is_queued_for_an_act_nobody_took(firm: Firm) -> None:
    out = firm.go(email := firm.list_for(MOVE_ALL, ALL))
    assert out["accepted"] is False and "no longer open" in out["reason"] and moves(firm) == []
    assert firm.task(firm.first)["state"] == "held" and litigation_asks.is_open(firm.held(email))


def test_a_refused_move_opens_the_act_again_and_a_second_yes_moves(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    yaml = firm.broker.customer_path
    on = yaml.read_text()
    yaml.write_text(on.replace("staff_reassignment: 'enabled'", "staff_reassignment: 'disabled'"))
    out = firm.yes(email)
    assert out["accepted"] is False and moves(firm) == []
    assert firm.task(firm.first)["state"] == "held" and litigation_asks.is_open(firm.held(email))
    yaml.write_text(on)
    assert firm.yes(email)["accepted"] is True and firm.held(email)["act_state"] == "done"


def test_a_yes_to_a_move_that_stopped_says_it_stopped(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    firm.vendor.stuck = {mid(1)}
    assert firm.run(firm.yes(email)["task_id"])["reason"].startswith("readback_mismatch")
    out = go(firm, email)
    assert out["accepted"] is False and "its move stopped before it finished; SMD has it" in out["reason"]


def test_a_yes_to_a_declined_list_is_never_answered_with_another_lists_move(firm: Firm) -> None:
    first = firm.yes(firm.list_for(MOVE_ALL, ALL))["task_id"]
    record(firm, first, "running")
    record(firm, first, "failed", reason="unexpected: the seat went away")
    again_ = firm.list_for(MOVE_ALL, ALL)  # word for word the same list
    firm.no(again_)
    out = go(firm, again_)
    assert out["accepted"] is False and "no longer open" in out["reason"] and len(moves(firm)) == 1


# ---- which move may start --------------------------------------------------------------------


def test_a_move_queued_before_moves_waited_for_a_yes_never_starts(firm: Firm) -> None:
    task = firm.ask(MOVE_ALL, ALL)["task_id"]
    conn = sqlite3.connect(firm.db)
    spec = json.loads(firm.task(task)["reassign_json"])
    old = {k: v for k, v in spec.items() if k not in ("approved", "leave", "keep_to")}
    conn.execute("UPDATE litigation_tasks SET reassign_json=? WHERE id=?", (json.dumps(old), task))
    conn.commit()
    for _ in range(2):
        with pytest.raises(ValueError, match="nobody was shown its list"):
            record(firm, task, "running")
    row = firm.task(task)
    assert row["state"] == "failed" and row["reason"].startswith("envelope_invalid: ")
    told = conn.execute("SELECT metadata FROM audit_log WHERE action_type='DELIVERY_PROOF_FAILED'").fetchall()
    assert [json.loads(m)["code"] for (m,) in told] == ["task_stopped"]  # SMD is told once
    with pytest.raises(ValueError, match="nobody was shown its list"):
        firm.broker.handle(
            {"action": "litigation_task_resume", "task_id": task, "reason": "again"}, peer_pid=1, peer_uid=0
        )
    assert firm.ask(MOVE_ALL, ALL)["accepted"] is True  # and nothing waits behind it


@pytest.mark.parametrize("answers", [True, False])
def test_the_seat_ends_such_a_move_and_tries_it_again_only_if_the_broker_was_away(
    firm: Firm, monkeypatch, answers: bool
) -> None:
    task = firm.ask(MOVE_ALL, ALL)["task_id"]
    work_kind = firm.work_kind
    work_kind.task_dir(task).mkdir(parents=True)
    spec = {k: v for k, v in json.loads(firm.task(task)["reassign_json"]).items() if k != "approved"}
    (work_kind.task_dir(task) / "envelope.json").write_text(json.dumps({"report": "reassign", "reassign": spec}))
    if answers:
        conn = sqlite3.connect(firm.db)
        conn.execute("UPDATE litigation_tasks SET reassign_json=? WHERE id=?", (json.dumps(spec), task))
        conn.commit()

    def refused(*_a: Any, **_k: Any) -> Any:
        if answers:
            with pytest.raises(ValueError):
                record(firm, task, "running")
        raise BrokerError("refused")

    monkeypatch.setattr(work_kind, "_write_task", lambda _id: work_kind.task_dir(task))
    monkeypatch.setattr(work_kind.broker, "record", refused)
    monkeypatch.setattr(work_kind.broker, "status", lambda _id: firm.task(task), raising=False)
    assert work_kind._start(task) is None
    assert (work_kind._daemon_state(task).get("state") == "failed") is answers


def test_an_older_yes_is_not_resumed_after_a_newer_request(firm: Firm) -> None:
    old = firm.yes(firm.list_for(MOVE_ALL, ALL))["task_id"]
    record(firm, old, "running")
    record(firm, old, "failed", reason="unexpected: the seat went away")
    resume = {"action": "litigation_task_resume", "task_id": old, "reason": "the seat is back"}
    assert firm.broker.handle(resume, peer_pid=1, peer_uid=0)["ok"] is True
    firm.list_for(LOPEZ, LOPEZ_ASKED)
    with pytest.raises(ValueError, match="was asked for since"):
        firm.broker.handle(resume, peer_pid=1, peer_uid=0)


def test_a_yes_is_taken_while_another_list_is_being_made(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    olive = {"from": who("Olive Other", "all of Olive Other's cases"), "to": who("Dana Roe", "to Dana Roe")}
    assert firm.ask("Move all of Olive Other's cases to Dana Roe.", olive, SECOND)["accepted"] is True
    assert firm.yes(email)["accepted"] is True


def test_two_moves_never_run_at_once(firm: Firm) -> None:
    first = firm.yes(firm.list_for(MOVE_ALL, ALL))["task_id"]
    record(firm, first, "running")
    assert "already underway" in firm.ask(MOVE_ALL, ALL)["reason"]


@pytest.mark.parametrize("what", ["a move", "a list"])
def test_a_task_file_that_cannot_be_written_blocks_nothing(firm: Firm, monkeypatch, what: str) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    db = firm.broker.litigation._db
    with monkeypatch.context() as m:
        m.setattr(db, "_write_queue", lambda *_a, **_k: (_ for _ in ()).throw(OSError(28, "No space left on device")))
        if what == "a list":
            with pytest.raises(OSError):
                firm.ask(MOVE_ALL, ALL)
        else:
            run = firm.claim(email)
            with pytest.raises(OSError):
                firm.go(email)
            assert firm.commit(email, run, "unknown") == "not_done"
    out = firm.yes(email)  # the yes still stands
    assert out["accepted"] is True and (firm.work_kind.queue_dir / f"{out['task_id']}.json").is_file()


# ---- a list the seat could not carry ---------------------------------------------------------


def test_a_list_that_came_without_its_cases_is_an_ordinary_stop(firm: Firm) -> None:
    task = firm.ask(MOVE_ALL, ALL)["task_id"]
    record(firm, task, "running")
    record(firm, task, "held", reason="awaiting_go: the list of 4 case(s) waits for a yes")
    sent = len(firm.box.bodies)
    out = firm.broker.handle(
        {"action": "task_note_send", "kind": "litigation_task", "task_id": task}, peer_pid=1, peer_uid=0
    )
    assert out["outcome"] == "not_owed" and out["stop_class"] == "held" and len(firm.box.bodies) == sent


# ---- what the record keeps -------------------------------------------------------------------


def killed_after(vendor: Vendor, n: int) -> None:
    """The vendor takes the nth write, and the run is stopped before it hears back."""
    real, left = vendor.request, [n]

    def request(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        left[0] -= 1
        if left[0] == 0:
            raise Killed
        return out

    vendor.request = request  # type: ignore[method-assign]


def test_a_run_that_left_no_verdict_still_records_its_writes(firm: Firm, monkeypatch) -> None:
    task = firm.yes(firm.list_for(MOVE_ALL, ALL))["task_id"]
    killed_after(firm.vendor, 3)
    with pytest.raises(Killed):
        firm.run(task)
    firm.work_kind._report(task, 137, "")
    kept = audited(firm, "LITIGATION_TASK_FAILED")
    assert kept["reason"].startswith("no_verdict") and len(kept["writes"]) == 3
    assert [w["ok"] for w in kept["writes"]] == [True, True, False]
    assert {w["before"]["main"] for w in kept["writes"]} == {PAT}


def test_the_workspaces_run_with_no_verdict_sends_its_writes(tmp_path) -> None:
    from document_deliverables.support import litigation_sitting

    v = Vendor(world())
    r = make_run(tmp_path, v)
    killed_after(v, 1)
    with pytest.raises(Killed):
        r.run()

    def silent(*_a: Any, **_k: Any) -> Any:
        return SimpleNamespace(stdout="", returncode=-9)

    out = litigation_sitting.run_child(tmp_path, r.task.task_dir, "01J", "", 60.0, silent, {})
    assert out["reason"].startswith("no_verdict") and [w["path"] for w in out["writes"]] == [f"/matters/{mid(1)}"]


def test_a_write_whose_answer_was_lost_is_on_the_record(tmp_path) -> None:
    v = Vendor(world())
    r, real = make_run(tmp_path, v), v.request
    killed_after(v, 1)
    with pytest.raises(Killed):
        r.run()
    v.request = real  # type: ignore[method-assign]
    out = verdict(again(tmp_path, r, v))
    assert out["verdict"] == "delivered" and [w["path"] for w in out["writes"]] == [p for _m, p, _b in v.writes]
    assert out["writes"][0] == {
        "method": "PATCH", "path": f"/matters/{mid(1)}", "status": None, "ok": False,
        "before": {"main": PAT, "additional": [], "tasks": {tid(1): [PAT], tid(2): [PAT]}},
    }  # fmt: skip


def test_the_tasks_smokeball_moves_itself_are_on_the_record(firm: Firm) -> None:
    firm.vendor.auto = {tid(n) for n in (1, 2, 3, 4)}
    out = firm.run(firm.yes(firm.list_for(MOVE_ALL, ALL))["task_id"])
    assert out["counts"]["tasks_auto_moved"] == 4
    kept = audited(firm, "LITIGATION_TASK_DELIVERED")["writes"]
    assert [w["before"]["tasks"] for w in kept if "matters" in w["path"]] == [{tid(n): [PAT]} for n in (1, 2, 3, 4)]


# ---- what the move leaves, and what stops it -------------------------------------------------


def when_matters_begin(r: Any, act: Any) -> None:
    stage = r._matters
    r._matters = lambda: (act(), stage())[1]


def on_read(v: Vendor, path: str, nth: int, act: Any) -> None:
    """``act`` once, on the nth read of ``path`` from now, before it answers."""
    real, seen = v.get, [0]

    def get(p: str, **k: Any) -> Any:
        if p == path:
            seen[0] += 1
            if seen[0] == nth:
                act()
        return real(p, **k)

    v.get = get  # type: ignore[method-assign]


def test_a_case_taken_over_just_before_its_write_is_left_as_it_is(tmp_path) -> None:
    v = Vendor(world())
    r = make_run(tmp_path, v)

    def olive() -> None:
        v.w["matters"][mid(1)][0]["personAssistingStaffId"] = OTHER

    # Read 1 is the skip check, 2 the converge's first look, 3 the write's own fresh read.
    when_matters_begin(r, lambda: on_read(v, f"/matters/{mid(1)}", 3, olive))
    out = verdict(r)
    assert out["verdict"] == "delivered" and out["counts"]["cases_skipped"] == 1 and out["counts"]["cases_moved"] == 1
    assert f"/matters/{mid(1)}" not in [p for _m, p, _b in v.writes] and assisting(v, mid(1)) == OTHER


def test_one_failed_read_inside_a_write_does_not_stop_the_move(tmp_path) -> None:
    v = Vendor(world())
    r = make_run(tmp_path, v)

    def timed_out() -> None:
        raise RuntimeError("read timed out")

    when_matters_begin(r, lambda: on_read(v, f"/matters/{mid(1)}", 3, timed_out))
    out = verdict(r)
    assert out["verdict"] == "delivered" and out["counts"]["cases_moved"] == 2


def test_a_write_the_seat_holds_still_stops_the_run_and_its_counts_are_told(tmp_path) -> None:
    v = Vendor(world())
    r = make_run(tmp_path, v)

    def held(*_a: Any, **_k: Any) -> Any:
        raise SeatNotPermitted

    v.request = held  # type: ignore[method-assign]
    out = verdict(r)
    assert out["reason"].startswith("unexpected: SeatNotPermitted at matters") and out["counts"]["cases_to_move"] == 2


def test_a_task_added_after_the_list_moves_and_the_list_said_it_would(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    assert "Their open tasks on these cases, including any added before the move: 4.\n" in email
    new = {"id": tid(20), "matter": {"id": mid(1)}, "subject": "new since", "assignees": [{"id": PAT}]}
    firm.vendor.w["tasks"][tid(20)] = new
    firm.run(firm.yes(email)["task_id"])
    assert assignees(firm.vendor, tid(20)) == [DANA]


@pytest.mark.parametrize("every", [True, False])
def test_an_event_on_a_case_that_did_not_move_stays_and_is_counted(tmp_path, every: bool) -> None:
    v = Vendor(world())
    base = verdict(make_run(tmp_path / "same", Vendor(world()), all_events=every))["counts"]
    r = make_run(tmp_path / "changed", v, all_events=every)
    v.w["matters"][mid(1)][0]["personAssistingStaffId"] = OTHER
    out = verdict(r)
    assert out["verdict"] == "delivered" and attendees(v, eid(1)) == [PAT]
    assert out["counts"]["events_outside_scope"] == base["events_outside_scope"] + 1
    assert (attendees(v, eid(4)) == [DANA, OTHER]) is every  # one on no case still moves when every event was asked for
