"""A stuck run of the negotiation watch gives way to the next slot, over the real broker verbs, ledger and kind:
the old run is ended, the new one queued, SMD told once, and nothing the old program still sends enters an
offer. Made-up matters, files and words only (``negotiation_ws_kit``).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

import pytest

from negotiation_ws_kit import M1, Seat, both, carrier_email, event

from tasks import arrivals, task_lock, quiesce, workspace_take, workspace_write
from document_deliverables.seat.wire.broker_client import BrokerError
from tasks.hand_delivery import Refused
from tasks.negotiation import enter_apply, plan_budget, workspace_task as wj
from tasks.workspace_write import DONE, PARTWAY, REFUSED
from workspace_broker import negotiation_ledger, smd_owed

OFFER = "We are authorized to offer $15,000 to resolve all claims."
YAML = """customer_name: 'Example Law Group LLP'
scope:
  admins:
    - admin@firmlaw.example
  inbound_allow_from:
    - '@firmlaw.example'
personas:
  - slug: operator
    skills:
      - name: negotiation-watch
        initiation: {manual: false, scheduled: true, webhook: false}
        enabled: true
        settings:
          scheduled_recipients: 'admin@firmlaw.example'
          monthly_budget_usd: 100
          per_job_cap_usd: 10
"""


class Watch(Seat):
    """The kit's seat, its slots submitted through the broker's own verb."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        super().__init__(tmp_path, monkeypatch)
        (tmp_path / "customer.yaml").write_text(YAML)
        self.sb.matter()
        self.sb.add_file("f0", "Intake", b"intake", "2026-09-01T00:00:00Z", ext=".pdf")
        arrivals.commit("negotiation", M1, self.sb.list_files(M1), data=self.state)
        self.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER), "2026-10-05T17:00:00Z")
        self.client.verbs._audit_append = lambda row: self.client.audit.append(row) or len(self.client.audit)

    def fire(self, day: int, hour: int = 16) -> dict:
        self.client.verbs._now = lambda: datetime(2026, 12, day, hour, tzinfo=timezone.utc)
        return self.client._request({"action": "negotiation_task_submit", "envelope": {"trigger": "scheduled"}})

    def taken(self, day: int) -> str:
        task = self.fire(day)["task_id"]
        self.take(task)
        return task

    def owed(self) -> list[dict]:
        conn = sqlite3.connect(self.tmp / "audit.db")
        conn.row_factory = sqlite3.Row
        conn.execute(smd_owed.CREATE_SQL)
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY request_ref")]
        finally:
            conn.close()

    def pages(self) -> list[dict]:
        return [json.loads(r["metadata"]) for r in self.client.audit if r["action_type"] == smd_owed.AUDIT_TYPE]


@pytest.fixture
def seat(tmp_path, monkeypatch) -> Watch:
    return Watch(tmp_path, monkeypatch)


def test_a_running_run_gives_way_and_smd_is_told_once(seat):
    old = seat.taken(7)
    out = seat.fire(8)
    assert out["accepted"] is True and seat.row(out["task_id"])["state"] == "queued"
    assert seat.row(old)["state"] == "failed" and seat.row(old)["reason"].startswith("gave_way: ")
    assert [(o["kind"], o["request_ref"]) for o in seat.owed()] == [
        ("negotiation_run_stuck", "scheduled:2026-12-07T08")
    ]
    assert old in seat.owed()[0]["detail"] and len(seat.pages()) == 1
    assert "NEGOTIATION_TASK_FAILED" in seat.client.audit_types()
    again = seat.fire(8)  # the same slot's cron again: refused as today, and SMD is not told again
    assert again["accepted"] is False and "already queued" in again["reason"]
    assert len(seat.owed()) == len(seat.pages()) == 1
    seat.work_kind.claim_next()
    assert seat.work_kind._daemon_state(old)["finished_at"] and not (seat.queue / f"{old}.json").exists()
    assert seat.row(out["task_id"])["state"] == "queued"


def test_twice_in_a_row_is_one_item_for_each_ended_run(seat):
    seat.taken(7), seat.taken(8)
    seat.fire(9)
    refs = ["scheduled:2026-12-07T08", "scheduled:2026-12-08T08"]
    assert [o["request_ref"] for o in seat.owed()] == refs == sorted(p["request_ref"] for p in seat.pages())


def test_an_item_that_could_not_be_written_is_written_at_the_next_slot(seat, monkeypatch):
    seat.taken(7)
    real = smd_owed.record
    monkeypatch.setattr(smd_owed, "record", lambda *a, **k: False)
    seat.taken(8)
    assert seat.owed() == []
    monkeypatch.setattr(smd_owed, "record", real)
    seat.fire(9)
    assert [o["request_ref"] for o in seat.owed()] == ["scheduled:2026-12-07T08", "scheduled:2026-12-08T08"]


def test_a_queued_run_the_workspace_never_took_gives_way_and_smd_is_told_once(seat):
    first = seat.fire(7)["task_id"]
    same = seat.fire(7)
    assert same["accepted"] is False and "already queued" in same["reason"]
    assert seat.row(first)["state"] == "queued" and seat.owed() == []
    out = seat.fire(8)
    assert out["accepted"] is True and seat.row(out["task_id"])["state"] == "queued"
    assert seat.row(first)["state"] == "failed" and seat.row(first)["reason"].startswith("gave_way: ")
    assert [o["request_ref"] for o in seat.owed()] == ["scheduled:2026-12-07T08"]
    assert "never started by the workspace" in seat.owed()[0]["detail"] and len(seat.pages()) == 1
    with pytest.raises(Refused):  # a workspace that comes for it late
        seat.take(first)
    seat.take(out["task_id"])
    assert seat.work_kind.claim_next() != first and not (seat.queue / f"{first}.json").exists()
    assert len(seat.owed()) == len(seat.pages()) == 1


def test_the_seats_own_running_one_is_refused_as_before(seat):
    first = seat.fire(7)["task_id"]
    seat.ledger.record(first, "running", {"reason": "claimed by the seat's own route"})
    assert "already underway" in seat.fire(9)["reason"]
    assert seat.row(first)["state"] == "running" and seat.owed() == []


def test_the_old_program_still_alive_enters_nothing_and_the_new_run_enters_once(seat, capsys):
    old = seat.taken(7)
    rec = seat.record(old, seat.plan(old, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(old, rec, capsys)
    new = seat.fire(8)["task_id"]
    assert seat.enter(old, rec, capsys, dry=dry)[0] == REFUSED
    for act in (
        lambda: workspace_take.take(seat.work_kind, old, by="workrunner", b=wj.BINDING),
        lambda: workspace_take.progress(seat.work_kind, old, by="workrunner", marker="reading", b=wj.BINDING),
        lambda: workspace_take.release(seat.work_kind, old, by="workrunner", b=wj.BINDING),
        lambda: workspace_take.end(seat.work_kind, old, by="workrunner", code="late", b=wj.BINDING),
    ):
        with pytest.raises(Refused):
            act()
    with pytest.raises(ValueError, match="gave way"):
        seat.client.verbs._resume({"task_id": old, "reason": "x"})
    for state in ("running", "failed"):
        with pytest.raises(ValueError, match="never moves again"):
            seat.ledger.record(old, state, {"reason": "x"})
    assert seat.sb.writes == [] and seat.notices(old) == []
    seat.take(new)
    rec = seat.record(new, seat.plan(new, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    assert seat.enter(new, rec, capsys)[0] == DONE
    assert len(seat.sb.writes) == 1 and len(seat.notices(new)) == 1 and seat.notices(old) == []


def test_a_slot_that_comes_while_the_old_confirm_plans_stops_its_first_write(seat, monkeypatch, capsys):
    """The confirm passed every check of its own before the slot came: the ledger still refuses its first write."""
    old = seat.taken(7)
    rec = seat.record(old, seat.plan(old, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(old, rec, capsys)
    status, came = seat.work_kind.broker.status, []

    def late(task):
        row = status(task)
        if seat.work_kind._daemon_state(old).get("writing") and not came:
            came.append(seat.fire(8))  # between the read and the mark
        return row

    monkeypatch.setattr(seat.work_kind.broker, "status", late)

    def broker(req, inner=seat.client._request):
        try:
            return inner(req)
        except ValueError as exc:
            raise BrokerError(str(exc)) from exc  # as the socket answers a refused record

    monkeypatch.setattr(seat.client, "_request", broker)
    assert seat.enter(old, rec, capsys, dry=dry)[0] == PARTWAY
    assert came[0]["accepted"] is True
    assert seat.enter(old, rec, capsys, dry=dry)[0] == REFUSED
    assert seat.sb.writes == [] and seat.notices(old) == []


def test_a_run_cut_short_while_entering_does_not_give_way_and_its_confirm_finishes_it(seat, capsys):
    """Its rows are in and its email is not: ended, the next run would find the rows and email nobody."""
    old = seat.taken(7)
    rec = seat.record(old, seat.plan(old, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(old, rec, capsys)
    seat.sb.crash_on = 1
    assert seat.enter(old, rec, capsys, dry=dry)[0] == PARTWAY
    workspace_take.progress(seat.work_kind, old, by="workrunner", marker="entering_again", b=wj.BINDING)
    for day in (8, 9):
        out = seat.fire(day)
        assert out["accepted"] is False and "already underway" in out["reason"]
    assert seat.row(old)["state"] == "running"
    assert len(seat.owed()) == len(seat.pages()) == 1 and "began entering" in seat.owed()[0]["detail"]
    assert seat.enter(old, rec, capsys, dry=dry)[0] == DONE
    assert len(seat.sb.writes) == 1 and len(seat.notices(old)) == 1
    assert seat.fire(10)["accepted"] is True and len(seat.owed()) == 1


def cut_short(seat, capsys, monkeypatch) -> tuple[str, dict, dict, dict]:
    """A run of two offers, the first row in, then the client system refusing every write until ``down["on"]``
    is False. Answers the run, its record, its dry run and ``down``."""
    seat.sb.add_file("f2", "Offer 10-06", carrier_email(OFFER.replace("15,000", "18,500"), 6), "2026-10-06T17:00:00Z")
    old = seat.taken(7)
    documents = both(
        event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05"),
        event([("f2", 0)], OFFER.replace("15,000", "18,500"), "offer", 18500, "2026-10-06"),
    )
    rec = seat.record(old, seat.plan(old, capsys), documents)
    dry = seat.dry(old, rec, capsys)
    down, write = {"on": False}, seat.sb.add_negotiation_rows

    def rows(*a, **k):
        if down["on"]:
            raise OSError("the client system refuses writes for now")
        got = write(*a, **k)
        down["on"] = True
        return got

    monkeypatch.setattr(seat.sb, "add_negotiation_rows", rows)
    assert seat.enter(old, rec, capsys, dry=dry)[0] == PARTWAY
    assert len(seat.sb.writes) == 1 and seat.notices(old) == []

    def once_up(*a, **k):
        if down["on"]:
            raise OSError("the client system refuses writes for now")
        return write(*a, **k)

    monkeypatch.setattr(seat.sb, "add_negotiation_rows", once_up)
    return old, rec, dry, down


def queued(seat) -> list[str]:
    return [r["id"] for r in seat.ledger.recent(20) if r["state"] == "queued"]


def test_the_next_slot_has_the_seat_finish_an_entering_run_and_then_runs(seat, capsys, monkeypatch):
    old, rec, dry, down = cut_short(seat, capsys, monkeypatch)
    down["on"] = False
    assert seat.fire(8)["accepted"] is False
    seat.work_kind._later_slot_came()
    assert seat.row(old)["state"] == "delivered" and len(seat.sb.writes) == 2
    assert len(seat.notices(old)) == 2 and len(seat.wakes()) == 2  # one email an offer
    (new,) = queued(seat)
    assert seat.row(new)["request_ref"] == "scheduled:2026-12-08T08"
    # The old workspace program's confirm, late: already delivered, nothing entered and nobody emailed again.
    code, said = seat.enter(old, rec, capsys, dry=dry)
    assert code == DONE and said["already"] is True
    assert len(seat.sb.writes) == 2 and len(seat.notices(old)) == 2 and len(seat.wakes()) == 2
    seat.take(new)
    assert seat.plan(new, capsys)["documents"] == []  # its files were handled: nothing is read twice
    assert len(seat.owed()) == len(seat.pages()) == 1


def test_while_the_client_system_is_down_the_run_stays_and_the_following_slot_finishes_it(seat, capsys, monkeypatch):
    old, _rec, _dry, down = cut_short(seat, capsys, monkeypatch)
    assert seat.fire(8)["accepted"] is False
    tries, finish = [], workspace_write.finish
    monkeypatch.setattr(workspace_write, "finish", lambda *a: tries.append(a[1]) or finish(*a))
    for _ in range(3):  # one attempt a slot, not one a tick
        seat.work_kind._later_slot_came()
    assert tries == [old] and seat.row(old)["reason"] == enter_apply.ENTERING
    assert len(seat.sb.writes) == 1 and seat.notices(old) == [] and queued(seat) == []
    down["on"] = False
    assert seat.fire(9)["accepted"] is False
    seat.work_kind._later_slot_came()
    assert seat.row(old)["state"] == "delivered" and len(seat.sb.writes) == 2 and len(seat.notices(old)) == 2
    assert [seat.row(j)["request_ref"] for j in queued(seat)] == ["scheduled:2026-12-09T08"]
    assert len(seat.owed()) == len(seat.pages()) == 1


class Killed(BaseException):
    """The program ended there and then: no handler of its own runs."""


def lose_the_delivered_answer(seat, monkeypatch) -> None:
    """The next delivered record lands and its answer never arrives, once."""
    real, lost = seat.work_kind.broker.record, []

    def record(task, state, fields):
        got = real(task, state, fields)
        if state == "delivered" and not lost:
            lost.append(task)
            raise BrokerError("no answer from the broker in time")
        return got

    monkeypatch.setattr(seat.work_kind.broker, "record", record)


def emails(seat, task: str) -> list[str]:
    """The task's notices with a wake asked for, each once; the client system's rows are checked beside it."""
    ids = [n["id"] for n in seat.notices(task)]
    wakes = seat.wakes()
    assert len(wakes) == len(set(wakes)) and set(wakes) <= set(ids)
    return wakes


def test_a_delivered_answer_lost_in_the_seats_finish_sends_every_email_once(seat, capsys, monkeypatch, caplog):
    old, _rec, _dry, down = cut_short(seat, capsys, monkeypatch)
    down["on"] = False
    seat.fire(8)
    lose_the_delivered_answer(seat, monkeypatch)
    seat.work_kind._later_slot_came()
    assert seat.row(old)["state"] == "delivered" and len(seat.notices(old)) == 2 and emails(seat, old) == []

    def away(_work_kind):
        raise workspace_write.Transient("the client system is away")

    monkeypatch.setattr(enter_apply.plan_by_workspace, "open_seat", away)  # what is left needs nothing from it
    with caplog.at_level("INFO"):
        seat.work_kind._later_slot_came()
    assert len(emails(seat, old)) == 2 and len(seat.sb.writes) == 2
    (new,) = queued(seat)
    assert f"negotiation slot after {old}: accepted=True task={new}" in caplog.text
    seat.work_kind._later_slot_came()  # a pass with nothing left writes none
    assert len(emails(seat, old)) == 2 and queued(seat) == [new]


@pytest.mark.parametrize("wakes_first", [0, 1, 2])
def test_the_daemon_killed_after_the_delivered_record_sends_every_email_once(seat, capsys, monkeypatch, wakes_first):
    """Killed before the first wake, between two, and after the last with its own state not written yet."""
    old, _rec, _dry, down = cut_short(seat, capsys, monkeypatch)
    down["on"] = False
    seat.fire(8)
    write = seat.work_kind._write_state

    def killed(task, **fields):
        ends = task == old and fields.get("state") == "delivered"
        if ends or (fields.get("notice") and len(seat.wakes()) == wakes_first):
            raise Killed
        return write(task, **fields)

    with monkeypatch.context() as m:
        m.setattr(seat.work_kind, "_write_state", killed)
        with pytest.raises(Killed):
            seat.work_kind._later_slot_came()
    assert seat.row(old)["state"] == "delivered" and len(emails(seat, old)) == wakes_first
    sent = emails(seat, old)
    for nid in sent:  # the wakes written before the kill have gone out since: each email is sent
        write(nid, wake={"pending": False, "attempts": 1})
    seat.work_kind._later_slot_came()
    assert set(emails(seat, old)) == {n["id"] for n in seat.notices(old)} - set(sent)  # the rest, and none again
    assert len(seat.sb.writes) == 2 and len(queued(seat)) == 1


@pytest.mark.parametrize("cut", ["answer lost", "killed at its own state"])
def test_the_workspaces_own_confirm_cut_after_the_delivered_record_loses_no_email(seat, capsys, monkeypatch, cut):
    """No later slot came: the kind's next tick finishes the emails, and submits no slot nobody asked for."""
    old = seat.taken(7)
    rec = seat.record(old, seat.plan(old, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(old, rec, capsys)
    if cut == "answer lost":
        lose_the_delivered_answer(seat, monkeypatch)
        assert seat.enter(old, rec, capsys, dry=dry)[0] == PARTWAY
        assert emails(seat, old) == []
    else:
        write = seat.work_kind._write_state

        def killed(task, **fields):
            got = write(task, **fields)
            if task == old and fields.get("state") == "delivered":
                raise Killed
            return got

        with monkeypatch.context() as m:
            m.setattr(seat.work_kind, "_write_state", killed)
            with pytest.raises(Killed):
                seat.enter(old, rec, capsys, dry=dry)
        assert len(emails(seat, old)) == 1  # the wakes come before the state that says it ended
    monkeypatch.setattr(seat.client.verbs, "_now", lambda: datetime(2026, 12, 7, 20, tzinfo=timezone.utc))
    seat.work_kind._later_slot_came()
    seat.work_kind._later_slot_came()
    assert len(emails(seat, old)) == 1 and len(seat.sb.writes) == 1 and queued(seat) == []
    assert seat.enter(old, rec, capsys, dry=dry)[0] == DONE  # its confirm run again
    assert len(emails(seat, old)) == 1 and len(seat.sb.writes) == 1


def test_a_look_beside_the_confirm_never_loses_the_emails_of_one_that_then_dies(seat, capsys, monkeypatch):
    """The seat's look while the confirm still writes sets the delivered run's queue copy aside; the confirm then
    dies. The run is found by its own folder, so its emails are still asked for, once."""
    old = seat.taken(7)
    rec = seat.record(old, seat.plan(old, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(old, rec, capsys)
    lose_the_delivered_answer(seat, monkeypatch)
    assert seat.enter(old, rec, capsys, dry=dry)[0] == PARTWAY
    held = threading.Event(), threading.Event()

    def confirm():
        with task_lock.held(seat.work_kind.task_dir(old)):
            held[0].set()
            held[1].wait(10)

    other = threading.Thread(target=confirm)
    other.start()
    assert held[0].wait(10)
    try:
        seat.work_kind.claim_next()
        assert emails(seat, old) == [] and not (seat.queue / f"{old}.json").exists()
    finally:
        held[1].set()
        other.join()
    seat.work_kind.claim_next()
    seat.work_kind.claim_next()
    assert len(emails(seat, old)) == 1 and len(seat.sb.writes) == 1


def test_the_seat_never_finishes_a_run_while_its_own_confirm_writes_or_a_release_waits(seat, capsys, monkeypatch):
    old, _rec, _dry, down = cut_short(seat, capsys, monkeypatch)
    down["on"] = False
    seat.fire(8)
    held = threading.Event(), threading.Event()

    def confirm():
        with task_lock.held(seat.work_kind.task_dir(old)):
            held[0].set()
            held[1].wait(10)

    other = threading.Thread(target=confirm)
    other.start()
    assert held[0].wait(10)
    try:
        seat.work_kind._later_slot_came()
        assert len(seat.sb.writes) == 1 and seat.row(old)["reason"] == enter_apply.FINISH
    finally:
        held[1].set()
        other.join()
    with monkeypatch.context() as m:
        m.setattr(quiesce, "active", lambda _work_kind: True)
        seat.work_kind._later_slot_came()
        assert len(seat.sb.writes) == 1
    seat.work_kind._later_slot_came()
    assert seat.row(old)["state"] == "delivered" and len(queued(seat)) == 1


def test_a_run_smd_stopped_is_not_finished(seat, capsys, monkeypatch):
    old, _rec, _dry, down = cut_short(seat, capsys, monkeypatch)
    down["on"] = False
    seat.fire(8)
    monkeypatch.setattr(workspace_write.smd_stop, "read", lambda _jd: {"by": "smd"})
    seat.work_kind._later_slot_came()
    assert len(seat.sb.writes) == 1 and seat.row(old)["reason"] == enter_apply.ENTERING


def test_only_an_entering_run_is_marked_to_finish(seat):
    old = seat.taken(7)
    with pytest.raises(ValueError, match="no entry to finish"):
        seat.ledger.record(old, "running", {"reason": negotiation_ledger.FINISH})


def test_the_seat_and_the_broker_name_the_three_reasons_alike():
    assert enter_apply.GAVE_WAY == negotiation_ledger.GAVE_WAY
    assert enter_apply.ENTERING == negotiation_ledger.ENTERING
    assert enter_apply.FINISH == negotiation_ledger.FINISH


def test_the_work_kinds_tick_does_what_a_later_slot_left_it(seat, monkeypatch):
    came = []
    monkeypatch.setattr(seat.work_kind, "_later_slot_came", lambda: came.append(1))
    seat.work_kind.tick()
    assert came == [1]


@pytest.mark.parametrize(("ago", "sent"), [({"hours": 20}, 1), ({"days": 60}, 0)])
def test_the_emails_of_a_run_that_ended_long_ago_are_never_sent(seat, capsys, monkeypatch, ago, sent):
    old = seat.taken(7)
    rec = seat.record(old, seat.plan(old, capsys), both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(old, rec, capsys)
    lose_the_delivered_answer(seat, monkeypatch)
    assert seat.enter(old, rec, capsys, dry=dry)[0] == PARTWAY
    at = (datetime.now(timezone.utc) - timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with sqlite3.connect(seat.tmp / "audit.db") as conn:
        conn.execute("UPDATE negotiation_tasks SET updated_at=?", (at,))
    for _ in range(3):
        seat.work_kind.claim_next()
    assert len(emails(seat, old)) == sent and seat.work_kind._daemon_state(old)["state"] == "delivered"
    assert [a["code"] for a in seat.client.alerts].count("wake_lost") == (0 if sent else 1)
    assert (seat.work_kind._daemon_state(old)["reason"] == workspace_take.LATE) is (not sent)
    seat.enter(old, rec, capsys, dry=dry)  # its confirm run again
    assert len(emails(seat, old)) == sent and len(seat.sb.writes) == 1


@pytest.mark.parametrize("ago", [{"minutes": 5}, {"days": 60}])
def test_a_run_the_workspace_could_not_finish_ends_quietly_when_cut(seat, monkeypatch, ago):
    """Its row ended and its state not written: closed as the uncut end closes it, nobody paged and no turn woken."""

    def ended(cut: bool) -> dict:
        task = seat.taken(7 if cut else 8)
        kept = seat.work_kind.task_dir(task) / plan_budget.CHECKPOINT
        kept.mkdir()
        with monkeypatch.context() as m:
            if cut:
                m.setattr(seat.work_kind, "_write_state", lambda *_a, **_k: (_ for _ in ()).throw(Killed()))
            try:
                workspace_take.end(seat.work_kind, task, by="workrunner", code="plan_unread", cents=12, b=wj.BINDING)
            except Killed:
                assert cut
        at = (datetime.now(timezone.utc) - timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite3.connect(seat.tmp / "audit.db") as conn:
            conn.execute("UPDATE negotiation_tasks SET updated_at=? WHERE id=?", (at, task))
        for _ in range(2):
            seat.work_kind._later_slot_came()
        st = seat.work_kind._daemon_state(task)
        assert st["finished_at"] and not (cut and kept.exists()) and not (seat.queue / f"{task}.json").exists()
        return {k: st.get(k) for k in ("state", "reason", "wake")}

    assert ended(True) == ended(False) == {"state": "failed", "reason": "plan_unread", "wake": None}
    assert seat.client.alerts == []
