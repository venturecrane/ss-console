"""`tasks.medchron.deliver_by_smd`: a chronology SMD filed by hand becomes the task's
delivery, and the daemon's own DELIVER wake answers the requester in her thread.

WHY (2026-10-14). Two chronology updates were filed by hand while their seat tasks sat
`failed`. The requester's notice must come from the Operator, in her request
thread, the way a seat delivery's does; only a task's completion wake can bind
that reply. Each test below names the failure it stands against.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

import test_upload_daemon as ud
from tasks.medchron import work_kind as kind_mod
from tasks.medchron import deliver_by_smd as dbs

TASK = "01M4AAAAAAAAAAAAAAAAAAAAAA"
REQUESTER = "requester@firm.example"
REF = "<REQ1@mail.firm.example>"
#: The overlay's wake pin (hermes-smd-overlay shared/turn_sources.py WAKE_JOB):
#: the turn binds to the task this names, or to nothing.
WAKE_TASK = re.compile(r"\b(demand|drafting|chronology|litigation|negotiation) (?:job|task) ([0-9A-HJKMNP-TV-Z]{26})\b")
RECORD = {
    "documents": 9,
    "pages": 818,
    "cents": 3012,
    "folder_id": "folder-7",
    "files": [{"file_id": "file-new", "name": "Chronology.docx", "bytes": 737000, "sha256": "a" * 64}],
    "replaced": {"file_id": "file-old"},
    "exhibits": ["ex-1", "ex-2"],
    "covered": {"covered": ["d1", "d2"], "uncovered": ["d3"], "pulled": 3},
}


class _Broker(ud.FakeBroker):
    def __init__(self) -> None:
        super().__init__()
        self.replies: list[dict] = []

    def _request(self, req):
        if req["action"] == "delivery_reply_status":
            self.proof_requests.append(req)
            return {"ok": True, "replies": list(self.replies)}
        return super()._request(req)


def _seat(tmp_path: Path, *, row_state: str = "failed", state: dict | None = None, envelope: dict | None = None):
    d, _ = ud._daemon(tmp_path)
    broker = _Broker()
    d.broker = broker
    broker.rows[TASK] = {"state": row_state}
    jd = d.task_dir(TASK)
    jd.mkdir(parents=True)
    env = (
        envelope
        if envelope is not None
        else {
            **ud._envelope(TASK),
            "requested_by": REQUESTER,
            "request_ref": REF,
        }
    )
    (jd / "envelope.json").write_text(json.dumps(env))
    st = (
        state
        if state is not None
        else {
            "claimed": True,
            "state": "failed",
            "finished_at": 1.0,
            "wake": {"pending": False, "attempts": 0, "outcome": "delivered", "task": "Outcome: failed."},
        }
    )
    (jd / "daemon.json").write_text(json.dumps(st))
    return d, broker


#: The --notify clock: 2026-03-04, 5 PM in the seat's zone (America/Phoenix).
NOW = datetime(2026, 3, 5, 0, 0, tzinfo=timezone.utc)
FILED_TODAY = [{"id": "file-new", "name": "Chronology.docx", "size": 737000, "modified": "2026-03-04T22:00:00Z"}]


class _MatterSeat:
    def __init__(self, rows: list[dict]) -> None:
        self.rows, self.read = rows, []

    def list_files(self, matter_id: str) -> list[dict]:
        self.read.append(matter_id)
        return list(self.rows)


@pytest.fixture(autouse=True)
def _seat_zone(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_TIMEZONE", "America/Phoenix")
    monkeypatch.setenv("SMD_REQUEST_INDEX_DB_PATH", str(tmp_path / "no-requests.db"))


def _notify(rows: list[dict] = FILED_TODAY) -> dict:
    seat = _MatterSeat(rows)
    return {"notify": True, "seat_factory": lambda: seat, "now": NOW}


def _deliver(d, *, update: bool = True) -> dict:
    p = dbs.plan(d, TASK, json.loads(json.dumps(RECORD)), update=update, **_notify())
    dbs.apply(d, p)
    return p


def test_a_failed_task_becomes_delivered_with_the_record_the_next_update_reads(tmp_path):
    d, broker = _seat(tmp_path)
    _deliver(d)
    assert [(s, sorted(f)) for _, s, f in broker.records] == [
        ("running", []),
        ("delivered", ["cents", "covered", "delivery", "documents", "folder_id", "pages", "pages_debit", "run"]),
    ]
    fields = broker.records[-1][2]
    assert fields["pages_debit"] is True  # every delivery recorded from 2026-12-07 debits its pages
    assert fields["folder_id"] == "folder-7" and fields["covered"] == RECORD["covered"]
    assert fields["delivery"]["files"][0]["file_id"] == "file-new"
    assert fields["delivery"]["replaced"] == {"file_id": "file-old"}
    assert fields["delivery"]["exhibits"] == ["ex-1", "ex-2"]
    assert "reason" not in fields  # the stopped task's reason is cleared, never relayed
    proven = [r for r in broker.proof_requests if r["action"] == "delivery_proof_record"]
    assert proven and proven[0]["files"] == [{"file_id": "file-new", "size": 737000, "sha256": "a" * 64}]


def test_the_wake_is_the_daemons_own_and_reads_as_an_update(tmp_path):
    d, _ = _seat(tmp_path)
    _deliver(d)
    st = d._daemon_state(TASK)
    assert st["state"] == "delivered" and st["delivered_by"] == "smd"
    task = st["wake"]["task"]
    assert st["wake"]["pending"] is True
    first = task.split("\n")[0]
    assert first == f"Run the medical-chronology-maintainer skill's DELIVER mode for chronology task {TASK}."
    assert WAKE_TASK.search(task).groups() == ("chronology", TASK)
    assert "Outcome: delivered." in task and dbs.UPDATE_LINE in task
    assert "Delivered folder id: folder-7." in task
    assert f"Requester: {REQUESTER}." in task and f"Request ref: {REF}." in task
    assert "$" not in task and "Held at" not in task
    assert TASK in d._wakes_pending()


def test_the_deliver_skill_reads_this_line_as_an_update():
    """The reply says "updated" only because DELIVER keys on this exact line
    (tests/medchron-skill-update-into-delivered.test.ts pins the skill side)."""
    skill = Path(__file__).resolve().parents[3] / "skills" / "medical-chronology-maintainer" / "SKILL.md"
    deliver = " ".join(skill.read_text(encoding="utf-8").split("## DELIVER", 1)[1].split())
    assert f"`{dbs.UPDATE_LINE}`" in deliver
    assert "the chronology was updated in its own folder" in deliver


def test_the_update_line_is_the_one_the_daemon_writes_for_an_update_envelope(tmp_path):
    """FALSIFIER for drift: if the daemon's wording moves, DELIVER would see two
    different signals for one kind of delivery."""
    d, _ = _seat(
        tmp_path,
        envelope={
            **ud._envelope(TASK),
            "requested_by": REQUESTER,
            "request_ref": REF,
            "update": {"into": "delivered_chronology", "chronology_file_id": "x"},
        },
    )
    task = d._compose_wake(TASK, "delivered", {"folder_id": "f"})
    assert dbs.UPDATE_LINE in task.split("\n")
    p = dbs.plan(d, TASK, json.loads(json.dumps(RECORD)), update=True)
    assert p["state"]["wake"]["task"].count(dbs.UPDATE_LINE) == 1


def test_the_daemon_never_runs_the_task_after_it(tmp_path):
    """FALSIFIER: a non-terminal state here and the next tick would claim the
    task and pay for a run of a chronology already filed."""
    d, _ = _seat(tmp_path)
    _deliver(d)
    assert d.tick() is None
    assert TASK not in d._in_progress()
    assert not (d.task_dir(TASK) / "ran").exists()


def test_a_second_run_refuses(tmp_path):
    d, broker = _seat(tmp_path)
    _deliver(d)
    with pytest.raises(dbs.Refused, match="only a failed or held task"):
        dbs.plan(d, TASK, json.loads(json.dumps(RECORD)), update=True)
    assert len(broker.records) == 2


@pytest.mark.parametrize(
    ("kw", "match"),
    [
        ({"row_state": "delivered"}, "only a failed or held task"),
        ({"row_state": "submitted"}, "only a failed or held task"),
        ({"envelope": {**ud._envelope(TASK)}}, "no requester"),
        (
            {"row_state": "held", "state": {"state": "held", "wake": {"pending": True, "task": "Outcome: held."}}},
            "wake still to go",
        ),
        ({"row_state": "running", "state": {"state": "running", "claimed": True}}, "only a failed or held task"),
    ],
)
def test_what_it_refuses(tmp_path, kw, match):
    d, broker = _seat(tmp_path, **kw)
    with pytest.raises(dbs.Refused, match=match):
        dbs.plan(d, TASK, json.loads(json.dumps(RECORD)), update=True)
    assert broker.records == []


#: The shape both 2026-10-13 tasks carry on the seat: the failed-outcome wake,
#: dispatched (``sent_at`` set, ``outcome`` the dispatch result).
CONSUMED_FAILED = {
    "claimed": True,
    "state": "failed",
    "finished_at": 1791931099.0,
    "wake": {
        "pending": False,
        "attempts": 0,
        "task": f"Run the medical-chronology-maintainer skill's DELIVER mode for chronology task {TASK}.\nOutcome: failed.",
        "sent_at": 1791931104.0,
        "outcome": "delivered",
    },
}


def test_a_consumed_failed_wake_is_replaced_by_the_delivered_wake(tmp_path):
    d, broker = _seat(tmp_path, state=json.loads(json.dumps(CONSUMED_FAILED)))
    _deliver(d)
    wake = d._daemon_state(TASK)["wake"]
    assert wake["pending"] is True and "Outcome: delivered." in wake["task"]
    assert "sent_at" not in wake and "outcome" not in wake  # a fresh wake, not the old one edited
    assert TASK in d._wakes_pending()


def test_a_pending_failed_wake_is_never_overwritten(tmp_path):
    st = json.loads(json.dumps(CONSUMED_FAILED))
    st["wake"] = {"pending": True, "attempts": 1, "task": st["wake"]["task"]}
    d, broker = _seat(tmp_path, state=st)
    with pytest.raises(dbs.Refused, match="wake still to go"):
        dbs.plan(d, TASK, json.loads(json.dumps(RECORD)), update=True)
    assert broker.records == []


def test_a_consumed_delivered_wake_is_refused(tmp_path):
    st = json.loads(json.dumps(CONSUMED_FAILED))
    st["wake"]["task"] = st["wake"]["task"].replace("Outcome: failed.", "Outcome: delivered.")
    d, broker = _seat(tmp_path, state=st)
    with pytest.raises(dbs.Refused, match="already delivered"):
        dbs.plan(d, TASK, json.loads(json.dumps(RECORD)), update=True)
    assert broker.records == []


def test_a_queued_task_is_refused(tmp_path):
    d, broker = _seat(tmp_path)
    (d.queue / f"{TASK}.json").write_text("{}")
    with pytest.raises(dbs.Refused, match="still queued"):
        dbs.plan(d, TASK, json.loads(json.dumps(RECORD)), update=True)


def test_a_delivered_reply_already_claimed_is_refused(tmp_path):
    d, broker = _seat(tmp_path)
    broker.replies = [{"key": f"medchron_task:{TASK}:1:delivered", "outcome": "sent"}]
    with pytest.raises(dbs.Refused, match="second send"):
        dbs.plan(d, TASK, json.loads(json.dumps(RECORD)), update=True)


def test_a_dispatched_hold_reply_does_not_block_the_delivery(tmp_path):
    d, broker = _seat(
        tmp_path,
        row_state="held",
        state={"state": "held", "claimed": True, "wake": {"pending": False, "outcome": "delivered"}},
    )
    broker.replies = [{"key": f"medchron_task:{TASK}:1:held", "outcome": "sent"}]
    _deliver(d)
    assert broker.records[-1][1] == "delivered"


def test_a_half_finished_write_can_be_completed(tmp_path):
    """The ledger moved to running and the delivered record did not land: the
    daemon's state still says the task ended, so a re-run finishes it."""
    d, broker = _seat(tmp_path, row_state="running")
    _deliver(d)
    assert broker.records[-1][1] == "delivered"


@pytest.mark.parametrize(
    ("drop", "match"),
    [("folder_id", "folder_id"), ("files", "files"), ("covered", "covered"), ("pages", "pages")],
)
def test_an_incomplete_record_is_refused(tmp_path, drop, match):
    d, broker = _seat(tmp_path)
    rec = {k: v for k, v in RECORD.items() if k != drop}
    with pytest.raises(dbs.Refused, match=match):
        dbs.plan(d, TASK, rec, update=True)
    assert broker.records == []


def test_dry_run_prints_everything_and_writes_nothing(tmp_path, monkeypatch, capsys):
    d, broker = _seat(tmp_path)
    before = (d.task_dir(TASK) / "daemon.json").read_text()
    rec = tmp_path / "record.json"
    rec.write_text(json.dumps(RECORD))
    monkeypatch.setattr(kind_mod, "build", lambda: d)
    assert dbs.main([TASK, str(rec), "--update", "--dry-run"]) == 0
    printed = capsys.readouterr().out
    assert "EMAIL: no email will be sent" in printed
    out = json.loads(printed[: printed.rindex("}") + 1])
    assert out["dry_run"] is True and out["records"][1][0] == "delivered"
    assert out["proof"]["action"] == "delivery_proof_record"
    assert dbs.UPDATE_LINE in out["state"]["wake"]["task"]
    assert broker.records == []
    assert not [r for r in broker.proof_requests if r["action"] == "delivery_proof_record"]
    assert (d.task_dir(TASK) / "daemon.json").read_text() == before


def test_main_applies_and_a_refusal_exits_nonzero(tmp_path, monkeypatch, capsys):
    d, broker = _seat(tmp_path)
    rec = tmp_path / "record.json"
    rec.write_text(json.dumps(RECORD))
    monkeypatch.setattr(kind_mod, "build", lambda: d)
    assert dbs.main([TASK, str(rec), "--update", "--quiet"]) == 0
    assert d._daemon_state(TASK)["wake"]["pending"] is False  # recorded; nobody emailed
    assert TASK not in d._wakes_pending()
    assert dbs.main([TASK, str(rec), "--update"]) == 2
    assert "REFUSED" in capsys.readouterr().err
    assert len(broker.records) == 2


def test_the_default_records_with_no_wake_and_never_reads_the_matter(tmp_path):
    """FALSIFIER (2026-11-24, drafting): a delivery record that wakes DELIVER by default
    tells the firm a document is filed before it is."""
    d, broker = _seat(tmp_path)
    empty = _MatterSeat([])
    p = dbs.plan(d, TASK, json.loads(json.dumps(RECORD)), update=True, seat_factory=lambda: empty, now=NOW)
    dbs.apply(d, p)
    assert p["email"].startswith("no email will be sent") and empty.read == []
    assert broker.records[-1][1] == "delivered" and TASK not in d._wakes_pending()


@pytest.mark.parametrize(
    ("rows", "match"),
    [([], "is not on matter m-1"), ([{**FILED_TODAY[0], "modified": "2026-03-01T22:00:00Z"}], "not today")],
)
def test_notify_refuses_a_file_not_on_the_matter_today_and_writes_nothing(tmp_path, rows, match):
    d, broker = _seat(tmp_path)
    with pytest.raises(dbs.Refused, match=match):
        dbs.plan(d, TASK, json.loads(json.dumps(RECORD)), update=True, **_notify(rows))
    assert broker.records == [] and TASK not in d._wakes_pending()


# -- an addition to a delivered task (2026-12-10) --------------------------------------------------------------
#
# A chronology the firm's workspace delivered reached the firm with no exhibits; SMD filed them by hand, and
# this tool refused the task as already delivered, so the hand fix had no delivery record.

ADDED = {
    "folder_id": "folder-7",
    "files": [
        {"file_id": "ex-1", "name": "Exhibit 1 - Clinic - 03-04-2025 (Medical Records).pdf", "bytes": 900, "sha256": "c" * 64},
        {"file_id": "ex-2", "name": "Exhibit 2 - Lab - 03-09-2025 (Medical Records).pdf", "bytes": 800, "sha256": "d" * 64},
    ],
    "exhibits": ["ex-1", "ex-2"],
}  # fmt: skip
DELIVERED_STATE = {"claimed": True, "state": "delivered", "finished_at": 1.0, "delivered_by": "workrunner"}


def test_files_added_to_a_delivered_task_are_recorded_as_an_addition_to_its_delivery(tmp_path):
    d, broker = _seat(tmp_path, row_state="delivered", state=dict(DELIVERED_STATE))
    broker.rows[TASK]["folder_id"] = "folder-7"
    p = dbs.plan_addition(d, TASK, json.loads(json.dumps(ADDED)), by="scott")
    dbs.apply(d, p)
    ((task, state, fields),) = broker.records
    assert (task, state, sorted(fields)) == (TASK, "delivered", ["delivery_addition", "run"])
    assert fields["delivery_addition"]["files"] == [{**f} for f in ADDED["files"]]
    assert (
        fields["delivery_addition"]["exhibits"] == ["ex-1", "ex-2"] and fields["delivery_addition"]["by"] == "smd:scott"
    )
    assert fields["run"]["event"] == "hand_delivery" and fields["run"]["by"] == "smd"
    proven = [r for r in broker.proof_requests if r["action"] == "delivery_proof_record"]
    assert [f["file_id"] for f in proven[0]["files"]] == ["ex-1", "ex-2"]
    assert d._daemon_state(TASK) == DELIVERED_STATE  # no state, no wake, no email
    assert p["email"] and "WILL" not in p["email"]


def test_an_addition_needs_a_delivered_task_the_delivery_folder_and_who_filed_it(tmp_path):
    d, _broker = _seat(tmp_path, row_state="failed")
    with pytest.raises(dbs.Refused, match="only to a delivered task"):
        dbs.plan_addition(d, TASK, json.loads(json.dumps(ADDED)), by="scott")
    d, broker = _seat(tmp_path / "b", row_state="delivered", state=dict(DELIVERED_STATE))
    broker.rows[TASK]["folder_id"] = "folder-other"
    with pytest.raises(dbs.Refused, match="not the delivery's"):
        dbs.plan_addition(d, TASK, json.loads(json.dumps(ADDED)), by="scott")
    broker.rows[TASK]["folder_id"] = "folder-7"
    with pytest.raises(dbs.Refused, match="--by"):
        dbs.plan_addition(d, TASK, json.loads(json.dumps(ADDED)), by="workrunner")
    with pytest.raises(dbs.Refused, match="exhibits"):
        dbs.plan_addition(d, TASK, {**json.loads(json.dumps(ADDED)), "exhibits": ["not-added"]}, by="scott")


def test_an_addition_is_written_only_with_the_dry_runs_digest(tmp_path, capsys):
    d, broker = _seat(tmp_path, row_state="delivered", state=dict(DELIVERED_STATE))

    def make(work_kind):
        return dbs.plan_addition(work_kind, TASK, json.loads(json.dumps(ADDED)), by="scott")

    assert dbs.run(d, make, dry_run=True, confirm=None, need_confirm=True, done="ok") == 0
    assert broker.records == []
    digest = dbs.plan_addition(d, TASK, json.loads(json.dumps(ADDED)), by="scott")["digest"]
    assert dbs.run(d, make, dry_run=False, confirm="0" * 16, need_confirm=True, done="ok") == 2
    assert broker.records == []
    assert dbs.run(d, make, dry_run=False, confirm=digest, need_confirm=True, done="ok") == 0
    assert [s for _j, s, _f in broker.records] == ["delivered"]
