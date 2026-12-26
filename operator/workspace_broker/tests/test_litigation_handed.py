"""An asked-for litigation list, deadlines report or discovery breakdown is handed to the firm's workspace
(2026-12-25): the seat's safeguards run first and unchanged, what it costs and how many lists were delivered stay the
litigation ledger's, and the one reply says what the run counted. Real broker, verbs and ledgers; every value is
invented."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import handover, handover_return, job_intake, job_measures, litigation_handed, seat_note, smd_owed
from workspace_broker.litigation_ledger import SubmitRefused, validate_envelope
from workspace_broker.litigation_report import ACTS, REPORTS
from workspace_broker.tests import test_litigation_verbs as lv
from workspace_broker.tests.test_litigation_verbs import seat  # noqa: F401 - the fixture is used by name

ASKS = {
    "status": "Send me a fresh litigation status list.",
    "deadlines": "Please send me the deadlines report and statute report for Avery's cases in litigation.",
    "discovery12": "Please go ahead with the 12-section discovery breakdown on all litigated files.",
    "reassign": "Please move Pat's cases to Dana.",
}
SETTINGS = (
    "          folder_name: 'Litigation Status'\n          deadlines_folder_name: 'Deadlines'\n"
    "          discovery_breakdown: 'on'\n          staff_reassignment: 'enabled'\n"
)
FILED = [{"file_id": "F-1", "name": "list.xlsx", "bytes": 10, "sha256": "e" * 64}]


def _yaml(extra: str = "", **over: str) -> str:
    return lv._yaml(**over).replace("          folder_name: 'Litigation Status'\n", SETTINGS + extra)


@pytest.fixture
def handing(seat, monkeypatch):
    """The seat with every report switched on and requests handed; ``on(False)`` turns the hand-over off."""
    broker, db, yaml_path, queue, firm = seat
    broker.audit_db_path = db
    yaml_path.write_text(_yaml())
    broker.litigation._now = lambda: datetime.now(timezone.utc)  # the ledgers date by the real clock
    state = {"on": True}
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST}) if state["on"] else frozenset())
    return broker, db, yaml_path, queue, firm, lambda on: state.update(on=on)


def _rows(db: str, table: str = "smd_owed") -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]  # noqa: S608 - the table is one of this test's own names
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _ref(n: int) -> str:
    return f"<ask-{n}@mail.firm.example>"


def _ask(broker, n: int = 1, **over) -> dict:
    return lv.submit(broker, message_ref=_ref(n), **over)


def _handed(broker, db: str, n: int = 1, **over) -> str:
    """One request handed; its row's id."""
    out = _ask(broker, n, **over)
    assert out.get("handed_to_workspace") is True, out
    return next(r["id"] for r in _rows(db) if r["request_ref"] == _ref(n))


def _record(broker, owed: str, state: str = "running", **fields) -> dict:
    return lv.call(broker, "litigation_job_record", pid=1, uid=0, job_id=owed, state=state, fields=fields)


def _lists(db: str, owed: str) -> list[dict]:
    """The accepted envelopes on the request's row, each under its own id."""
    kept = next(json.loads(r["envelope_json"]) for r in _rows(db) if r["id"] == owed)
    return kept.get("submitted") or []


def _list(db: str, owed: str, n: int = 0) -> str:
    return _lists(db, owed)[n]["id"]


def _month(broker) -> int:
    return broker.litigation.month_cents()[1]


def _reply(db: str, owed: str) -> str:
    return next(r["text"] for r in _rows(db, "handover_deliveries") if r["owed_id"] == owed)


@pytest.mark.parametrize("report", REPORTS)
def test_a_document_report_is_handed_with_its_checked_envelope_and_one_that_acts_is_queued(handing, report) -> None:
    broker, db, _y, queue, _f, _on = handing
    out = _ask(broker, request_text=ASKS[report], scope={"attorneys": ["Avery"]})
    if report in ACTS:
        assert out["accepted"] is True and out["report"] == report, out
        assert _rows(db) == [] and len(lv.queued(queue)) == 1
        return
    assert out["handed_to_workspace"] is True and out["accepted"] is False, out
    assert lv.queued(queue) == [] and _rows(db, "litigation_jobs") == []  # its ledger row opens at its first build
    (row,) = _rows(db)
    kept = json.loads(row["envelope_json"])
    (one,) = kept["submitted"]
    block = one["envelope"]
    assert validate_envelope(block) == block and block.get("report", "status") == report
    assert block["requester"] == lv.ADMIN and block["message_ref"] == _ref(1) == row["request_ref"]
    assert kept["lane"] == "litigation"
    assert kept["matter"] == {"id": lv.LIBRARY, "number": block["file_to_matter_number"]}
    assert row["matter_number"] == block["file_to_matter_number"] != ""


def test_a_scheduled_list_is_never_handed(handing) -> None:
    broker, db, yaml_path, queue, _f, _on = handing
    yaml_path.write_text(_yaml(cron=lv.LIVE_CRON))
    assert lv.scheduled(broker)["accepted"] is True
    assert _rows(db) == [] and len(lv.queued(queue)) == 1


def test_a_request_root_submits_is_queued_never_handed(handing) -> None:
    """Only an email turn's submit is handed: root's carries an email's id too, so the peer is what tells them apart."""
    broker, db, _y, queue, _f, _on = handing
    assert lv.submit(broker, pid=1, uid=0, message_ref=_ref(1))["accepted"] is True
    assert _rows(db) == [] and len(lv.queued(queue)) == 1


def test_a_list_the_workspace_is_building_keeps_no_one_elses_from_the_seats_queue(handing) -> None:
    """Refused as underway, the second person would be told of a list that is never sent to them."""
    broker, db, _y, queue, _f, on = handing
    _record(broker, _list(db, _handed(broker, db, 1)), stage="build")
    on(False)
    assert _ask(broker, 2, requester="second@firm.example")["accepted"] is True
    assert len(lv.queued(queue)) == 1


@pytest.mark.parametrize(
    ("why", "said"),
    [
        ("asker", "Named Administrator"),
        ("skill", "is not listed"),
        ("on_request", "not switched on on request"),
        ("target", "where the status list is filed is not authored"),
        ("no_budget", "budget is not authored"),
        ("spent", "budget is spent"),
        ("breakdown", "discovery breakdown is not switched on"),
    ],
)
def test_what_the_seat_refuses_today_opens_no_row(handing, why, said) -> None:
    broker, db, yaml_path, queue, firm, _on = handing
    over: dict = {}
    if why == "asker":
        over = {"requester": "stranger@firm.example"}
    elif why == "skill":
        yaml_path.write_text(_yaml(enabled="false"))
    elif why == "on_request":
        yaml_path.write_text(_yaml(manual="false"))
    elif why == "target":
        yaml_path.write_text(_yaml(library=""))
    elif why == "no_budget":
        firm.write_text(lv.FIRM.format(budget=0))
    elif why == "spent":  # by a list the workspace is building
        _record(broker, _list(db, _handed(broker, db, 9)), stage="build", cents=100)
        firm.write_text(lv.FIRM.format(budget=1))
    else:
        yaml_path.write_text(_yaml().replace("discovery_breakdown: 'on'", "discovery_breakdown: 'off'"))
        over = {"request_text": ASKS["discovery12"]}
    before = (_rows(db), _rows(db, "litigation_jobs"))
    out = _ask(broker, **over)
    assert out["accepted"] is False and said in out["reason"] and "handed_to_workspace" not in out, out
    assert (_rows(db), _rows(db, "litigation_jobs")) == before and lv.queued(queue) == []


def test_one_ask_is_never_both_handed_and_queued(handing) -> None:
    broker, db, _y, queue, _f, on = handing
    on(False)
    assert _ask(broker, 1)["accepted"] is True
    on(True)
    again = _ask(broker, 1)  # queued before the switch: refused as today
    assert again["accepted"] is False and "already queued" in again["reason"] and _rows(db) == []
    owed = _handed(broker, db, 2)
    _handed(broker, db, 2)
    _record(broker, _list(db, owed), stage="build")
    _handed(broker, db, 2)  # the same email again, its list being built
    assert len(_rows(db)) == 1 and len(lv.queued(queue)) == 1


def test_a_second_persons_ask_for_the_same_cases_is_its_own_request(handing) -> None:
    """Each asker gets their own reply, so neither is refused underway nor added to the other's row."""
    broker, db, *_ = handing
    _record(broker, _list(db, _handed(broker, db, 1)), stage="build")
    _handed(broker, db, 2, requester="second@firm.example")
    asked = [json.loads(r["envelope_json"])["submitted"][0]["envelope"]["requester"] for r in _rows(db)]
    assert asked == [lv.ADMIN, "second@firm.example"]


def test_the_month_counts_a_build_that_stopped_and_a_cost_told_late(handing) -> None:
    broker, db, *_ = handing
    owed = _handed(broker, db)
    _record(broker, _list(db, owed), stage="build")
    _record(broker, _list(db, owed), cents=900)
    assert _month(broker) == 900
    assert handover.end_could_not(db, lambda _row: "row", owed, sorted(handover.COULD_NOT)[0]) is True
    (job,) = _rows(db, "litigation_jobs")
    assert (job["id"], job["state"], job["cents"]) == (_list(db, owed), "failed", 900)
    _record(broker, _list(db, owed), "failed", cents=1300)
    assert _month(broker) == 1300 and _rows(db, "litigation_jobs")[0]["state"] == "failed"


def test_an_end_whose_page_did_not_land_leaves_the_build_running(handing) -> None:
    broker, db, *_ = handing
    owed = _handed(broker, db)
    _record(broker, _list(db, owed), stage="build")
    assert handover.end_could_not(db, lambda _row: None, owed, sorted(handover.COULD_NOT)[0]) is False
    (job,) = _rows(db, "litigation_jobs")
    assert job["state"] == "running" and job["reply_key"] is None


def _used(broker, job: str = "") -> int:
    return broker.litigation.list_allowance(job)["used"]


def test_a_list_holds_its_place_in_the_allowance_from_its_first_build_to_its_end(handing) -> None:
    broker, db, yaml_path, *_ = handing
    yaml_path.write_text(_yaml("          litigation_list_allowance_per_cycle: 1\n"))
    first, second = _handed(broker, db, 1), _handed(broker, db, 2)
    dated = _handed(broker, db, 3, request_text=ASKS["deadlines"])
    one, two = _list(db, first), _list(db, second)
    assert _used(broker) == 0  # asked, not begun
    _record(broker, two, stage="running_0")  # the later ask is built first
    _record(broker, _list(db, dated), stage="running_0")  # another report is no list
    assert (_used(broker, two), _used(broker, one)) == (0, 1)
    _record(broker, two, stage="built")
    assert _used(broker, one) == 1  # built and not yet delivered
    handover_return.deliver(db, None, second, "new_document", FILED, [], message="Attached is the list.")
    assert _used(broker, one) == 1
    _record(broker, one, stage="running_0")
    handover.end_could_not(db, lambda _row: "row", first, sorted(handover.COULD_NOT)[0])
    assert _used(broker) == 1


def test_a_build_that_stopped_leaves_the_last_place_to_another_list(handing) -> None:
    """Four of five delivered, and a fifth list's build stopped on its checks while its request is still open."""
    broker, db, yaml_path, *_ = handing
    yaml_path.write_text(_yaml("          litigation_list_allowance_per_cycle: 5\n"))
    for n in range(4):
        owed = _handed(broker, db, n)
        _record(broker, _list(db, owed), stage="built")
        handover_return.deliver(db, None, owed, "new_document", FILED, [], message="Attached is the list.")
    a, b = _list(db, _handed(broker, db, 8)), _list(db, _handed(broker, db, 9))
    _record(broker, a, stage="running_2")
    _record(broker, a, stage=litigation_handed.STOPPED)
    _record(broker, b, stage="running_0")
    assert _used(broker, b) == 4
    _record(broker, b, stage="built")
    _record(broker, a, stage="running_2")  # started again once the other has the place
    assert _used(broker, a) == 5


@pytest.mark.parametrize(
    ("report", "counted", "line"),
    [
        ("status", {"matters_total": 12, "matters_reread": 3, "flags_new": 0},
         "Matters covered: 12. Re-read because their files changed since the last list: 3."),
        ("discovery12", {"matters_total": 7}, "Matters covered: 7."),
        ("deadlines", {},
         "A case can hold filed papers that were never entered as filed, so the statute report shows each case's "
         "count of court-named documents to check before treating it as unfiled."),
    ],
)  # fmt: skip
def test_the_reply_carries_the_runs_counts_once(handing, report, counted, line) -> None:
    broker, db, *_ = handing
    owed = _handed(broker, db, request_text=ASKS[report])
    _record(broker, _list(db, owed), stage="built", cents=5, **counted)
    said = "The list you asked for is saved."
    assert handover_return.deliver(db, None, owed, "new_document", FILED, [], message=said)["delivered"] is True
    again = handover_return.deliver(db, None, owed, "new_document", FILED, [], message=said)
    assert again["code"] == "already_delivered"
    assert _reply(db, owed) == f"{said}\n\n{line}"
    (job,) = _rows(db, "litigation_jobs")
    assert job["state"] == "delivered" and job["reply_key"] == "1:delivered"  # it owes no second reply
    _record(
        broker, _list(db, owed), "delivered", cents=9
    )  # a cost told after the end still counts, and moves nothing else
    (late,) = _rows(db, "litigation_jobs")
    assert late["cents"] == 9 and late["state"] == "delivered" and late["reply_key"] == "1:delivered"


def test_an_answer_says_no_counts_and_ends_the_build_failed(handing) -> None:
    broker, db, *_ = handing
    owed = _handed(broker, db)
    _record(broker, _list(db, owed), stage="built", matters_total=12)
    handover_return.deliver(db, None, owed, "answer", [], [], message="No open case matches those names.")
    assert _reply(db, owed) == "No open case matches those names."
    assert _rows(db, "litigation_jobs")[0]["state"] == "failed"


def test_only_an_open_handed_request_opens_a_ledger_row(handing) -> None:
    broker, db, *_ = handing
    owed = _handed(broker, db)
    handover_return.deliver(db, None, owed, "answer", [], [], message="Answered without a build.")
    for job in (owed, "01M5TEST000000000000000000"):
        with pytest.raises(ValueError, match="no such job"):
            broker.litigation._db.record(job, "running", {"stage": "build"})
    assert _rows(db, "litigation_jobs") == []


def test_a_seat_that_lifts_limits_says_so_in_the_block(handing, monkeypatch) -> None:
    broker, db, *_ = handing
    monkeypatch.setattr(job_measures, "lifted", lambda *_a: True)
    owed = _handed(broker, db)
    assert _lists(db, owed)[0]["envelope"]["limits"] == "proceed"
    _record(broker, _list(db, owed), stage="build")
    assert _rows(db, "litigation_jobs")[0]["state"] == "running"


CLIENT = "0a1b2c3d-1111-4222-8333-444455556666"


def _memo(broker, n: int = 1) -> dict | None:
    """A drafting submit of the same email, its lane's checks passed."""
    env = {"request_ref": _ref(n), "requested_by": lv.ADMIN, "request_text": "And a memo, please.",
           "matter": {"id": CLIENT, "number": "2026-7"}, "document_class": "memo"}  # fmt: skip
    return job_intake.hand(broker, "drafting_job_submit", {"envelope": env})


def _reports(db: str, owed: str) -> list[str]:
    return [b["envelope"].get("report", "status") for b in _lists(db, owed)]


def _queued(broker, db: str, queue, n: int = 1, **over) -> None:
    """The submit is the seat's own job, and no hand-over row holds a list for it."""
    out = _ask(broker, n, **over)
    assert out["accepted"] is True and "handed_to_workspace" not in out, out
    assert [q["message_ref"] for q in _jobs(queue)] == [_ref(n)]


def _jobs(queue) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(queue.glob("*.json"))]


def test_an_email_that_asks_for_two_lists_keeps_both_each_with_its_own_cost_and_line(handing) -> None:
    broker, db, _y, queue, _f, _on = handing
    owed = _handed(broker, db)
    assert _handed(broker, db, request_text=ASKS["deadlines"]) == owed
    _handed(broker, db)  # and the first ask once more
    assert _reports(db, owed) == ["status", "deadlines"] and len(_rows(db)) == 1 and lv.queued(queue) == []
    row = handover_return.read_row(db, owed)
    assert row["matter_id"] == lv.LIBRARY == _lists(db, owed)[0]["envelope"]["file_to_matter_id"]
    one, two = (b["id"] for b in _lists(db, owed))
    assert len({owed, one, two}) == 3
    _record(broker, one, stage="built", cents=300, matters_total=12)
    _record(broker, two, stage="built", cents=5, counts={"dates_ahead": 4})
    assert _month(broker) == 305
    handover_return.deliver(db, None, owed, "new_document", FILED, [], message="Both are saved.")
    said = _reply(db, owed)
    assert said.index("Matters covered: 12.") < said.index("A case can hold filed papers")
    assert [(j["id"], j["state"]) for j in _rows(db, "litigation_jobs")] == [(one, "delivered"), (two, "delivered")]


def test_a_lists_row_is_on_the_operators_matter_whatever_the_turn_named(handing) -> None:
    broker, db, *_ = handing
    env = {"message_ref": _ref(1), "requester": lv.ADMIN, "request_text": "x", "matter": {"id": CLIENT, "number": "9"}}
    accepted = {"file_to_matter_id": lv.LIBRARY, "file_to_matter_number": "LIB-1"}
    job_intake.hand(broker, "litigation_job_submit", {"envelope": env}, {}, accepted)
    (row,) = _rows(db)
    assert json.loads(row["envelope_json"])["matter"] == {"id": lv.LIBRARY, "number": "LIB-1"}


def test_both_lists_end_and_come_back_with_their_request(handing) -> None:
    broker, db, *_ = handing
    owed = _handed(broker, db)
    _handed(broker, db, request_text=ASKS["discovery12"])
    for b in _lists(db, owed):
        _record(broker, b["id"], stage="built")
    code = sorted(handover.COULD_NOT)[0]
    assert handover.end_could_not(db, lambda _row: None, owed, code) is False
    assert {j["state"] for j in _rows(db, "litigation_jobs")} == {"running"}
    assert handover.end_could_not(db, lambda _row: "row", owed, code) is True
    assert {j["state"] for j in _rows(db, "litigation_jobs")} == {"failed"}


@pytest.mark.parametrize("opened", ["memo", "no_reply", "read_bound"])
def test_a_list_asked_in_an_email_that_has_another_kinds_row_is_the_seats_job(handing, monkeypatch, opened) -> None:
    broker, db, _y, queue, _f, _on = handing
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST, handover.NO_REPLY}))
    if opened == "memo":
        assert _memo(broker)["handed_to_workspace"] is True
    elif opened == "no_reply":
        assert smd_owed.record(db, None, smd_owed.KIND_NO_REPLY, _ref(1), "nothing answered", page=False)
    else:
        assert seat_note.offer(db, _ref(1))
    before = _rows(db)
    _queued(broker, db, queue)
    assert _rows(db) == before


def test_a_list_asked_in_an_email_added_to_another_persons_row_is_the_seats_job(handing) -> None:
    """That row's one reply is the other person's."""
    broker, db, _y, queue, _f, _on = handing
    _memo(broker, 1)
    (row,) = _rows(db)
    got = job_intake.Asked(ref=_ref(2), sender="", words="", matter_id="", matter_number="", document_class="")
    assert job_intake._add(db, row["id"], got, {"request_text": "The same memo, and a status list."})
    _queued(broker, db, queue, 2)
    assert _lists(db, row["id"]) == [] and len(_rows(db)) == 1


def test_a_row_another_call_opened_meanwhile_leaves_the_list_to_the_seat(handing, monkeypatch) -> None:
    broker, db, _y, queue, _f, _on = handing
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST, handover.NO_REPLY}))
    real = smd_owed.record

    def beaten(path, append, kind, ref, *a, **k):
        real(path, None, smd_owed.KIND_NO_REPLY, ref, "nothing answered", page=False)
        return real(path, append, kind, ref, *a, **k)

    monkeypatch.setattr(smd_owed, "record", beaten)
    _queued(broker, db, queue)
    assert [r["reason"] for r in _rows(db)] == [handover.NO_REPLY]


def _claimed(db, owed) -> None:
    handover_return.read_row(db, owed)


def _over(db, owed) -> None:
    handover.end_could_not(db, lambda _row: "row", owed, sorted(handover.COULD_NOT)[0])


def _answered(db, owed) -> None:
    handover_return.deliver(db, None, owed, "answer", [], [], message="Here is the answer.")


BEGUN = pytest.mark.parametrize("begun", [_claimed, _over, _answered])


@BEGUN
def test_a_list_asked_once_the_workspace_has_begun_is_the_seats_job(handing, begun) -> None:
    broker, db, _y, queue, _f, _on = handing
    owed = _handed(broker, db)
    _handed(broker, db, request_text=ASKS["discovery12"])
    begun(db, owed)
    before = _lists(db, owed)
    _handed(broker, db)  # an ask the row holds is never made a second time
    assert lv.queued(queue) == []
    _queued(broker, db, queue, request_text=ASKS["deadlines"])
    assert _lists(db, owed) == before and len(before) == 2


def test_other_work_asked_beside_an_unbegun_list_takes_the_row_and_the_list_is_queued(handing) -> None:
    """The row reads as the memo's submit alone would have opened it, with the turn's marks still on it."""
    broker, db, _y, queue, _f, _on = handing
    _memo(broker, 7)
    (alone,) = _rows(db)
    owed = _handed(broker, db)
    assert seat_note._change(
        db, _ref(1), lambda env, _row: env.update({seat_note.OPEN_KEY: {_ref(1): "t"}}) or True, switch=False
    )
    want = _lists(db, owed)[0]["envelope"]
    assert _memo(broker)["handed_to_workspace"] is True
    row = next(r for r in _rows(db) if r["id"] == owed)
    kept = json.loads(row["envelope_json"])
    assert kept.pop(seat_note.OPEN_KEY) == {_ref(1): "t"} and kept == json.loads(alone["envelope_json"])
    same = ("document_class", "matter_number", "detail", "kind", "reason", "taker", "claimed_at", "closed_at")
    assert {k: row[k] for k in same} == {k: alone[k] for k in same}
    assert handover_return.read_row(db, owed)["matter_id"] == CLIENT
    (job,) = _jobs(queue)
    assert (job["message_ref"], job["requester"], job["scope"]) == (_ref(1), lv.ADMIN, want["scope"])
    (counted,) = _rows(db, "litigation_jobs")
    assert (counted["state"], counted["handed"], counted["request_ref"]) == ("queued", None, _ref(1))
    again = _ask(broker)  # the same list asked again is the job already queued
    assert again["accepted"] is False and len(_jobs(queue)) == 1


def _owed_items(db: str) -> list[dict]:
    return [r for r in _rows(db) if r["kind"] == smd_owed.KIND_RECORDS]


@pytest.mark.parametrize("begun", [_claimed, _over, _answered, None])
def test_other_work_that_cannot_take_the_lists_row_is_smds_once(handing, begun) -> None:
    """``None``: two lists, of which the seat's queue takes one for an email."""
    broker, db, _y, queue, _f, _on = handing
    owed = _handed(broker, db)
    if begun is None:
        _handed(broker, db, request_text=ASKS["deadlines"])
    else:
        begun(db, owed)
    before = _lists(db, owed)
    for _ in range(2):
        out = _memo(broker)
        assert (out["accepted"], out["code"], out["smd_told"]) == (False, "with_smd", True)
        assert "handed_to_workspace" not in out
    (item,) = _owed_items(db)
    assert (item["request_ref"], item["matter_number"]) == (_ref(1), "2026-7") and "drafting" in item["detail"]
    assert _lists(db, owed) == before and lv.queued(queue) == []


def _refuses(_env) -> str:
    raise SubmitRefused("underway")


def test_a_list_the_seat_cannot_queue_is_smds(handing, monkeypatch) -> None:
    broker, db, *_ = handing
    _handed(broker, db)
    monkeypatch.setattr(broker.litigation._db, "submit", _refuses)
    assert _memo(broker)["handed_to_workspace"] is True
    (item,) = _owed_items(db)
    assert "list" in item["detail"] and item["closed_at"] is None


def test_a_note_after_the_end_adds_its_cost_and_nothing_else(handing) -> None:
    """Sent as the build's own word, read before the request ended: ``running`` over ``failed``."""
    broker, db, *_ = handing
    owed = _handed(broker, db)
    job = _list(db, owed)
    _record(broker, job, stage="running_1", cents=100)
    _over(db, owed)
    (was,) = _rows(db, "litigation_jobs")
    _record(broker, job, stage="built", cents=700, matters_total=9)
    _record(broker, job, stage="built", cents=400)
    (now,) = _rows(db, "litigation_jobs")
    assert now == {**was, "cents": 700, "updated_at": now["updated_at"]} and was["state"] == "failed"
    assert _month(broker) == 700
