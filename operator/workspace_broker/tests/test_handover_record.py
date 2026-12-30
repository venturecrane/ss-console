"""The Record says a handed-over request was started and its documents filed (``handover_record.py``), once each and
only when true. Real intake, claim, delivery, reply and ledgers; every value is invented."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from shared import runtime_read

from workspace_broker import handover, handover_record, handover_return, handover_settle, smd_owed
from workspace_broker.chain import verify_chain
from workspace_broker.handover_return import Refused
from workspace_broker.tests import test_litigation_verbs as lv
from workspace_broker.tests.test_handover_chronology_debit import CHRON
from workspace_broker.tests.test_litigation_handed import (  # noqa: F401 - pytest finds the fixtures by name
    _handed,
    _list,
    _over,
    _record,
    _rows,
    _yaml,
    handing,
    seat,
)
from workspace_broker.tests.test_reply_binding import GRAPH_ID, FakeMailbox, _broker, ledger_at
from workspace_broker.tests.test_request_tasks import (  # noqa: F401 - pytest finds the fixture by name
    HARLAN,
    ORTEGA,
    _file,
    _want,
    on,
)
from workspace_broker.work_kinds import LANE_SKILL

#: What the seat serves the portal for one handed-over request; tests/activity-handed-request.test.ts reads the lines
#: the portal shows for exactly this.
SERVED = Path(__file__).resolve().parents[3] / "tests/fixtures/record-handed-request.json"
ROOT = {"peer_pid": 1, "peer_uid": 0}
TASK = "01JAAAAAAAAAAAAAAAAAAAAAAA"
OURS = (handover_record.STARTED, handover_record.FILED)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: handover.REASONS)
    return ledger_at(tmp_path)


def _open(db: str, lane: str = "drafting", ref: str = GRAPH_ID, matter: str = HARLAN, **env) -> str:
    """One request of ``lane`` as intake opens it; its row's id."""
    envelope = {"lane": lane, "matter": {"id": matter, "number": "24-0117"}, **env}
    kept = {"page": False, "matter_number": "24-0117", "envelope": envelope}
    assert smd_owed.record(db, None, handover.KIND_JOB_REQUEST, ref, "a request", **kept)
    return next(r["id"] for r in _rows(db) if r["request_ref"] == ref)


def _entries(db: str) -> list[tuple]:
    """(action, kind's skill, matter, metadata) of this module's entries, in the order written."""
    rows = [r for r in _rows(db, "audit_log") if r["action_type"] in OURS]
    assert {(r["actor"], r["actor_role"]) for r in rows} <= {("workspace-broker", "broker")}
    return [(r["action_type"], r["skill_name"], r["matter_ref"], json.loads(r["metadata"])) for r in rows]


def _actions(db: str) -> list[str]:
    return [e[0] for e in _entries(db)]


def _deliver(db: str, owed: str, *files: dict, chron=None) -> dict:
    form = "new_document" if files else "answer"
    return handover_return.deliver(db, None, owed, form, list(files), [], chron, "Here it is.")


# -- the start ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("lane", ["drafting", "medchron", "demand", "records", "litigation"])
def test_the_first_claim_is_one_start_of_its_kind_on_its_matter(db, lane) -> None:
    owed = _open(db, lane)
    assert _entries(db) == []  # opened, not yet anybody's work
    for _ in range(3):
        handover_return.read_row(db, owed)
    said = {"owed_id": owed, "work_kind": lane, "tasks": 1}
    assert _entries(db) == [(handover_record.STARTED, LANE_SKILL[lane], HARLAN, said)]


def test_released_held_staged_and_taken_again_is_still_one_start(db) -> None:
    owed = _open(db)
    handover_return.read_row(db, owed)
    handover_return.answered(db, owed, reclaim=True)
    handover_settle.stage(db, owed)
    handover_return.read_row(db, owed)
    assert _actions(db) == [handover_record.STARTED]


def test_a_request_of_no_kind_the_seat_has_is_a_start_with_none(db) -> None:
    assert smd_owed.owe_not_fulfilled(db, lambda _r: "row", GRAPH_ID, "looking_into") is True
    (row,) = _rows(db)
    handover_return.read_row(db, row["id"])
    assert _entries(db) == [(handover_record.STARTED, None, None, {"owed_id": row["id"], "work_kind": "", "tasks": 1})]


def test_a_matter_that_is_only_the_seats_guess_is_not_said(db) -> None:
    handover_return.read_row(db, _open(db, **{smd_owed.SET_BY: smd_owed.INFERRED}))
    assert _entries(db)[0][2] is None


@pytest.mark.parametrize("kept", ["Jane Client v. Roe", "jane@example.com", "Roe, Jane"])
def test_words_kept_where_a_matters_id_goes_are_never_written(db, kept) -> None:
    handover_settle.claim(db, _open(db, matter=kept))
    [(action, _, matter, _)] = _entries(db)
    assert (action, matter) == ("TASK_STARTED", None)


@pytest.mark.parametrize("kind", sorted(handover.STOPPED_KINDS))
def test_a_stopped_seat_tasks_request_has_its_start_already_and_its_filing_is_still_said(db, kind) -> None:
    """The seat task's own ledger said it started, under the id the row names; nothing else says it was filed."""
    of = {"job_id": TASK, **({"kind": "an_unlisted_kind"} if kind == handover.KIND_WORKSPACE_STOPPED else {})}
    code = "revise_not_pinned"
    assert smd_owed.record(db, None, kind, GRAPH_ID, "stopped", page=False, refusal_code=code, envelope=of)
    (row,) = _rows(db)
    handover_return.read_row(db, row["id"])
    assert _entries(db) == []
    _deliver(db, row["id"], _file(None))
    lane = {v: k for k, v in handover.TASK_KINDS.items()}.get(kind, "")
    ((action, skill, _m, said),) = _entries(db)
    assert (action, skill, said["work_kind"]) == (handover_record.FILED, LANE_SKILL.get(lane), lane)


# -- the filing ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("n", [1, 4])
def test_a_delivery_that_filed_documents_is_one_entry_with_how_many(db, n) -> None:
    owed = _open(db)
    handover_return.read_row(db, owed)
    files = [_file(None, i) for i in range(n)]
    assert _deliver(db, owed, *files)["delivered"] is True
    assert _deliver(db, owed, *files)["code"] == "already_delivered"
    said = {"owed_id": owed, "work_kind": "drafting", "files": n, "task": handover.FIRST_TASK}
    assert _entries(db)[1:] == [(handover_record.FILED, "document-drafter", HARLAN, said)]


def test_a_chronology_and_its_page_debit_are_written_with_the_entry(db) -> None:
    owed = _open(db, "medchron")
    handover_return.read_row(db, owed)
    with pytest.raises(Refused):
        _deliver(db, owed, _file(None))  # no page record: nothing recorded, so nothing said
    assert _actions(db) == [handover_record.STARTED]
    _deliver(db, owed, _file(None), chron=CHRON)
    assert _entries(db)[1][1] == "medical-chronology-maintainer" and len(_rows(db, "medchron_tasks")) == 1


def test_a_request_claimed_before_this_release_still_says_what_it_filed(db) -> None:
    owed = _open(db)
    conn = sqlite3.connect(db)
    with conn:
        conn.execute("UPDATE smd_owed SET claimed_at = '2026-12-29T10:00:00.000Z' WHERE id = ?", (owed,))
    conn.close()
    handover_return.read_row(db, owed)
    _deliver(db, owed, _file(None))
    assert _actions(db) == [handover_record.FILED]


def test_an_answer_a_quiet_ending_and_a_could_not_file_nothing_and_say_nothing(db, monkeypatch) -> None:
    monkeypatch.setattr(handover_settle, "quiet_ok", lambda *_a: None)
    endings = {
        "<a@firm.example>": lambda o: _deliver(db, o),
        "<b@firm.example>": lambda o: handover_return.deliver(db, None, o, handover_settle.QUIET, [], []),
        "<c@firm.example>": lambda o: _over(db, o),
    }
    for ref, end in endings.items():
        owed = _open(db, ref=ref)
        handover_return.read_row(db, owed)
        end(owed)
    assert _actions(db) == [handover_record.STARTED] * 3


# -- one email, several documents -----------------------------------------------------------------------


def test_several_documents_are_one_start_and_one_filing_for_each_matter_and_kind(on) -> None:
    broker, db, _o = on
    _want(broker, "drafting", HARLAN)
    _want(broker, "demand", ORTEGA)
    (row,) = _rows(db)
    memo, demand = handover_return.read_row(db, row["id"])["tasks"]
    _deliver(db, row["id"], _file(memo["id"], 1), _file(demand["id"], 2), _file(memo["id"], 3))
    start, *filings = _entries(db)
    assert start == (handover_record.STARTED, None, None, {"owed_id": row["id"], "work_kind": "", "tasks": 2})
    assert [(e[1], e[2], e[3]["files"], e[3]["task"]) for e in filings] == [
        ("document-drafter", HARLAN, 2, memo["id"]),
        ("demand-letter-drafter", ORTEGA, 1, demand["id"]),
    ]


# -- one line for one piece of work ---------------------------------------------------------------------


def test_a_list_the_workspace_builds_is_said_once_by_these_two_alone(handing) -> None:
    """Its own ledger keeps the cost and says nothing the firm reads: no submitted, running or delivered row."""
    broker, db, *_ = handing
    owed = _handed(broker, db)
    handover_return.read_row(db, owed)
    task = _list(db, owed)
    _record(broker, task, stage="build", reason="workrunner: built on the workspace", cents=5)
    _record(broker, task, stage="built", matters_total=3)
    _deliver(db, owed, _file(None))
    said = [r["action_type"] for r in _rows(db, "audit_log") if "_TASK_" in f"_{r['action_type']}"]
    assert [a for a in said if not a.endswith("_PROGRESS")] == list(OURS)
    assert {e[1] for e in _entries(db)} == {"litigation-status"}


def test_a_scheduled_list_has_its_own_entries_and_neither_of_these(handing) -> None:
    broker, db, yaml_path, *_ = handing
    yaml_path.write_text(_yaml(cron=lv.LIVE_CRON))
    assert lv.scheduled(broker)["accepted"] is True
    audited = [r["action_type"] for r in _rows(db, "audit_log")]
    assert "LITIGATION_TASK_SUBMITTED" in audited and _entries(db) == [] and _rows(db) == []


def test_an_offer_check_has_no_row_for_the_workspace_to_claim() -> None:
    """The other Routine: its kind opens no hand-over row under any reason, so nothing here can run for it."""
    assert not any(source == smd_owed.KIND_NEGOTIATION for source, _code in handover.ADMITS)
    assert smd_owed.KIND_NEGOTIATION not in handover.STOPPED_KINDS


# -- the Record that cannot be written ------------------------------------------------------------------


def _break(db: str, on_action: str = "") -> None:
    """The ledger refuses an insert, of ``on_action`` alone when named."""
    when = f"WHEN NEW.action_type = '{on_action}' " if on_action else ""
    conn = sqlite3.connect(db)
    conn.execute(f"CREATE TRIGGER broken BEFORE INSERT ON audit_log {when}BEGIN SELECT RAISE(ABORT, 'disk'); END")
    conn.commit()
    conn.close()


def _mend(db: str) -> None:
    conn = sqlite3.connect(db)
    conn.execute("DROP TRIGGER broken")
    conn.commit()
    conn.close()


def test_a_claim_stands_when_its_entry_cannot_be_written(db, caplog) -> None:
    owed = _open(db)
    _break(db)
    assert handover_return.read_row(db, owed)["claimed_at"]
    assert "was not written" in caplog.text
    _mend(db)
    handover_return.read_row(db, owed)
    assert _actions(db) == []  # left out, and never said late


def test_a_delivery_stands_whole_when_its_entry_cannot_be_written(db, caplog) -> None:
    """The page debit, the closed row and the reply's record are all there; the entry alone is not."""
    owed = _open(db, "medchron")
    handover_return.read_row(db, owed)
    _break(db)
    assert _deliver(db, owed, _file(None), chron=CHRON)["delivered"] is True
    assert _rows(db)[0]["closed_at"] and len(_rows(db, "handover_deliveries")) == 1
    assert len(_rows(db, "medchron_tasks")) == 1 and "was not written" in caplog.text
    _mend(db)
    assert _deliver(db, owed, _file(None), chron=CHRON)["code"] == "already_delivered"
    assert _actions(db) == [handover_record.STARTED] and verify_chain(_rows(db, "audit_log"))["ok"] is True


def test_an_entry_that_fails_after_it_was_inserted_is_undone_alone(db, monkeypatch) -> None:
    owed = _open(db)
    handover_return.read_row(db, owed)
    real = handover_record.append_in

    def then_broken(conn, row):
        real(conn, row)
        raise ValueError("anything at all")

    monkeypatch.setattr(handover_record, "append_in", then_broken)
    assert _deliver(db, owed, _file(None))["delivered"] is True
    assert _actions(db) == [handover_record.STARTED] and _rows(db)[0]["closed_at"]


def test_a_transaction_sqlite_ended_itself_is_never_called_delivered(db) -> None:
    owed = _open(db)
    handover_return.read_row(db, owed)
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TRIGGER broken BEFORE INSERT ON audit_log BEGIN SELECT RAISE(ROLLBACK, 'database or disk is full'); END"
    )
    conn.commit()
    conn.close()
    with pytest.raises(sqlite3.Error):
        _deliver(db, owed, _file(None))
    _mend(db)
    assert _rows(db)[0]["closed_at"] is None and _rows(db, "handover_deliveries") == []
    assert _deliver(db, owed, _file(None))["delivered"] is True


def test_an_entry_written_and_a_delivery_that_then_fails_leaves_neither(db, monkeypatch) -> None:
    owed = _open(db)
    handover_return.read_row(db, owed)

    def broken(*_a):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(handover_return, "_rule_reply_unsent", broken)
    with pytest.raises(sqlite3.OperationalError):
        _deliver(db, owed, _file(None))
    assert _actions(db) == [handover_record.STARTED] and _rows(db)[0]["closed_at"] is None


# -- through the broker's own verbs, to what the portal is served -----------------------------------------


@pytest.fixture
def firm(tmp_path, monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST}))
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    return broker, box, broker.audit_db_path


def _verb(broker, action: str, **ask) -> dict:
    return broker.handle({"action": action, **ask}, **ROOT)


def _finish(broker, owed: str, *files: dict) -> dict:
    ask = {"owed_id": owed, "form": "new_document", "files": list(files), "message": "The memo is on the matter."}
    return _verb(broker, "handover_deliver", **ask)


def _reply(broker, owed: str) -> dict:
    return _verb(broker, "job_note_send", kind="handover_job", job_id=owed)


def test_a_handed_request_from_claim_to_reply_as_the_portal_is_served_it(firm) -> None:
    broker, box, db = firm
    owed = _open(db)
    assert _verb(broker, "handover_row", owed_id=owed)["ok"] is True
    assert _finish(broker, owed, _file(None, 1), _file(None, 2)) == {"ok": True, "delivered": True}
    assert _reply(broker, owed)["outcome"] == "sent" and len(box.replies()) == 1
    rows = _rows(db, "audit_log")
    assert verify_chain(rows)["ok"] is True
    page = runtime_read._read_audit_log(db, None, 50)["entries"][::-1]
    after = next(i for i, e in enumerate(page) if e["action"] == handover_record.STARTED)
    fixed = [{**e, "id": f"entry-{n}", "ts": "2026-12-30T18:00:00.000Z"} for n, e in enumerate(page[after:])]
    assert fixed == json.loads(SERVED.read_text())["entries"]


def test_a_reply_that_fails_leaves_the_documents_said_filed_once(firm) -> None:
    broker, box, db = firm
    owed = _open(db)
    _verb(broker, "handover_row", owed_id=owed)
    box.post_status = 503
    _finish(broker, owed, _file(None))
    assert _reply(broker, owed)["outcome"] != "sent"
    box.post_status = None
    assert _finish(broker, owed, _file(None))["code"] == "already_delivered"  # the workspace asks for its reply again
    _reply(broker, owed)
    assert _actions(db) == list(OURS)


@pytest.mark.parametrize("on_action", OURS)
def test_a_record_that_refuses_an_entry_still_finishes_the_request_and_answers_once(firm, on_action) -> None:
    broker, box, db = firm
    owed = _open(db)
    _break(db, on_action)
    assert _verb(broker, "handover_row", owed_id=owed)["ok"] is True
    assert _finish(broker, owed, _file(None)) == {"ok": True, "delivered": True}
    assert _reply(broker, owed)["outcome"] == "sent" and len(box.replies()) == 1
    assert _actions(db) == [a for a in OURS if a != on_action]


@pytest.mark.parametrize("at", ["claim", "delivery"])
def test_a_record_locked_past_the_wait_is_asked_again_and_the_request_is_answered_once(firm, at, monkeypatch) -> None:
    """The claim and the delivery are rows of the Record's own file, so a lock on it stops them with or without an
    entry. Neither is half done, and the same ask finishes once it is free."""
    broker, box, db = firm
    owed = _open(db)
    if at == "delivery":
        _verb(broker, "handover_row", owed_id=owed)
    before = (_rows(db), _actions(db))
    real = smd_owed._connect

    def briefly(path):
        conn = real(path)
        conn.execute("PRAGMA busy_timeout=20")
        return conn

    monkeypatch.setattr(smd_owed, "_connect", briefly)
    other = sqlite3.connect(db)
    other.execute("BEGIN IMMEDIATE")
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        handover_settle.claim(db, owed) if at == "claim" else _deliver(db, owed, _file(None))
    other.rollback()
    other.close()
    assert (_rows(db), _actions(db)) == before
    _verb(broker, "handover_row", owed_id=owed)
    assert _finish(broker, owed, _file(None))["delivered"] is True
    assert _reply(broker, owed)["outcome"] == "sent" and len(box.replies()) == 1
    assert _actions(db) == list(OURS)
