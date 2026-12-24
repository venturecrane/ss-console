"""The record of what the firm was told (``jobs/negotiation/told.py``), where it cannot prove an offer is one it
already announced: another plaintiff's offer, two confirms at once, a delivery the gate turned down, a record
that cannot be read, and keys past their keep. The rule every case follows: a missed offer is worse than a
doubled one, so where the record cannot prove it, the firm is told. Made-up matters, files, amounts and words
only (``negotiation_ws_kit``)."""

from __future__ import annotations

import fcntl
import sqlite3
import threading
import time

import pytest
from negotiation_ws_kit import M1, Seat, carrier_email, read, three

from jobs import arrivals
from jobs.negotiation import enter_apply, state as state_mod, told as told_mod, view as view_mod
from jobs.negotiation import enter_by_workspace as ebw
from jobs.proof import gate as gate_mod
from jobs.workspace_write import DONE

OFFER = "We are authorized to offer $15,000 to resolve all claims."
AGAIN = "Re our letter: the offer of $15,000 to resolve all claims remains open."
WR = "workrunner"


def _seat(tmp_path, monkeypatch, *, two: bool = False, rows=None) -> Seat:
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.matter(rows=rows)
    if two:
        seat.sb.tabs[M1][1] = {"name": "Sam Example", "rows": {}, "details": None}
    seat.sb.add_file("f0", "Intake", b"intake", "2026-09-01T00:00:00Z", ext=".pdf")
    arrivals.commit("negotiation", M1, seat.sb.list_files(M1), data=seat.state)
    return seat


def _kept(tmp_path, monkeypatch) -> Seat:
    """A matter whose tab the firm keeps: every offer is a "not entered" email and nothing is written."""
    seat = _seat(tmp_path, monkeypatch, rows=[{"row": 0, "demand_amount": "90000", "demand_date": "2026-09-01"}])
    seat.sb.tabs[M1][0]["details"] = "Staff summary"
    return seat


def _planned(seat: Seat, capsys, reads: dict, beside: str | None = None) -> tuple[str, dict]:
    """One job submitted, taken, planned and read. ``beside``: a job still underway, which the broker lets no
    second job start beside; it is set aside for the submit and put back, as two overlapping runs would be."""
    db = sqlite3.connect(seat.tmp / "audit.db")
    if beside:
        db.execute("UPDATE negotiation_jobs SET state='held' WHERE id=?", (beside,))
        db.commit()
    job = seat.submit()
    if beside:
        db.execute("UPDATE negotiation_jobs SET state='running' WHERE id=?", (beside,))
        db.commit()
    db.close()
    seat.take(job)
    return job, seat.record(job, seat.plan(job, capsys), reads)


def _run(seat: Seat, capsys, reads: dict) -> str:
    job, rec = _planned(seat, capsys, reads)
    code, out = seat.enter(job, rec, capsys)
    assert code == DONE, out
    return job


def _emails(seat: Seat, jobs: list[str]) -> list[str]:
    return [n["text"] for j in jobs for n in seat.notices(j)]


def _by(who, *rest):
    return [[{**read(*rest), "plaintiff": who}] for _ in range(3)]


# ---- whose offer ----------------------------------------------------------------------------------------------


def test_the_same_amount_to_another_plaintiff_is_entered_on_their_tab_and_announced(tmp_path, monkeypatch, capsys):
    """The first plaintiff's tab holds an offer of 15,000 made two days earlier; a new 15,000 offer to the second
    plaintiff is another offer."""
    seat = _seat(tmp_path, monkeypatch, two=True)
    seat.sb.tabs[M1][0]["rows"] = {0: {"row": 0, "offer_amount": "15000", "offer_date": "2026-10-03"}}
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    j1 = _run(seat, capsys, {"f1": _by("Sam Example", 0, OFFER, "offer", 15000)})
    assert [r.get("offer_amount") for r in seat.sb.tabs[M1][1]["rows"].values()] == ["15000"]
    texts = _emails(seat, [j1])
    assert len(texts) == 1 and "Sam Example" in texts[0]


def test_a_joint_offer_is_one_key_and_a_later_copy_of_it_is_no_second_email(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, two=True)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    j1 = _run(seat, capsys, {"f1": _by(None, 0, OFFER, "offer", 15000)})
    assert [o["plaintiff"] for o in told_mod.announced(seat.state, M1)["offers"] if o["side"] == "theirs"] == ["all"]
    seat.sb.add_file("f2", "Offer 10-06", carrier_email(AGAIN, 6), "2026-10-06T17:00:00Z")
    j2 = _run(seat, capsys, {"f2": _by(None, 0, AGAIN, "offer", 15000)})
    assert len(_emails(seat, [j1, j2])) == 1


# ---- two confirms ---------------------------------------------------------------------------------------------


def test_two_confirms_at_once_send_one_email(tmp_path, monkeypatch, capsys):
    """The second confirm starts while the first is between its check and its write: the matter's lock makes it
    wait, then it finds the first job's offer and sends nothing."""
    seat = _kept(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    ja, ra = _planned(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    jb, rb = _planned(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))}, beside=ja)
    da, db = seat.dry(ja, ra, capsys), seat.dry(jb, rb, capsys)
    real, codes, started = enter_apply._settled, {}, []

    def confirm(job, rec, dry):
        codes[job] = ebw.workspace_write.run(
            seat.lane, job, rec, ebw.WRITER, dry_run=False, confirm=dry["digest"], by=WR, plan_seen=dry["plan"]
        )

    def settled(mp, done, before, job_id, delivered):
        if job_id == ja and not started:
            t = threading.Thread(target=confirm, args=(jb, rb, db))
            started.append(t)
            t.start()
            time.sleep(1.0)  # the second confirm runs now, unless the lock holds it
        return real(mp, done, before, job_id, delivered)

    monkeypatch.setattr(enter_apply, "_settled", settled)
    confirm(ja, ra, da)
    started[0].join(30)
    assert codes == {ja: DONE, jb: DONE}
    assert len(_emails(seat, [ja, jb])) == 1


# ---- a delivery the gate turned down -----------------------------------------------------------------------------


def test_a_notice_the_gate_dropped_is_sent_by_the_next_run_exactly_once(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    real, turned = gate_mod.check, []

    def check(outcomes):
        if not turned:
            turned.append(1)
            return ("proof_missing", "made-up gate refusal")
        return real(outcomes)

    monkeypatch.setattr(gate_mod, "check", check)
    j1, r1 = _planned(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    seat.enter(j1, r1, capsys)
    assert _emails(seat, [j1]) == []
    assert [o.get("pending") for o in told_mod.announced(seat.state, M1)["offers"] if o["side"] == "theirs"] == [True]
    j2 = _run(seat, capsys, {})
    j3 = _run(seat, capsys, {})
    assert [len(seat.notices(j)) for j in (j1, j2, j3)] == [0, 1, 0]
    assert not any(o.get("pending") for o in told_mod.announced(seat.state, M1)["offers"])


# ---- a record that cannot be read ----------------------------------------------------------------------------


def test_an_unreadable_record_is_never_written_over_the_matter_waits_and_smd_is_paged(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    p = state_mod.record_path(seat.state, M1)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b'{"seeded": true, "offers": [')
    j1 = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    assert _emails(seat, [j1]) == [] and p.read_bytes() == b'{"seeded": true, "offers": ['
    assert "f1" not in arrivals.cursor("negotiation", M1, data=seat.state)

    def pages() -> int:
        return [a["code"] for a in seat.client.alerts].count("review_held")

    assert pages() == 1
    j2 = _run(seat, capsys, {})  # the same bytes: SMD is not paged again
    assert pages() == 1 and _emails(seat, [j2]) == []
    p.write_bytes(b'{"seeded": true, "offers": [{')  # the record changed, still unreadable: paged again
    j3 = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    assert pages() == 2 and _emails(seat, [j3]) == []
    p.unlink()  # mended by SMD
    j4 = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    assert len(_emails(seat, [j1, j2, j3, j4])) == 1


def test_a_record_of_the_wrong_shape_waits_its_matter_and_every_other_matter_goes_on(tmp_path, monkeypatch, capsys):
    """Another matter's record parses but is not a record (an amount that is not a number), and it keeps a
    pending notice, so the confirm visits it: that matter waits and pages SMD; this matter's offer still goes."""
    seat = _seat(tmp_path, monkeypatch)
    other = "22222222-2222-4222-8222-222222222222"
    bad = state_mod.record_path(seat.state, other)
    bad.parent.mkdir(parents=True, exist_ok=True)
    body = '{"matter_id": "%s", "seeded": true, "read": {}, "offers": [{"pending": true, "cents": "lots"}]}' % other
    bad.write_text(body)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    j1 = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    assert len(_emails(seat, [j1])) == 1 and bad.read_text() == body
    assert "review_held" in [a["code"] for a in seat.client.alerts]


# ---- a confirm that does not let go ------------------------------------------------------------------------------


def test_a_matter_another_confirm_still_holds_is_left_whole_for_the_next_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(told_mod, "LOCK_WAIT_SECONDS", 0.2)
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    p = state_mod.record_path(seat.state, M1)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_name(f".{p.name}.lock"), "a+") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)  # a hung confirm
        j1 = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    assert _emails(seat, [j1]) == [] and seat.sb.writes == [] and not p.exists()
    assert "f1" not in arrivals.cursor("negotiation", M1, data=seat.state)
    j2 = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    assert len(_emails(seat, [j1, j2])) == 1 and len(seat.sb.writes) == 1


# ---- an undated row on the firm's tab -------------------------------------------------------------------------


def _undated_row(tmp_path, monkeypatch, day: str) -> Seat:
    """The firm keeps the tab; one of its rows holds an offer of 15,000 with no date. ``day``: the run's day."""
    monkeypatch.setattr(view_mod, "today", lambda: day)
    monkeypatch.setattr(told_mod, "today", lambda: day)
    rows = [{"row": 0, "demand_amount": "90000", "demand_date": "2026-09-01"}, {"row": 1, "offer_amount": "15000"}]
    seat = _seat(tmp_path, monkeypatch, rows=rows)
    seat.sb.tabs[M1][0]["details"] = "Staff summary"
    return seat


@pytest.mark.parametrize("day", ["2026-10-06", "2026-11-20"])
def test_an_undated_tab_row_does_not_silence_a_dated_offer_whatever_the_run_day(tmp_path, monkeypatch, capsys, day):
    seat = _undated_row(tmp_path, monkeypatch, day)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    j1 = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    assert len(_emails(seat, [j1])) == 1


@pytest.mark.parametrize("day", ["2026-10-06", "2026-11-20"])
def test_an_undated_tab_row_is_the_same_offer_as_an_undated_letter_whatever_the_run_day(
    tmp_path, monkeypatch, capsys, day
):
    seat = _undated_row(tmp_path, monkeypatch, day)
    seat.sb.add_file("f1", "Offer", _undated(OFFER), "2026-10-05T17:00:00Z")
    jobs = [_run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))}) for _ in range(3)]
    assert _emails(seat, jobs) == []


# ---- the keep ------------------------------------------------------------------------------------------------------


def test_keys_and_shas_past_the_keep_are_dropped_at_write(tmp_path):
    st = tmp_path / "state"
    old = told_mod.offer_key("theirs", "offer", 15000, "2024-06-01")
    told_mod.record(st, M1, [old], ["a" * 64], "J1", on="2024-06-02")
    new = told_mod.offer_key("theirs", "offer", 20000, "2026-10-05")
    told_mod.record(st, M1, [new], ["b" * 64], "J2", on="2026-10-05")
    got = told_mod.announced(st, M1)
    assert [o["cents"] for o in got["offers"]] == [2_000_000] and got["read"] == ["b" * 64]
    told_mod.record(st, M1, [], [], "J3", on="2026-10-06")
    assert [o["cents"] for o in told_mod.announced(st, M1)["offers"]] == [2_000_000]


# ---- an undated letter ---------------------------------------------------------------------------------------


def _undated(body: str) -> bytes:
    """The carrier's email with no Date header: no date reads from it."""
    return (
        "From: Casey Adjuster <casey@carrier.example>\r\nTo: Pat Lawyer <pat@firmlaw.example>\r\n"
        f"Subject: Settlement\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{body}\r\n"
    ).encode()


def test_an_undated_offer_takes_its_documents_saved_day_so_a_copy_days_later_is_no_second_email(
    tmp_path, monkeypatch, capsys
):
    """Neither email carries a date, so code cannot settle either; each is retried, then told as "not entered".
    Each reading is dated by the day its document was saved, so the copy two days later is the same offer."""
    seat = _kept(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer", _undated(OFFER), "2026-10-05T17:00:00Z")
    jobs = [_run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))}) for _ in range(3)]
    assert len(_emails(seat, jobs)) == 1
    seat.sb.add_file("f2", "Offer copy", _undated(OFFER + " "), "2026-10-07T17:00:00Z")
    jobs += [_run(seat, capsys, {"f2": three(read(0, OFFER, "offer", 15000))}) for _ in range(3)]
    assert len(_emails(seat, jobs)) == 1
    (theirs,) = [o for o in told_mod.announced(seat.state, M1)["offers"] if o["side"] == "theirs"]
    assert theirs["date"] is None and theirs["at"] == "2026-10-05"
