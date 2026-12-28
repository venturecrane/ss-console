"""The negotiation watch on the firm's workspace, the seat's side: the take and its release edge, the
read-only plan, and the writer that enters what code decides from the workspace's three reads, once.

Each test was seen failing with its guard switched off. Made-up matters, files and words only
(``negotiation_ws_kit``).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from negotiation_ws_kit import M1, Seat, carrier_email, eml, read, said, three

from jobs import arrivals
from jobs.hand_delivery import Refused
from jobs.negotiation import enter_apply, enter_by_workspace as ebw, plan_by_workspace as pbw
from jobs.negotiation import named as nm, state as state_mod, workspace_job as wj
from jobs.workspace_write import CHANGED, DONE, PARTWAY, REFUSED

OFFER = "We are authorized to offer $15,000 to resolve all claims."
OFFER2 = "Our client now offers $22,500 in full settlement."
FROM_US = said("our_firm", "pat@firmlaw.example")
LIEN_DESK = said("someone_else", "Lien Desk")
ACCEPT = "We accept your demand and will pay the full amount demanded."


def _one_offer(seat: Seat, fid: str = "f1", name: str = "Offer 10-05", day: int = 5, body: str = OFFER) -> None:
    seat.sb.add_file(fid, name, carrier_email(body, day), f"2026-10-{day:02d}T17:00:00Z")


def _seeded(tmp_path, monkeypatch, rows=None) -> Seat:
    """A matter the watch has seen before (its cursor holds an intake file), with an empty tab or ``rows``."""
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.matter(
        rows=rows, details="Entered 9/1/26 from the offer letters and emails saved in this file." if rows else None
    )
    seat.sb.add_file("f0", "Intake", b"intake", "2026-09-01T00:00:00Z", ext=".pdf")
    arrivals.commit("negotiation", M1, seat.sb.list_files(M1), data=seat.state)
    return seat


def _ready(seat: Seat, capsys) -> tuple[str, dict]:
    job = seat.submit()
    seat.take(job)
    return job, seat.plan(job, capsys)


# ---- the take and the ledger's release edge ---------------------------------------------------


def test_a_taken_run_goes_back_to_waiting_and_the_old_route_cannot_use_the_edge(tmp_path, monkeypatch):
    seat = _seeded(tmp_path, monkeypatch)
    job = seat.submit()
    seat.take(job)
    assert seat.row(job)["state"] == "running" and seat.row(job)["reason"].startswith("workrunner")
    wj.release(seat.lane, job, by="workrunner")
    assert seat.row(job)["state"] == "queued" and seat.row(job)["reason"].startswith("lane_unproven: ")
    assert seat.client.audit_types()[-1] == "NEGOTIATION_TASK_RELEASED"
    other = seat.ledger.read_job(job)
    assert other is not None
    seat.ledger.record(job, "running", {"reason": "claimed by the seat's own route"})
    try:
        seat.ledger.record(job, "queued", {"reason": "lane_unproven: negotiation"})
    except ValueError as exc:
        assert "illegal transition running -> queued" in str(exc)
    else:
        raise AssertionError("the release edge moved a row the workspace never took")


def test_the_take_and_its_end_carry_their_run_record_to_the_audit_row(tmp_path, monkeypatch):
    seat = _seeded(tmp_path, monkeypatch)
    job = seat.submit()
    seat.take(job)
    wj.end(seat.lane, job, by="workrunner", code="no_capacity", cents=30)
    rows = [json.loads(r["metadata"]) for r in seat.client.audit]
    assert rows[-2]["run"]["event"] == "start" and rows[-1]["run"]["event"] == "stop"
    assert seat.row(job)["state"] == "failed" and seat.row(job)["cents"] == 30


# ---- the plan reads and writes nothing --------------------------------------------------------


def test_the_plan_names_the_offer_files_the_others_and_the_tabs_and_writes_nothing(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    seat.sb.add_file("f2", "Medical records", b"records", "2026-10-06T00:00:00Z", ext=".pdf")
    job = seat.submit()
    before = arrivals.cursor("negotiation", M1, data=seat.state)
    plan = seat.plan(job, capsys)  # a waiting job: a hold-and-check run reads it before any take
    m = plan["matters"][0]
    assert plan["planned"] == ["f1"] and [d["file_id"] for d in plan["documents"]] == ["f1"]
    doc = plan["documents"][0]
    assert doc["matter_id"] == M1 and doc["sha256"] and "We are authorized to offer $15,000" in doc["text"]
    assert (
        [d["file_id"] for d in m["may_add"]] == ["f2"]
        and plan["seen"]
        and plan["firm"]["domains"] == ["firmlaw.example"]
    )
    assert (
        m["known"] == {"parties": ["Sample Mutual (other side)"], "claims": [], "losses": [], "other_matters": []}
        and plan["asks"] == nm.ASKS
    )
    assert arrivals.cursor("negotiation", M1, data=seat.state) == before
    assert seat.row(job)["state"] == "queued" and seat.sb.writes == []


# ---- the writer -------------------------------------------------------------------------------


def test_an_offer_is_entered_and_the_firm_gets_one_email(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    job, plan = _ready(seat, capsys)
    rec = seat.record(job, plan, {"f1": three(read(0, OFFER, "offer", 15000))})
    dry = seat.dry(job, rec, capsys)
    assert [(o["status"], o["side"], o["kind"], o["row"]) for o in dry["outcomes"]] == [("enter", "theirs", "offer", 0)]
    code, out = seat.enter(job, rec, capsys, dry=dry)
    assert code == DONE, out
    assert seat.sb.tabs[M1][0]["rows"][0]["offer_amount"] == "15000"
    assert seat.sb.tabs[M1][0]["rows"][0]["offer_date"] == "2026-10-05"
    texts = [n["text"] for n in seat.notices(job)]
    assert texts == [
        'New offer on matter 200123, "Doe v. Example".\n'
        'Sample Mutual offer of $15,000 dated 10/5/26, per "Offer 10-05.eml" email.\n'
        "Entered in Negotiation Details, row 1."
    ]
    assert seat.row(job)["state"] == "delivered" and len(seat.wakes()) == 1
    assert arrivals.cursor("negotiation", M1, data=seat.state).keys() == {"f0", "f1"}


@pytest.mark.parametrize("told_date", ["2026-10-05", "2026-09-30"])
def test_an_offer_the_older_route_already_announced_from_this_document_is_not_emailed_again(
    tmp_path, monkeypatch, capsys, told_date
):
    """The seat's older route kept a document for a retry and recorded, in ``handled.json``, the offer it had
    already announced from it. The first workspace run after the switch reads the document again: the row
    may go in, the firm is not told a second time, even when the re-read moves the date (review, 2026-12-12).
    Another offer on the same document is still announced."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    told = {"event": {"kind": "offer", "amount": 15000, "amount_confirmed": True, "date": told_date}}
    told["status"] = "not_entered"
    state_mod.dump(seat.state / state_mod.HANDLED, {M1: {"f1": [state_mod.handled_entry(told, False)]}})
    job, plan = _ready(seat, capsys)
    code, out = seat.enter(job, seat.record(job, plan, {"f1": three(read(0, OFFER, "offer", 15000))}), capsys)
    assert code == DONE, out
    assert seat.sb.tabs[M1][0]["rows"][0]["offer_amount"] == "15000"
    assert seat.notices(job) == []
    other = _seeded(tmp_path / "other", monkeypatch)
    _one_offer(other, body=OFFER2)
    state_mod.dump(other.state / state_mod.HANDLED, {M1: {"f1": [state_mod.handled_entry(told, False)]}})
    job, plan = _ready(other, capsys)
    code, out = other.enter(job, other.record(job, plan, {"f1": three(read(0, OFFER2, "offer", 22500))}), capsys)
    assert code == DONE, out
    assert len(other.notices(job)) == 1


def test_a_write_cut_short_after_one_row_finishes_with_the_same_confirm_once(tmp_path, monkeypatch, capsys):
    """Two files, two offers. The vendor drops the connection after the first file's row went in. The
    same confirm finishes: the first row is not written again, and the firm still gets BOTH emails,
    because the confirmed plan, not a re-plan or the write's second answer, drives the notices."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat, "f1", "Offer 10-05", 5, OFFER)
    _one_offer(seat, "f2", "Offer 10-09", 9, OFFER2)
    job, plan = _ready(seat, capsys)
    reads = {"f1": three(read(0, OFFER, "offer", 15000)), "f2": three(read(0, OFFER2, "offer", 22500))}
    rec = seat.record(job, plan, reads)
    dry = seat.dry(job, rec, capsys)
    seat.sb.crash_on = 1
    code, out = seat.enter(job, rec, capsys, dry=dry)
    assert code == PARTWAY, out
    assert seat.notices(job) == [] and len(seat.sb.tabs[M1][0]["rows"]) == 1
    with pytest.raises(Refused):  # an entry begun holds the take: only its own confirm finishes it
        wj.release(seat.lane, job, by="workrunner")
    code, out = seat.enter(job, rec, capsys, dry=dry)
    assert code == DONE, out
    rows = seat.sb.tabs[M1][0]["rows"]
    assert sorted(rows) == [0, 1] and [len(w[1]) for w in seat.sb.writes] == [1, 1]
    notices = seat.notices(job)
    assert len(notices) == 2 and all(n["status"] == "entered" for n in notices)
    assert "row 1." in notices[0]["text"] and "row 2." in notices[1]["text"]
    assert len(seat.wakes()) == 2
    code, out = seat.enter(job, rec, capsys, dry=dry)
    assert code == DONE and out.get("already") is True
    assert len(seat.notices(job)) == 2 and len(seat.wakes()) == 2


def test_a_confirm_cut_short_after_the_delivered_record_finishes_with_no_second_email(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    job, plan = _ready(seat, capsys)
    rec = seat.record(job, plan, {"f1": three(read(0, OFFER, "offer", 15000))})
    dry = seat.dry(job, rec, capsys)
    calls = []

    def cut(lane, path, job_id, why):
        calls.append(job_id)
        if len(calls) == 1:
            raise OSError("the volume answered EIO")

    monkeypatch.setattr(enter_apply.smd_stop, "set_aside", cut)
    code, _out = seat.enter(job, rec, capsys, dry=dry)
    assert code == PARTWAY and seat.row(job)["state"] == "delivered"
    (nid,) = seat.wakes()
    sent = seat.lane._daemon_state(nid)["wake"]
    seat.lane._write_state(nid, wake={**sent, "pending": False, "outcome": "sent"})  # the daemon sent it
    code, out = seat.enter(job, rec, capsys, dry=dry)
    assert code == DONE, out
    assert [n["id"] for n in seat.notices(job)] == [nid] and seat.wakes() == [] and len(seat.sb.writes) == 1


def test_a_tab_changed_between_the_plan_and_the_confirm_exits_5_and_writes_nothing(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    job, plan = _ready(seat, capsys)
    rec = seat.record(job, plan, {"f1": three(read(0, OFFER, "offer", 15000))})
    dry = seat.dry(job, rec, capsys)
    seat.sb.tabs[M1][0]["rows"][0] = {"demand_amount": "90000", "demand_date": "2026-10-01", "note": "typed by staff"}
    cursor = arrivals.cursor("negotiation", M1, data=seat.state)
    code, out = seat.enter(job, rec, capsys, dry=dry)
    assert code == CHANGED and out["changed"] is True
    assert seat.sb.writes == [] and seat.notices(job) == []
    assert arrivals.cursor("negotiation", M1, data=seat.state) == cursor
    assert seat.row(job)["state"] == "running"


def test_a_tab_edited_between_the_plan_and_the_confirm_exits_5_even_when_the_rows_would_not_move(
    tmp_path, monkeypatch, capsys
):
    """A staff edit to a row's note leaves code's placement the same, but the reads were made against the
    tab as it was: nothing is written and the workspace reads again."""
    demand = {
        "row": 0,
        "demand_amount": "100000",
        "demand_date": "2026-09-01",
        "note": "Our demand, per 'D.pdf' letter",
    }
    seat = _seeded(tmp_path, monkeypatch, rows=[demand])
    _one_offer(seat)
    job, plan = _ready(seat, capsys)
    rec = seat.record(job, plan, {"f1": three(read(0, OFFER, "offer", 15000))})
    seat.sb.tabs[M1][0]["rows"][0]["note"] = "Our demand, per 'D.pdf' letter; called the adjuster 10/6"
    code, out = seat.enter(job, rec, capsys)
    assert code == CHANGED and "changed since the workspace read it" in out["reason"]
    assert seat.sb.writes == [] and seat.notices(job) == []


def test_the_cursor_never_moves_past_a_file_not_handled(tmp_path, monkeypatch, capsys):
    """Twenty-two offer-named files: the run reads the twenty oldest, one of which could not be fetched.
    The cursor moves past the nineteen handled and the file nobody needed to read, and nowhere else."""
    seat = _seeded(tmp_path, monkeypatch)
    for n in range(22):
        seat.sb.add_file(
            f"o{n:02d}",
            f"Offer copy {n}",
            carrier_email(f"Letter {n}, no figure in it.", 5),
            f"2026-10-05T{n:02d}:00:00Z",
        )
    seat.sb.add_file("x1", "Records", b"records", "2026-10-07T00:00:00Z", ext=".pdf")
    job, plan = _ready(seat, capsys)
    assert len(plan["planned"]) == 20 and plan["left"] == 2
    rec = seat.record(job, plan, {}, failed={"o03"})
    code, out = seat.enter(job, rec, capsys)
    assert code == DONE, out
    cur = arrivals.cursor("negotiation", M1, data=seat.state)
    assert {"o03", "o20", "o21"}.isdisjoint(cur)
    assert {f"o{n:02d}" for n in range(20)} - {"o03"} <= set(cur) and "x1" in cur
    attempts = state_mod.load(seat.state / state_mod.ATTEMPTS, {})
    assert attempts == {"o03": 1}
    assert state_mod.load(seat.state / state_mod.NOT_READ, {}) == {M1: ["x1"]}


def test_a_carriers_acceptance_enters_its_own_row_and_its_email(tmp_path, monkeypatch, capsys):
    demand = {
        "row": 0,
        "demand_amount": "100000",
        "demand_date": "2026-09-01",
        "note": "Our demand, per 'Demand 9-1.pdf' letter",
    }
    seat = _seeded(tmp_path, monkeypatch, rows=[demand])
    seat.sb.add_file("a1", "Settlement acceptance", carrier_email(ACCEPT, 12), "2026-10-12T17:00:00Z")
    job, plan = _ready(seat, capsys)
    rec = seat.record(job, plan, {"a1": three(read(0, ACCEPT, "acceptance", None))})
    code, out = seat.enter(job, rec, capsys)
    assert code == DONE, out
    row = seat.sb.tabs[M1][0]["rows"][1]
    assert row["offer_date"] == "2026-10-12" and "offer_amount" not in row
    assert row["note"].startswith("Sample Mutual acceptance; answers our demand of 9/1/26")
    assert [n["text"] for n in seat.notices(job)] == [
        'Acceptance on matter 200123, "Doe v. Example".\n'
        'Sample Mutual accepted our demand dated 9/1/26, per "Settlement acceptance.eml" email.\n'
        "Entered in Negotiation Details, row 2."
    ]


def test_a_disputed_offer_is_read_three_runs_then_alerts_smd_and_enters_nothing(tmp_path, monkeypatch, capsys):
    """Only one of three reads names the offer: code cannot settle it. The file stays new for two more
    runs; after the third it is kept for SMD and the run's proof pages SMD. Nothing is entered and the
    firm is sent nothing about it."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    alone = [[read(0, OFFER, "offer", 15000)], [], []]
    for run in range(3):
        job, plan = _ready(seat, capsys)
        assert plan["planned"] == ["f1"], run
        code, out = seat.enter(job, seat.record(job, plan, {"f1": alone}), capsys)
        assert code == DONE, out
        assert seat.notices(job) == [] and seat.sb.writes == []
        kept = "f1" not in arrivals.cursor("negotiation", M1, data=seat.state)
        assert kept is (run < 2), run
    held = state_mod.load(seat.state / "held.json", [])
    assert [(h["file_id"], h["kind"], h["channel"]) for h in held] == [("f1", "offer", "triage")]
    assert [a["code"] for a in seat.client.alerts] == ["review_held"]
    assert state_mod.load(seat.state / state_mod.RETRYING, {}) == {}


def test_a_record_that_leaves_out_a_planned_file_is_refused(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    job, plan = _ready(seat, capsys)
    rec = seat.record(job, plan, {"f1": three(read(0, OFFER, "offer", 15000))})
    rec["documents"] = []
    code, out = seat.enter(job, rec, capsys)
    assert code == REFUSED and "leaves out" in out["refused"]
    assert seat.sb.writes == []


def test_a_file_changed_after_it_was_read_exits_5(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    job, plan = _ready(seat, capsys)
    rec = seat.record(job, plan, {"f1": three(read(0, OFFER, "offer", 15000))})
    seat.sb.blobs["f1"] = carrier_email(OFFER2)
    code, out = seat.enter(job, rec, capsys)
    assert code == CHANGED and seat.sb.writes == []


def test_the_firms_own_letter_reciting_an_offer_enters_nothing(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    when = datetime(2026, 10, 8, 17, 0, tzinfo=timezone.utc)
    body = "Our client has received an offer of $15,000 from the carrier."
    seat.sb.add_file(
        "l1",
        "Letter re offer",
        eml("Pat Lawyer <pat@firmlaw.example>", "Lien Desk <liens@provider.example>", when, body),
        "2026-10-08T17:00:00Z",
    )
    job, plan = _ready(seat, capsys)
    code, out = seat.enter(
        job, seat.record(job, plan, {"l1": three(read(0, body, "offer", 15000, sender=FROM_US, to=LIEN_DESK))}), capsys
    )
    assert code == DONE, out
    assert seat.sb.writes == [] and seat.notices(job) == []
    assert "l1" in arrivals.cursor("negotiation", M1, data=seat.state)  # settled: not read again, SMD not told
    assert seat.client.alerts == [] and not state_mod.load(seat.state / "held.json", [])


def test_a_run_whose_envelope_names_no_firm_domain_decides_nothing(tmp_path, monkeypatch, capsys):
    """Who sent an email is held to the firm's own mail domains; a run that names none refuses."""
    from jobs.negotiation import enter_plan

    firm = enter_plan.firm_of({"firm_domains": ["FirmLaw.example"], "firm_names": ["Example Law Group", " "]})
    assert firm.domains == {"firmlaw.example"} and firm.names == ("Example Law Group",)
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    job, plan = _ready(seat, capsys)
    env_path = seat.lane.job_dir(job) / "envelope.json"
    env = json.loads(env_path.read_text())
    env_path.write_text(json.dumps({**env, "firm_domains": []}))
    code, out = seat.enter(job, seat.record(job, plan, {"f1": three(read(0, OFFER, "offer", 15000))}), capsys)
    assert code == REFUSED and "firm mail domain" in out["refused"] and seat.sb.writes == []


def test_a_crash_between_the_delivered_record_and_the_wake_files_finishes_with_the_same_notice_ids(
    tmp_path, monkeypatch, capsys
):
    """The broker recorded the run delivered and answered with its notice ids, then the seat died before
    the notices' wake files were written. The same confirm records it again: the broker answers with the
    SAME ids, so each notice gets its one wake and the firm one email, never a second."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    job, plan = _ready(seat, capsys)
    rec = seat.record(job, plan, {"f1": three(read(0, OFFER, "offer", 15000))})
    dry = seat.dry(job, rec, capsys)
    real, calls = seat.lane._notice_wake, []

    def cut(nid: str) -> None:
        calls.append(nid)
        if len(calls) == 1:
            raise OSError("the volume answered EIO")
        real(nid)

    monkeypatch.setattr(seat.lane, "_notice_wake", cut)
    code, _out = seat.enter(job, rec, capsys, dry=dry)
    assert code == PARTWAY and seat.row(job)["state"] == "delivered" and seat.wakes() == []
    code, out = seat.enter(job, rec, capsys, dry=dry)
    assert code == DONE, out
    (notice,) = seat.notices(job)
    assert calls == [notice["id"], notice["id"]] and seat.wakes() == [notice["id"]]


def test_a_matter_whose_contacts_name_nobody_still_enters_what_two_reads_agree_on(tmp_path, monkeypatch, capsys):
    """Who the other side is is read from the document, never matched against the matter's contacts, which are
    often not filled in."""
    seat = _seeded(tmp_path, monkeypatch)
    seat.sb.other[M1] = []
    seat.sb.add_file("a1", "Settlement acceptance", carrier_email(ACCEPT, 12), "2026-10-12T17:00:00Z")
    job, plan = _ready(seat, capsys)
    code, out = seat.enter(job, seat.record(job, plan, {"a1": three(read(0, ACCEPT, "acceptance", None))}), capsys)
    assert code == DONE and [o["status"] for o in out["outcomes"]] == ["enter"], out


def _given(seat, capsys, ids):
    code = pbw.run_given(seat.lane, ids, "workrunner")
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0, out
    return out


def test_a_hold_and_check_plans_and_decides_given_files_with_no_job_and_writes_nothing(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat, "f2", "Offer 10-09", 9, OFFER2)  # listed first, saved later
    _one_offer(seat, "f1", "Offer 10-05", 5, OFFER)
    cursor = arrivals.cursor("negotiation", M1, data=seat.state)
    plan = _given(seat, capsys, ["f2", "f1"])
    assert [d["file_id"] for d in plan["documents"]] == ["f1", "f2"] and plan["not_found"] == []
    reads = {"f1": three(read(0, OFFER, "offer", 15000)), "f2": three(read(0, OFFER2, "offer", 22500))}
    rec = seat.record("dry-sitting-negotiation-1", plan, reads)
    code = ebw.dry_given(seat.lane, "dry-sitting-negotiation-1", rec, "workrunner")
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == DONE and out["dry_run"] is True and out["digest"]
    assert [(o["file_id"], o["status"], o["row"]) for o in out["outcomes"]] == [("f1", "enter", 0), ("f2", "enter", 1)]
    assert seat.sb.writes == [] and seat.ledger.recent() == []
    assert arrivals.cursor("negotiation", M1, data=seat.state) == cursor
    assert not (seat.state / "held.json").exists() and not (seat.state / state_mod.ATTEMPTS).exists()


def test_the_held_plan_names_every_file_held_or_still_retrying_oldest_first(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat, "f1", "Offer 10-05", 5, OFFER)
    _one_offer(seat, "f2", "Offer 10-09", 9, OFFER2)
    state_mod.dump(seat.state / "held.json", [{"matter_id": M1, "matter_number": "200123", "file_id": "f2"}])
    state_mod.dump(seat.state / state_mod.ATTEMPTS, {state_mod.held_key("f1"): 2, "f9": 1})
    plan = _given(seat, capsys, None)
    assert [d["file_id"] for d in plan["documents"]] == ["f1", "f2"]
    assert [d["held_attempts"] for d in plan["documents"]] == [2, 0]


def test_the_held_plan_reads_files_held_on_two_matters_and_stops_once_all_are_found(tmp_path, monkeypatch, capsys):
    # The held set on the firm's seat spans many matters (2026-12-09): the loop's early stop compared the
    # found files' records, not their ids, and every held plan past its first matter raised TypeError.
    m2, m3 = "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"
    seat = _seeded(tmp_path, monkeypatch)
    seat.sb.matter(m2, number="200124", title="Roe v. Example")
    seat.sb.matter(m3, number="200125", title="Poe v. Example")
    _one_offer(seat, "f1", "Offer 10-05", 5, OFFER)
    seat.sb.add_file("f2", "Offer 10-09", carrier_email(OFFER2, 9), "2026-10-09T17:00:00Z", mid=m2)
    listed: list[str] = []
    real = seat.sb.list_files
    monkeypatch.setattr(seat.sb, "list_files", lambda mid: listed.append(mid) or real(mid))
    plan = _given(seat, capsys, ["f2", "f1"])
    assert [d["file_id"] for d in plan["documents"]] == ["f1", "f2"] and plan["not_found"] == []
    assert m3 not in listed


def test_the_held_index_names_each_held_files_matter_and_counters_and_fetches_nothing(tmp_path, monkeypatch, capsys):
    # A hold-and-check pages the held set from this (2026-12-13: the held set fetched and read whole ran past the
    # workspace's 900 s seat call three times): it reads the lane's state alone, never the firm's files.
    m2 = "22222222-2222-4222-8222-222222222222"
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat, "f1", "Offer 10-05", 5, OFFER)

    def never(*_a, **_k):
        raise AssertionError("the held index reached the firm's files")

    monkeypatch.setattr(pbw, "open_seat", never)
    monkeypatch.setattr(pbw.view_mod.doc_text, "fetch", never)
    monkeypatch.setattr(seat.sb, "list_files", never)
    state_mod.dump(seat.state / "held.json", [{"matter_id": M1, "matter_number": "200123", "file_id": "f2"}])
    state_mod.dump(
        seat.state / state_mod.ATTEMPTS,
        {state_mod.held_key("f1"): 2, state_mod.held_key("f7"): 1, "held:f8": 2, "f9": 1},
    )
    state_mod.dump(seat.state / state_mod.RETRYING, {m2: {"number": "200124", "title": "", "files": {"f7": []}}})
    assert pbw.run_ids(seat.lane, "workrunner") == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    got = [(r["file_id"], r["matter_id"], r["held"], r["held_attempts"]) for r in out["held"]]
    assert got == [
        ("f2", M1, True, 0),
        ("f1", "", False, 2),
        ("f7", m2, False, 1),
        ("f8", "", False, 0),
    ]  # counted under older instructions
    assert [r["file_id"] for r in out["held"]] == pbw.view_mod.held_ids(seat.state)[0]  # the --held set, exactly
    assert out["max_docs"] == 20 and "documents" not in out
    with pytest.raises(SystemExit):
        pbw.main(["--files", "f1", "--ids-only", "--by", "workrunner"])  # ids-only goes with --held alone


def test_a_slot_reads_at_most_twenty_documents_whatever_its_backlog_and_its_retries(tmp_path, monkeypatch, capsys):
    # The weekday slot (``job_view``): days of new offers on two matters and files the watch is still retrying
    # (``held:<file>`` counters, ``retrying.json``) are fetched at most ``scan.MAX_DOCS`` at a time, oldest first;
    # the rest wait for the next slot. Nothing a held count grows to reaches one plan read.
    m2 = "22222222-2222-4222-8222-222222222222"
    seat = _seeded(tmp_path, monkeypatch)
    seat.sb.matter(m2, number="200124", title="Roe v. Example")
    seat.sb.add_file("g0", "Intake", b"intake", "2026-09-01T00:00:00Z", mid=m2, ext=".pdf")
    arrivals.commit("negotiation", m2, seat.sb.list_files(m2), data=seat.state)
    for n in range(23):
        seat.sb.add_file(f"f{n:02d}", f"Offer {n}", carrier_email(OFFER, 5), f"2026-10-05T{n:02d}:00:00Z")
    for n in range(4):
        seat.sb.add_file(f"g{n + 1}", f"Offer g{n}", carrier_email(OFFER2, 4), f"2026-10-04T{n:02d}:00:00Z", mid=m2)
    state_mod.dump(seat.state / state_mod.ATTEMPTS, {state_mod.held_key("f00"): 2, "held:g1": 1, "f01": 1})
    state_mod.dump(seat.state / state_mod.RETRYING, {m2: {"number": "200124", "title": "", "files": {"g1": []}}})
    fetched: list[str] = []
    real = pbw.view_mod.doc_text.fetch
    monkeypatch.setattr(pbw.view_mod.doc_text, "fetch", lambda *a: fetched.append(str(a[2]["id"])) or real(*a))
    plan = seat.plan(seat.submit(), capsys)
    assert plan["max_docs"] == 20 and len(plan["planned"]) == 20 and plan["left"] == 7
    assert plan["planned"][:4] == ["g1", "g2", "g3", "g4"] and plan["planned"][4:] == [f"f{n:02d}" for n in range(16)]
    assert sorted(fetched) == sorted(plan["planned"])


# ---- the plan read's command line and its refusals, end to end -------------------------------------


def _workspace_argv(**kw):
    """The argv each workspace path sends the seat (workrunner_adapters/seat_negotiation.py ``plan_argv``),
    after ``<python> -m jobs.negotiation.plan_by_workspace``."""
    from workrunner_adapters.seat_negotiation import plan_argv

    argv = plan_argv({"JOBS_PYTHON": "/py"}, **kw)
    assert argv[:3] == ["/py", "-m", "jobs.negotiation.plan_by_workspace"]
    return argv[3:]


@pytest.mark.parametrize(
    "kw, want",
    [
        ({"job": "01HZZZZZZZZZZZZZZZZZZZNEGO"}, ("job", "01HZZZZZZZZZZZZZZZZZZZNEGO")),  # Monday's slot
        ({"job": "x", "files": ["f1", "f2"]}, ("files", ["f1", "f2"])),  # the capped rehearsal's slot
        ({"job": "x", "held": True}, ("ids", None)),  # the hold-and-check's held index
        ({"job": "01HZZZZZZZZZZZZZZZZZZZNEGO", "dry": True}, ("job", "01HZZZZZZZZZZZZZZZZZZZNEGO")),  # a dry read
    ],
)
def test_every_argv_the_workspace_sends_is_accepted_by_the_seats_parser(monkeypatch, kw, want):
    """The seat's own parser (``plan_by_workspace.main``) on the exact argv each workspace path builds: none
    is an argparse refusal (exit 2 with a usage line), each reaches the read it names."""
    seen = []
    monkeypatch.setattr(pbw.workspace_take, "daemon_env", lambda b: None)
    monkeypatch.setattr(pbw, "build", lambda: "lane")
    monkeypatch.setattr(
        pbw.workspace_plan, "run", lambda lane, job, r, by, dry=False: seen.append(("job", job, by)) or 0
    )
    monkeypatch.setattr(pbw, "run_given", lambda lane, ids, by: seen.append(("files", ids, by)) or 0)
    monkeypatch.setattr(pbw, "run_ids", lambda lane, by: seen.append(("ids", None, by)) or 0)
    assert pbw.main(_workspace_argv(**kw)) == 0
    assert seen == [(*want, "workrunner")]


def _refusal(seat, capsys, job, by="workrunner", lane="seat"):
    """The seat's plan read as Monday's slot sends it, its one line, and what the workspace makes of it."""
    import subprocess

    from workrunner_adapters import seat_negotiation, sitting

    code = pbw.workspace_plan.run(seat.lane if lane == "seat" else None, job, pbw.READER, by=by)
    line = capsys.readouterr().out.strip().splitlines()[-1]
    out = json.loads(line)

    class Ops(seat_negotiation.NegotiationOps):
        layout = {"JOBS_PYTHON": "/py"}

        def _root(self, argv, stdin=b""):
            return subprocess.CompletedProcess(argv, code, (line + "\n").encode(), b"")

    got = Ops().op_negotiation_plan(job)
    return code, out, got, sitting.read_ending("plan", got["error"])


def test_each_plan_refusal_reaches_the_ending_as_its_fixed_code(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    waiting = seat.submit()
    cases = {
        "bad_by": _refusal(seat, capsys, waiting, by="someone"),
        "no_lane": _refusal(seat, capsys, waiting, lane=None),
    }
    cases["no_job"] = _refusal(seat, capsys, "01HZZZZZZZZZZZZZZZZZZNOJOB")
    (seat.queue / f"{waiting}.json").rename(seat.tmp / "set-aside.json")  # waiting, its queue envelope gone
    cases["no_envelope"] = _refusal(seat, capsys, waiting)
    (seat.tmp / "set-aside.json").rename(seat.queue / f"{waiting}.json")
    seat.take(waiting)
    wj.end(seat.lane, waiting, by="workrunner", code="no_capacity")
    cases["not_waiting"] = _refusal(seat, capsys, waiting)  # ended: what a replay of a past slot meets
    for code, (rc, out, got, ending) in cases.items():
        assert rc == 2 and out["code"] == code, (code, out)
        assert got == {"ok": False, "error": f"refused:{code}"}
        assert ending == f"plan_refused:{code}" and "exit" not in ending


def test_a_seat_released_before_refusal_codes_still_gives_the_fixed_code(monkeypatch):
    """The seat on the firm's workspace today prints its refusal's words and no code; each is named by the
    seat's own fixed words, and the words never reach the ending."""
    from workrunner_adapters.seat_take import refusal_code

    old = {
        "bad_by": "only the work runner reads this way (--by workrunner)",
        "no_lane": "this seat runs no negotiation lane",
        "no_job": "there is no negotiation job 01HZZZ",
        "not_waiting": "job 01HZZZ is delivered; only a waiting job or one the workspace runs is checked",
        "no_envelope": "job 01HZZZ has no envelope on this seat",
        "unlabelled": "the run names no firm mail domain",  # no fixed words to name: never passed through
    }
    assert {c: refusal_code({"ok": False, "refused": w}) for c, w in old.items()} == {c: c for c in old}


def test_a_taken_slot_keeps_its_envelope_for_the_plan(tmp_path, monkeypatch, capsys):
    """Monday's slot is taken before its plan is read (lane_sitting ``run_lane_job``: take, then lay_out); the
    take keeps the envelope in the job's own folder and a copy in the queue, so the plan read finds it."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    job = seat.submit()
    seat.take(job)
    assert pbw.workspace_take.envelope(seat.lane, job)
    assert seat.plan(job, capsys)["planned"] == ["f1"]


def test_a_scans_text_is_each_kept_transcription_of_every_scanned_page(tmp_path, monkeypatch):
    """The seat transcribes nothing: a scan's texts are the ways its every scanned page is already kept
    (the store of paid page text). A way missing a page is not a transcription of the document."""
    from jobs.matter import paid, store
    from jobs.negotiation import doc_text

    root, sha = tmp_path / "store", "a" * 64
    kept = store.PageStore(root, lane="negotiation", log=lambda _m: None)
    for way in ("aaaaaaaaaaa1", "bbbbbbbbbbb2"):
        for n in (1, 2):
            kept.put(sha, n, way, f"{way} page {n}", M1, stop_reason="end_turn")
    kept.put(sha, 1, "ccccccccccc3", "ccc page 1", M1, stop_reason="end_turn")
    blob = tmp_path / "scan.pdf"
    blob.write_bytes(b"%PDF made-up scan")

    def text_of(path, ext, ocr):
        pages = []
        for n in (1, 2):
            with paid.page(sha, n, "render"):
                pages.append(ocr(b"png"))
        return "\n".join(pages), 2

    monkeypatch.setattr(doc_text.text_mod, "text_of", text_of)
    monkeypatch.setattr(doc_text, "fetch", lambda seat, mid, f, scratch: blob)
    f = {"id": "s1", "name": "Offer scan", "ext": ".pdf", "created": "2026-10-01T00:00:00Z"}
    got = doc_text.read(None, M1, f, tmp_path, root)
    assert got["scan"] is True
    assert got["transcriptions"] == [
        "aaaaaaaaaaa1 page 1\naaaaaaaaaaa1 page 2",
        "bbbbbbbbbbb2 page 1\nbbbbbbbbbbb2 page 2",
    ]
    assert got["text"] == got["transcriptions"][0]
    assert doc_text.read(None, M1, f, tmp_path, None)["transcriptions"] == []


def _letter(lines: list[str]) -> bytes:
    """A made-up letter as a Word file: no mail address anywhere, only a letterhead and an addressee."""
    import io

    import docx

    d = docx.Document()
    for line in lines:
        d.add_paragraph(line)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


FIRM_DEMAND = "Our client demands $100,000 to resolve all claims arising from the collision."
CARRIER_OFFER = "Sample Mutual offers $18,000 to resolve your client's claim in full."


def test_the_firms_letter_alone_enters_nothing_and_the_carriers_letter_enters_as_received(
    tmp_path, monkeypatch, capsys
):
    """A letter shows no mail address. The firm's own, saved by itself, shows no sending: nothing is entered,
    kept or said. A carrier's letter, its letterhead a logo the text does not hold, is an event as received."""
    seat = _seeded(tmp_path, monkeypatch)
    ours = [
        "Example Law Group LLP",
        "October 1, 2026",
        "Sample Mutual",
        "Re: Dana Example",
        "Dear Claims:",
        FIRM_DEMAND,
    ]
    theirs = ["October 8, 2026", "Pat Lawyer", "Re: Dana Example", "Dear Pat Lawyer:", CARRIER_OFFER, "Casey Adjuster"]
    seat.sb.add_file("d1", "Demand letter", _letter(ours), "2026-10-01T17:00:00Z", ext=".docx")
    seat.sb.add_file("o1", "Offer letter", _letter(theirs), "2026-10-08T17:00:00Z", ext=".docx")
    job, plan = _ready(seat, capsys)
    assert plan["firm"]["names"] == ["Example Law Group LLP", "Pat Lawyer"]
    unsent = read(0, FIRM_DEMAND, "demand", 100000, sender=said("our_firm", "Example Law Group"),
                  to=said("paying_side", "Sample Mutual"), sent={"by": "nothing", "message": None, "words": ""})  # fmt: skip
    offer = read(0, CARRIER_OFFER, "offer", 18000, sender=said("paying_side", "Casey Adjuster"),
                 to=said("our_firm", "Pat Lawyer"))  # fmt: skip
    code, out = seat.enter(job, seat.record(job, plan, {"d1": three(unsent), "o1": three(offer)}), capsys)
    assert code == DONE, out
    assert [(o["file_id"], o["status"], o["stop"]) for o in out["outcomes"]] == [
        ("d1", "not_an_event", "not_sent"),
        ("o1", "enter", ""),
    ]
    rows = seat.sb.tabs[M1][0]["rows"]
    assert list(rows) == [0] and rows[0]["offer_amount"] == "18000" and "demand_amount" not in rows[0]
    assert seat.client.alerts == [] and len(seat.notices(job)) == 1


def test_a_dry_read_plans_an_ended_job_and_a_plain_read_refuses_it_with_its_reason(tmp_path, monkeypatch, capsys):
    """A past request replayed at $0 (the readiness sweep's dry sitting) is no waiting job: ``--dry`` reads its
    plan whatever its state, read only; without it the reader refuses and says why, never only an exit code."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    job = seat.submit()
    seat.take(job)
    wj.end(seat.lane, job, by="workrunner", code="no_capacity", cents=0)
    code = pbw.workspace_plan.run(seat.lane, job, pbw.READER, by="workrunner")
    refused = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == pbw.workspace_plan.REFUSED and refused["code"] == "not_waiting"
    code = pbw.workspace_plan.run(seat.lane, job, pbw.READER, by="workrunner", dry=True)
    plan = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and plan["planned"] == ["f1"]
    assert seat.row(job)["state"] == "failed"  # read only: the row never moved
