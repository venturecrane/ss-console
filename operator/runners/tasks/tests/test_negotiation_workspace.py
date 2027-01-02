"""The negotiation watch on the firm's workspace, the seat's side: the take and its release edge, the
read-only plan, and the writer that enters what code decides from the workspace's readers' lists, once.

Each test was seen failing with its guard switched off. Made-up matters, files and words only
(``negotiation_ws_kit``).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from negotiation_ws_kit import M1, Seat, aside, both, carrier_email, eml, event

from tasks import workspace_take
from tasks import arrivals
from tasks.hand_delivery import Refused
from tasks.negotiation import enter_apply, enter_by_workspace as ebw, plan_by_workspace as pbw
from tasks.negotiation import state as state_mod, votes, workspace_task as wj
from tasks.workspace_write import CHANGED, DONE, PARTWAY, REFUSED

OFFER = "We are authorized to offer $15,000 to resolve all claims."
OFFER2 = "Our client now offers $22,500 in full settlement."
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
    task = seat.submit()
    seat.take(task)
    return task, seat.plan(task, capsys)


# ---- the take and the ledger's release edge ---------------------------------------------------


def test_a_taken_run_goes_back_to_waiting_and_the_old_route_cannot_use_the_edge(tmp_path, monkeypatch):
    seat = _seeded(tmp_path, monkeypatch)
    task = seat.submit()
    seat.take(task)
    assert seat.row(task)["state"] == "running" and seat.row(task)["reason"].startswith("workrunner")
    workspace_take.release(seat.work_kind, task, by="workrunner", b=wj.BINDING)
    assert seat.row(task)["state"] == "queued" and seat.row(task)["reason"].startswith("task_for_workspace: ")
    assert seat.client.audit_types()[-1] == "NEGOTIATION_TASK_RELEASED"
    other = seat.ledger.read_task(task)
    assert other is not None
    seat.ledger.record(task, "running", {"reason": "claimed by the seat's own route"})
    try:
        seat.ledger.record(task, "queued", {"reason": "task_for_workspace: negotiation"})
    except ValueError as exc:
        assert "illegal transition running -> queued" in str(exc)
    else:
        raise AssertionError("the release edge moved a row the workspace never took")


def test_the_take_and_its_end_carry_their_run_record_to_the_audit_row(tmp_path, monkeypatch):
    seat = _seeded(tmp_path, monkeypatch)
    task = seat.submit()
    seat.take(task)
    workspace_take.end(seat.work_kind, task, by="workrunner", code="no_capacity", cents=30, b=wj.BINDING)
    rows = [json.loads(r["metadata"]) for r in seat.client.audit]
    assert rows[-2]["run"]["event"] == "start" and rows[-1]["run"]["event"] == "stop"
    assert seat.row(task)["state"] == "failed" and seat.row(task)["cents"] == 30


# ---- the plan reads and writes nothing --------------------------------------------------------


def test_the_plan_names_the_offer_files_the_others_and_the_tabs_and_writes_nothing(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    seat.sb.add_file("f2", "Medical records", b"records", "2026-10-06T00:00:00Z", ext=".pdf")
    task = seat.submit()
    before = arrivals.cursor("negotiation", M1, data=seat.state)
    plan = seat.plan(task, capsys)  # a waiting task: a hold-and-check run reads it before any take
    m = plan["matters"][0]
    assert plan["planned"] == ["f1"] and [d["file_id"] for d in plan["documents"]] == ["f1"]
    doc = plan["documents"][0]
    assert doc["matter_id"] == M1 and doc["sha256"] and "We are authorized to offer $15,000" in doc["text"]
    assert plan["seen"] and plan["firm"]["domains"] == ["firmlaw.example"] and plan["earlier"] == []
    assert m["tabs"] == [{"tab": 1, "name": "Dana Example", "rows": []}]
    assert m["known"] == {
        "other_parties": ["Sample Mutual"],
        "claim_numbers": [],
        "dates_of_loss": [],
        "other_matters": [],
    } and (plan["asks"], plan["readers"]) == (votes.ASKS, votes.READERS)
    assert arrivals.cursor("negotiation", M1, data=seat.state) == before
    assert seat.row(task)["state"] == "queued" and seat.sb.writes == []


# ---- the writer -------------------------------------------------------------------------------


def test_an_offer_is_entered_and_the_firm_gets_one_email(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    task, plan = _ready(seat, capsys)
    rec = seat.record(task, plan, both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(task, rec, capsys)
    assert [(o["status"], o["side"], o["kind"], o["row"]) for o in dry["outcomes"]] == [("enter", "theirs", "offer", 1)]
    code, out = seat.enter(task, rec, capsys, dry=dry)
    assert code == DONE, out
    assert seat.sb.tabs[M1][0]["rows"][0]["offer_amount"] == "15000"
    assert seat.sb.tabs[M1][0]["rows"][0]["offer_date"] == "2026-10-05"
    texts = [n["text"] for n in seat.notices(task)]
    assert texts == [
        'New offer on matter 915260, "Doe v. Example".\n'
        'Sample Mutual offer of $15,000 dated 10/5/26, per "Offer 10-05.eml" email.\n'
        "Entered in Negotiation Details, row 1."
    ]
    assert seat.row(task)["state"] == "delivered" and len(seat.wakes()) == 1
    assert arrivals.cursor("negotiation", M1, data=seat.state).keys() == {"f0", "f1"}


def test_a_write_cut_short_after_one_row_finishes_with_the_same_confirm_once(tmp_path, monkeypatch, capsys):
    """Two files, two offers. The vendor drops the connection after the first file's row went in. The
    same confirm finishes: the first row is not written again, and the firm still gets BOTH emails,
    because the confirmed plan, not a re-plan or the write's second answer, drives the notices."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat, "f1", "Offer 10-05", 5, OFFER)
    _one_offer(seat, "f2", "Offer 10-09", 9, OFFER2)
    task, plan = _ready(seat, capsys)
    reads = both(
        event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05"),
        event([("f2", 0)], OFFER2, "offer", 22500, "2026-10-09"),
    )
    rec = seat.record(task, plan, reads)
    dry = seat.dry(task, rec, capsys)
    seat.sb.crash_on = 1
    code, out = seat.enter(task, rec, capsys, dry=dry)
    assert code == PARTWAY, out
    assert seat.notices(task) == [] and len(seat.sb.tabs[M1][0]["rows"]) == 1
    with pytest.raises(Refused):  # an entry begun holds the take: only its own confirm finishes it
        workspace_take.release(seat.work_kind, task, by="workrunner", b=wj.BINDING)
    code, out = seat.enter(task, rec, capsys, dry=dry)
    assert code == DONE, out
    rows = seat.sb.tabs[M1][0]["rows"]
    assert sorted(rows) == [0, 1] and [len(w[1]) for w in seat.sb.writes] == [1, 1]
    notices = seat.notices(task)
    assert len(notices) == 2 and all(n["status"] == "entered" for n in notices)
    assert "row 1." in notices[0]["text"] and "row 2." in notices[1]["text"]
    assert len(seat.wakes()) == 2
    code, out = seat.enter(task, rec, capsys, dry=dry)
    assert code == DONE and out.get("already") is True
    assert len(seat.notices(task)) == 2 and len(seat.wakes()) == 2


@pytest.mark.parametrize("asks", ["v0", "v999", None])
def test_a_finished_run_asked_again_in_a_form_this_seat_does_not_read_is_already_entered(
    tmp_path, monkeypatch, capsys, asks
):
    """The workspace and the seat are released apart: the record is of an older or a newer version's instructions."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    task, plan = _ready(seat, capsys)
    rec = seat.record(task, plan, both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(task, rec, capsys)
    assert seat.enter(task, rec, capsys, dry=dry)[0] == DONE
    before = (len(seat.sb.writes), len(seat.notices(task)), len(seat.wakes()))
    other = {**rec, "asks": asks, "matters": "a shape of its own"}
    assert seat.dry(task, other, capsys).get("already") is True
    code, out = seat.enter(task, other, capsys, dry=dry)
    assert code == DONE and out.get("already") is True
    assert (len(seat.sb.writes), len(seat.notices(task)), len(seat.wakes())) == before == (1, 1, 1)


def test_a_confirm_cut_short_after_the_delivered_record_finishes_with_no_second_email(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    task, plan = _ready(seat, capsys)
    rec = seat.record(task, plan, both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(task, rec, capsys)
    calls = []

    def cut(work_kind, path, task_id, why):
        calls.append(task_id)
        if len(calls) == 1:
            raise OSError("the volume answered EIO")

    monkeypatch.setattr(enter_apply.smd_stop, "set_aside", cut)
    code, _out = seat.enter(task, rec, capsys, dry=dry)
    assert code == PARTWAY and seat.row(task)["state"] == "delivered"
    (nid,) = seat.wakes()
    sent = seat.work_kind._daemon_state(nid)["wake"]
    seat.work_kind._write_state(nid, wake={**sent, "pending": False, "outcome": "sent"})  # the daemon sent it
    code, out = seat.enter(task, rec, capsys, dry=dry)
    assert code == DONE, out
    assert [n["id"] for n in seat.notices(task)] == [nid] and seat.wakes() == [] and len(seat.sb.writes) == 1


def test_a_tab_changed_between_the_plan_and_the_confirm_exits_5_and_writes_nothing(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    task, plan = _ready(seat, capsys)
    rec = seat.record(task, plan, both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(task, rec, capsys)
    seat.sb.tabs[M1][0]["rows"][0] = {"demand_amount": "90000", "demand_date": "2026-10-01", "note": "typed by staff"}
    cursor = arrivals.cursor("negotiation", M1, data=seat.state)
    code, out = seat.enter(task, rec, capsys, dry=dry)
    assert code == CHANGED and out["changed"] is True
    assert seat.sb.writes == [] and seat.notices(task) == []
    assert arrivals.cursor("negotiation", M1, data=seat.state) == cursor
    assert seat.row(task)["state"] == "running"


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
    task, plan = _ready(seat, capsys)
    rec = seat.record(task, plan, both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    seat.sb.tabs[M1][0]["rows"][0]["note"] = "Our demand, per 'D.pdf' letter; called the adjuster 10/6"
    code, out = seat.enter(task, rec, capsys)
    assert code == CHANGED and "changed since the workspace read it" in out["reason"]
    assert seat.sb.writes == [] and seat.notices(task) == []


def test_the_cursor_never_moves_past_a_file_not_handled(tmp_path, monkeypatch, capsys):
    """Twenty-two offer-named files, twenty a run: the run reads the twenty oldest, one of which could not be fetched.
    The cursor moves past the nineteen handled and the file nobody needed to read, and nowhere else."""
    monkeypatch.setattr(pbw.view_mod.scan_mod, "MAX_DOCS", 20)
    seat = _seeded(tmp_path, monkeypatch)
    for n in range(22):
        seat.sb.add_file(
            f"o{n:02d}",
            f"Offer copy {n}",
            carrier_email(f"Letter {n}, no figure in it.", 5),
            f"2026-10-05T{n:02d}:00:00Z",
        )
    seat.sb.add_file("x1", "Records", b"records", "2026-10-07T00:00:00Z", ext=".pdf")
    task, plan = _ready(seat, capsys)
    assert len(plan["planned"]) == 20 and plan["left"] == 2
    rec = seat.record(task, plan, both(), failed=("o03",))
    code, out = seat.enter(task, rec, capsys)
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
    task, plan = _ready(seat, capsys)
    rec = seat.record(task, plan, both(event([("a1", 0)], ACCEPT, "acceptance", None, "2026-10-12", answers_row=1)))
    code, out = seat.enter(task, rec, capsys)
    assert code == DONE, out
    row = seat.sb.tabs[M1][0]["rows"][1]
    assert row["offer_date"] == "2026-10-12" and "offer_amount" not in row
    assert row["note"].startswith("Sample Mutual acceptance; accepts our 9/1/26 figure of $100,000")
    assert [n["text"] for n in seat.notices(task)] == [
        'Acceptance on matter 915260, "Doe v. Example".\n'
        'Sample Mutual accepted our demand dated 9/1/26, per "Settlement acceptance.eml" email.\n'
        "Entered in Negotiation Details, row 2."
    ]


def test_a_record_that_leaves_out_a_planned_file_is_refused(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    task, plan = _ready(seat, capsys)
    rec = seat.record(task, plan, both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    rec["documents"] = []
    code, out = seat.enter(task, rec, capsys)
    assert code == REFUSED and "leaves out" in out["refused"]
    assert seat.sb.writes == []


def test_a_file_changed_after_it_was_read_exits_5(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    task, plan = _ready(seat, capsys)
    rec = seat.record(task, plan, both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    seat.sb.blobs["f1"] = carrier_email(OFFER2)
    code, out = seat.enter(task, rec, capsys)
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
    task, plan = _ready(seat, capsys)
    code, out = seat.enter(
        task, seat.record(task, plan, both(asides=[aside([("l1", 0)], "not_between_sides", 15000, firm=True)])), capsys
    )
    assert code == DONE, out
    assert seat.sb.writes == [] and seat.notices(task) == []
    assert "l1" in arrivals.cursor("negotiation", M1, data=seat.state)  # settled: not read again, SMD not told
    assert seat.client.alerts == [] and not state_mod.load(seat.state / "held.json", [])


def test_a_run_whose_envelope_names_no_firm_domain_decides_nothing(tmp_path, monkeypatch, capsys):
    """Who sent an email is held to the firm's own mail domains; a run that names none refuses."""
    from tasks.negotiation import enter_plan

    firm = enter_plan.firm_of({"firm_domains": ["FirmLaw.example"], "firm_names": ["Example Law Group", " "]})
    assert firm.domains == {"firmlaw.example"} and firm.names == ("Example Law Group",)
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    task, plan = _ready(seat, capsys)
    env_path = seat.work_kind.task_dir(task) / "envelope.json"
    env = json.loads(env_path.read_text())
    env_path.write_text(json.dumps({**env, "firm_domains": []}))
    code, out = seat.enter(
        task, seat.record(task, plan, both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05"))), capsys
    )
    assert code == REFUSED and "firm mail domain" in out["refused"] and seat.sb.writes == []


def test_a_crash_between_the_delivered_record_and_the_wake_files_finishes_with_the_same_notice_ids(
    tmp_path, monkeypatch, capsys
):
    """The broker recorded the run delivered and answered with its notice ids, then the seat died before
    the notices' wake files were written. The same confirm records it again: the broker answers with the
    SAME ids, so each notice gets its one wake and the firm one email, never a second."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    task, plan = _ready(seat, capsys)
    rec = seat.record(task, plan, both(event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05")))
    dry = seat.dry(task, rec, capsys)
    real, calls = seat.work_kind._notice_wake, []

    def cut(nid: str) -> None:
        calls.append(nid)
        if len(calls) == 1:
            raise OSError("the volume answered EIO")
        real(nid)

    monkeypatch.setattr(seat.work_kind, "_notice_wake", cut)
    code, _out = seat.enter(task, rec, capsys, dry=dry)
    assert code == PARTWAY and seat.row(task)["state"] == "delivered" and seat.wakes() == []
    code, out = seat.enter(task, rec, capsys, dry=dry)
    assert code == DONE, out
    (notice,) = seat.notices(task)
    assert calls == [notice["id"], notice["id"]] and seat.wakes() == [notice["id"]]


def test_a_matter_whose_contacts_name_nobody_still_enters_what_the_readers_agree_on(tmp_path, monkeypatch, capsys):
    """Who the other side is is read from the document, never matched against the matter's contacts, which are
    often not filled in."""
    seat = _seeded(tmp_path, monkeypatch)
    seat.sb.other[M1] = []
    seat.sb.add_file("a1", "Settlement acceptance", carrier_email(ACCEPT, 12), "2026-10-12T17:00:00Z")
    task, plan = _ready(seat, capsys)
    code, out = seat.enter(
        task, seat.record(task, plan, both(event([("a1", 0)], ACCEPT, "acceptance", None, "2026-10-12"))), capsys
    )
    assert code == DONE and [o["status"] for o in out["outcomes"]] == ["enter"], out


def _given(seat, capsys, ids):
    code = pbw.run_given(seat.work_kind, ids, "workrunner")
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0, out
    return out


def test_a_hold_and_check_plans_and_decides_given_files_with_no_task_and_writes_nothing(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat, "f2", "Offer 10-09", 9, OFFER2)  # listed first, saved later
    _one_offer(seat, "f1", "Offer 10-05", 5, OFFER)
    cursor = arrivals.cursor("negotiation", M1, data=seat.state)
    plan = _given(seat, capsys, ["f2", "f1"])
    assert [d["file_id"] for d in plan["documents"]] == ["f1", "f2"] and plan["not_found"] == []
    reads = both(
        event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05"),
        event([("f2", 0)], OFFER2, "offer", 22500, "2026-10-09"),
    )
    rec = seat.record("dry-sitting-negotiation-1", plan, reads)
    code = ebw.dry_given(seat.work_kind, "dry-sitting-negotiation-1", rec, "workrunner")
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == DONE and out["dry_run"] is True and out["digest"]
    assert [(o["file_id"], o["status"], o["row"]) for o in out["outcomes"]] == [("f1", "enter", 1), ("f2", "enter", 2)]
    assert seat.sb.writes == [] and seat.ledger.recent() == []
    assert arrivals.cursor("negotiation", M1, data=seat.state) == cursor
    assert not (seat.state / "held.json").exists() and not (seat.state / state_mod.ATTEMPTS).exists()


def test_the_held_plan_names_every_file_held_or_kept_new_oldest_first(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat, "f1", "Offer 10-05", 5, OFFER)
    _one_offer(seat, "f2", "Offer 10-09", 9, OFFER2)
    state_mod.dump(seat.state / "held.json", [{"matter_id": M1, "matter_number": "915260", "file_id": "f2"}])
    state_mod.dump(seat.state / state_mod.ATTEMPTS, {"f1": 2, "f9": 1})
    state_mod.dump(seat.state / state_mod.RETRYING, {M1: {"number": "915260", "title": "", "files": {"f1": []}}})
    plan = _given(seat, capsys, None)
    assert [d["file_id"] for d in plan["documents"]] == ["f1", "f2"]


def test_the_held_plan_reads_files_held_on_two_matters_and_stops_once_all_are_found(tmp_path, monkeypatch, capsys):
    # The held set on the firm's seat spans many matters (2026-12-09): the loop's early stop compared the
    # found files' records, not their ids, and every held plan past its first matter raised TypeError.
    m2, m3 = "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"
    seat = _seeded(tmp_path, monkeypatch)
    seat.sb.matter(m2, number="915261", title="Roe v. Example")
    seat.sb.matter(m3, number="915262", title="Poe v. Example")
    _one_offer(seat, "f1", "Offer 10-05", 5, OFFER)
    seat.sb.add_file("f2", "Offer 10-09", carrier_email(OFFER2, 9), "2026-10-09T17:00:00Z", mid=m2)
    listed: list[str] = []
    real = seat.sb.list_files
    monkeypatch.setattr(seat.sb, "list_files", lambda mid: listed.append(mid) or real(mid))
    plan = _given(seat, capsys, ["f2", "f1"])
    assert [d["file_id"] for d in plan["documents"]] == ["f1", "f2"] and plan["not_found"] == []
    assert m3 not in listed


def test_the_held_index_names_each_held_files_matter_and_failed_reads_and_fetches_nothing(
    tmp_path, monkeypatch, capsys
):
    # A hold-and-check pages the held set from this (2026-12-13: the held set fetched and read whole ran past the
    # workspace's 900 s seat call three times): it reads the kind's state alone, never the firm's files.
    m2 = "22222222-2222-4222-8222-222222222222"
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat, "f1", "Offer 10-05", 5, OFFER)

    def never(*_a, **_k):
        raise AssertionError("the held index reached the firm's files")

    monkeypatch.setattr(pbw, "open_seat", never)
    monkeypatch.setattr(pbw.view_mod.doc_text, "fetch", never)
    monkeypatch.setattr(seat.sb, "list_files", never)
    state_mod.dump(seat.state / "held.json", [{"matter_id": M1, "matter_number": "915260", "file_id": "f2"}])
    state_mod.dump(
        seat.state / state_mod.ATTEMPTS,
        {"held:v2:f1": 2, "f7": 1, "f9": 1},  # an earlier release's counter, and a failed read of a file not kept
    )
    state_mod.dump(seat.state / state_mod.RETRYING, {m2: {"number": "915261", "title": "", "files": {"f7": []}}})
    assert pbw.run_ids(seat.work_kind, "workrunner") == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    got = [(r["file_id"], r["matter_id"], r["held"], r["attempts"]) for r in out["held"]]
    assert got == [
        ("f2", M1, True, 0),
        ("f7", m2, False, 1),
    ]
    assert [r["file_id"] for r in out["held"]] == pbw.view_mod.held_ids(seat.state)[0]  # the --held set, exactly
    assert out["max_docs"] == pbw.view_mod.scan_mod.MAX_DOCS and "documents" not in out
    with pytest.raises(SystemExit):
        pbw.main(["--files", "f1", "--ids-only", "--by", "workrunner"])  # ids-only goes with --held alone


def test_a_slot_reads_at_most_so_many_documents_whatever_its_backlog_and_its_retries(tmp_path, monkeypatch, capsys):
    # The weekday slot (``task_view``): days of new offers on two matters and files the watch is still retrying
    # (``held:<file>`` counters, ``retrying.json``) are fetched at most ``scan.MAX_DOCS`` at a time, oldest first;
    # the rest wait for the next slot. Nothing a held count grows to reaches one plan read.
    monkeypatch.setattr(pbw.view_mod.scan_mod, "MAX_DOCS", 20)
    m2 = "22222222-2222-4222-8222-222222222222"
    seat = _seeded(tmp_path, monkeypatch)
    seat.sb.matter(m2, number="915261", title="Roe v. Example")
    seat.sb.add_file("g0", "Intake", b"intake", "2026-09-01T00:00:00Z", mid=m2, ext=".pdf")
    arrivals.commit("negotiation", m2, seat.sb.list_files(m2), data=seat.state)
    for n in range(23):
        seat.sb.add_file(f"f{n:02d}", f"Offer {n}", carrier_email(OFFER, 5), f"2026-10-05T{n:02d}:00:00Z")
    for n in range(4):
        seat.sb.add_file(f"g{n + 1}", f"Offer g{n}", carrier_email(OFFER2, 4), f"2026-10-04T{n:02d}:00:00Z", mid=m2)
    state_mod.dump(seat.state / state_mod.ATTEMPTS, {"f00": 2, "g1": 1})
    state_mod.dump(seat.state / state_mod.RETRYING, {m2: {"number": "915261", "title": "", "files": {"g1": []}}})
    fetched: list[str] = []
    real = pbw.view_mod.doc_text.fetch
    monkeypatch.setattr(pbw.view_mod.doc_text, "fetch", lambda *a: fetched.append(str(a[2]["id"])) or real(*a))
    plan = seat.plan(seat.submit(), capsys)
    assert plan["max_docs"] == 20 and len(plan["planned"]) == 20 and plan["left"] == 7
    assert plan["planned"][:4] == ["g1", "g2", "g3", "g4"] and plan["planned"][4:] == [f"f{n:02d}" for n in range(16)]
    assert sorted(fetched) == sorted(plan["planned"])


# ---- the plan read's command line and its refusals, end to end -------------------------------------


def _workspace_argv(**kw):
    """The argv each workspace path sends the seat (document_deliverables/seat/calls/seat_negotiation.py ``plan_argv``),
    after ``<python> -m tasks.negotiation.plan_by_workspace``."""
    from document_deliverables.seat.calls.seat_negotiation import plan_argv

    argv = plan_argv({"TASKS_PYTHON": "/py"}, **kw)
    assert argv[:3] == ["/py", "-m", "tasks.negotiation.plan_by_workspace"]
    return argv[3:]


@pytest.mark.parametrize(
    "kw, want",
    [
        ({"task": "01HZZZZZZZZZZZZZZZZZZZNEGO"}, ("job", "01HZZZZZZZZZZZZZZZZZZZNEGO")),  # Monday's slot
        ({"task": "x", "files": ["f1", "f2"]}, ("files", ["f1", "f2"])),  # the capped rehearsal's slot
        ({"task": "x", "held": True}, ("ids", None)),  # the hold-and-check's held index
        ({"task": "01HZZZZZZZZZZZZZZZZZZZNEGO", "dry": True}, ("job", "01HZZZZZZZZZZZZZZZZZZZNEGO")),  # a dry read
    ],
)
def test_every_argv_the_workspace_sends_is_accepted_by_the_seats_parser(monkeypatch, kw, want):
    """The seat's own parser (``plan_by_workspace.main``) on the exact argv each workspace path builds: none
    is an argparse refusal (exit 2 with a usage line), each reaches the read it names."""
    seen = []
    monkeypatch.setattr(pbw.workspace_take, "daemon_env", lambda b: None)
    monkeypatch.setattr(pbw, "build", lambda: "work_kind")
    monkeypatch.setattr(
        pbw.workspace_plan, "run", lambda work_kind, task, r, by, dry=False: seen.append(("job", task, by)) or 0
    )
    monkeypatch.setattr(pbw, "run_given", lambda work_kind, ids, by: seen.append(("files", ids, by)) or 0)
    monkeypatch.setattr(pbw, "run_ids", lambda work_kind, by: seen.append(("ids", None, by)) or 0)
    assert pbw.main(_workspace_argv(**kw)) == 0
    assert seen == [(*want, "workrunner")]


def _refusal(seat, capsys, task, by="workrunner", work_kind="seat"):
    """The seat's plan read as Monday's slot sends it, its one line, and what the workspace makes of it."""
    import subprocess

    from document_deliverables.support import sitting
    from document_deliverables.seat.calls import seat_negotiation

    code = pbw.workspace_plan.run(seat.work_kind if work_kind == "seat" else None, task, pbw.READER, by=by)
    line = capsys.readouterr().out.strip().splitlines()[-1]
    out = json.loads(line)

    class Ops(seat_negotiation.NegotiationOps):
        layout = {"TASKS_PYTHON": "/py"}

        def _root(self, argv, stdin=b""):
            return subprocess.CompletedProcess(argv, code, (line + "\n").encode(), b"")

    got = Ops().op_negotiation_plan(task)
    return code, out, got, sitting.read_ending("plan", got["error"])


def test_each_plan_refusal_reaches_the_ending_as_its_fixed_code(tmp_path, monkeypatch, capsys):
    seat = _seeded(tmp_path, monkeypatch)
    waiting = seat.submit()
    cases = {
        "bad_by": _refusal(seat, capsys, waiting, by="someone"),
        "no_lane": _refusal(seat, capsys, waiting, work_kind=None),
    }
    cases["no_job"] = _refusal(seat, capsys, "01HZZZZZZZZZZZZZZZZZZNOJOB")
    (seat.queue / f"{waiting}.json").rename(seat.tmp / "set-aside.json")  # waiting, its queue envelope gone
    cases["no_envelope"] = _refusal(seat, capsys, waiting)
    (seat.tmp / "set-aside.json").rename(seat.queue / f"{waiting}.json")
    seat.take(waiting)
    workspace_take.end(seat.work_kind, waiting, by="workrunner", code="no_capacity", b=wj.BINDING)
    cases["not_waiting"] = _refusal(seat, capsys, waiting)  # ended: what a replay of a past slot meets
    for code, (rc, out, got, ending) in cases.items():
        assert rc == 2 and out["code"] == code, (code, out)
        assert got == {"ok": False, "error": f"refused:{code}"}
        assert ending == f"plan_refused:{code}" and "exit" not in ending


def test_a_seat_released_before_refusal_codes_still_gives_the_fixed_code(monkeypatch):
    """The seat on the firm's workspace today prints its refusal's words and no code; each is named by the
    seat's own fixed words, and the words never reach the ending."""
    from document_deliverables.seat.calls.seat_take import refusal_code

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
    take keeps the envelope in the task's own folder and a copy in the queue, so the plan read finds it."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    task = seat.submit()
    seat.take(task)
    assert pbw.workspace_take.envelope(seat.work_kind, task)
    assert seat.plan(task, capsys)["planned"] == ["f1"]


def test_a_scans_text_is_each_kept_transcription_of_every_scanned_page(tmp_path, monkeypatch):
    """The seat transcribes nothing: a scan's texts are the ways its every scanned page is already kept
    (the store of paid page text). A way missing a page is not a transcription of the document."""
    from document_deliverables.matter_file.papers import paid, store
    from tasks.negotiation import doc_text

    root, sha = tmp_path / "store", "a" * 64
    kept = store.PageStore(root, work_kind="negotiation", log=lambda _m: None)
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


def test_a_dry_read_plans_an_ended_task_and_a_plain_read_refuses_it_with_its_reason(tmp_path, monkeypatch, capsys):
    """A past request replayed at $0 (a dry sitting) is no waiting task: ``--dry`` reads its
    plan whatever its state, read only; without it the reader refuses and says why, never only an exit code."""
    seat = _seeded(tmp_path, monkeypatch)
    _one_offer(seat)
    task = seat.submit()
    seat.take(task)
    workspace_take.end(seat.work_kind, task, by="workrunner", code="no_capacity", cents=0, b=wj.BINDING)
    code = pbw.workspace_plan.run(seat.work_kind, task, pbw.READER, by="workrunner")
    refused = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == pbw.workspace_plan.REFUSED and refused["code"] == "not_waiting"
    code = pbw.workspace_plan.run(seat.work_kind, task, pbw.READER, by="workrunner", dry=True)
    plan = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and plan["planned"] == ["f1"]
    assert seat.row(task)["state"] == "failed"  # read only: the row never moved
