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

from workspace_broker import handover, handover_return, job_measures
from workspace_broker.litigation_ledger import validate_envelope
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
    block = kept["submitted"]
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


@pytest.mark.parametrize("why", ["asker", "skill", "target", "budget", "breakdown"])
def test_what_the_seat_refuses_today_opens_no_row(handing, why) -> None:
    broker, db, yaml_path, queue, firm, _on = handing
    over: dict = {}
    if why == "asker":
        over = {"requester": "stranger@firm.example"}
    elif why == "skill":
        yaml_path.write_text(_yaml(enabled="false"))
    elif why == "target":
        yaml_path.write_text(_yaml(library=""))
    elif why == "budget":
        firm.write_text(lv.FIRM.format(budget=0))
    else:
        yaml_path.write_text(_yaml().replace("discovery_breakdown: 'on'", "discovery_breakdown: 'off'"))
        over = {"request_text": ASKS["discovery12"]}
    out = _ask(broker, **over)
    assert out["accepted"] is False and out["reason"] and "handed_to_workspace" not in out, out
    assert _rows(db) == [] and _rows(db, "litigation_jobs") == [] and lv.queued(queue) == []


def test_one_ask_is_never_both_handed_and_queued(handing) -> None:
    broker, db, _y, queue, _f, on = handing
    on(False)
    assert _ask(broker, 1)["accepted"] is True
    on(True)
    again = _ask(broker, 1)  # queued before the switch: refused as today
    assert again["accepted"] is False and "already queued" in again["reason"] and _rows(db) == []
    owed = _handed(broker, db, 2)
    _handed(broker, db, 2)
    _record(broker, owed, stage="build")
    _handed(broker, db, 2)  # the same email again, its list being built
    assert len(_rows(db)) == 1 and len(lv.queued(queue)) == 1


def test_a_second_persons_ask_for_the_same_cases_is_its_own_request(handing) -> None:
    """Each asker gets their own reply, so neither is refused underway nor added to the other's row."""
    broker, db, *_ = handing
    _record(broker, _handed(broker, db, 1), stage="build")
    _handed(broker, db, 2, requester="second@firm.example")
    asked = [json.loads(r["envelope_json"])["submitted"]["requester"] for r in _rows(db)]
    assert asked == [lv.ADMIN, "second@firm.example"]


def test_the_month_counts_a_build_that_stopped_and_a_cost_told_late(handing) -> None:
    broker, db, *_ = handing
    owed = _handed(broker, db)
    _record(broker, owed, stage="build")
    _record(broker, owed, cents=900)
    assert _month(broker) == 900
    assert handover.end_could_not(db, lambda _row: "row", owed, sorted(handover.COULD_NOT)[0]) is True
    (job,) = _rows(db, "litigation_jobs")
    assert (job["id"], job["state"], job["cents"]) == (owed, "failed", 900)
    _record(broker, owed, "failed", cents=1300)
    assert _month(broker) == 1300 and _rows(db, "litigation_jobs")[0]["state"] == "failed"


def test_an_end_whose_page_did_not_land_leaves_the_build_running(handing) -> None:
    broker, db, *_ = handing
    owed = _handed(broker, db)
    _record(broker, owed, stage="build")
    assert handover.end_could_not(db, lambda _row: None, owed, sorted(handover.COULD_NOT)[0]) is False
    (job,) = _rows(db, "litigation_jobs")
    assert job["state"] == "running" and job["reply_key"] is None


def test_two_lists_built_at_once_are_never_both_under_the_allowance(handing) -> None:
    broker, db, yaml_path, *_ = handing
    yaml_path.write_text(_yaml("          litigation_list_allowance_per_cycle: 1\n"))
    first, second = _handed(broker, db, 1), _handed(broker, db, 2)
    dated = _handed(broker, db, 3, request_text=ASKS["deadlines"])

    def used(job: str = "") -> int:
        return broker.litigation.list_allowance(job)["used"]

    assert used() == 0  # asked, not begun
    _record(broker, second, stage="build")  # the later ask is built first
    _record(broker, dated, stage="build")  # another report is no list
    _record(broker, first, stage="build")
    assert (used(second), used(first), used()) == (0, 1, 2)
    handover_return.deliver(db, None, second, "new_document", FILED, [], message="Attached is the list.")
    assert (used(second), used(first)) == (0, 1)
    handover.end_could_not(db, lambda _row: "row", first, sorted(handover.COULD_NOT)[0])
    assert used() == 1


@pytest.mark.parametrize(
    ("report", "counted", "line"),
    [
        ("status", {"matters_total": 12, "matters_reread": 3, "flags_new": 0},
         "Matters covered: 12. Re-read because their files changed since the last list: 3."),
        ("discovery12", {"matters_total": 7}, "Matters covered: 7."),
    ],
)  # fmt: skip
def test_the_reply_carries_the_runs_counts_once(handing, report, counted, line) -> None:
    broker, db, *_ = handing
    owed = _handed(broker, db, request_text=ASKS[report])
    _record(broker, owed, stage="built", cents=5, **counted)
    said = "The list you asked for is saved."
    assert handover_return.deliver(db, None, owed, "new_document", FILED, [], message=said)["delivered"] is True
    again = handover_return.deliver(db, None, owed, "new_document", FILED, [], message=said)
    assert again["code"] == "already_delivered"
    assert _reply(db, owed) == f"{said}\n\n{line}"
    (job,) = _rows(db, "litigation_jobs")
    assert job["state"] == "delivered" and job["reply_key"] == "1:delivered"  # it owes no second reply
    _record(broker, owed, "delivered", cents=9)  # a cost told after the end still counts, and moves nothing else
    (late,) = _rows(db, "litigation_jobs")
    assert late["cents"] == 9 and late["state"] == "delivered" and late["reply_key"] == "1:delivered"


def test_an_answer_says_no_counts_and_ends_the_build_failed(handing) -> None:
    broker, db, *_ = handing
    owed = _handed(broker, db)
    _record(broker, owed, stage="built", matters_total=12)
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
    assert json.loads(_rows(db)[0]["envelope_json"])["submitted"]["limits"] == "proceed"
    _record(broker, owed, stage="build")
    assert _rows(db, "litigation_jobs")[0]["state"] == "running"
