"""``medchron_task_resume`` with SMD's approved overage (2026-10-28).

A chronology held on the cycle page allowance resumes only when the request
carries an approval (``tasks.medchron.allowance approve`` on the seat, root only, no
agent tool). The resume's audit row is the billable record of the overage.
Every other use of the extra is refused, and a plain resume of an allowance
hold is still refused."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.medchron_ledger import MedchronLedger
from workspace_broker.medchron_take import WorkspaceRelease
from workspace_broker.medchron_verbs import MedchronVerbs, medchron_dispatch

GATEWAY_PID = 4242
AGENT_UID = 10000
ROOT = 0

CUSTOMER_YAML = """
scope:
  admins:
    - admin@example.test
personas:
  - slug: operator
    skills:
      - name: medical-chronology-maintainer
        enabled: true
        settings:
          chronology_package_page_allowance_per_month: 1000
"""

ALLOWANCE_HOLD = (
    "chronology_package_page_allowance_per_month: the matter's file is 1,200 pages and 1,000 pages "
    "remain in the cycle ending Nov 14's allowance; the package was not started"
)
AUDIT_HOLD = "audit coverage: a live claim is not finally SUPPORTED; last output: GATE FAIL"
CAP_HOLD = "per_job_cap_usd: this run's projected cost would exceed the task's cost cap before audit"
APPROVAL = {"allowance_approved_pages": 200, "allowance_approved_by": "Scott"}


@pytest.fixture
def verbs(tmp_path):
    db = str(tmp_path / "audit.db")
    ledger = LedgerWriter(db)
    (tmp_path / "customer.yaml").write_text(CUSTOMER_YAML)
    queue = tmp_path / "queue"
    v = MedchronVerbs(
        MedchronLedger(db, queue),
        customer_yaml=str(tmp_path / "customer.yaml"),
        customer_slug="example",
        audit_append=ledger.append,
        gateway_pid=GATEWAY_PID,
        resolve_agent_uid=lambda: AGENT_UID,
    )
    return v, db, queue


def call(v, action, peer_pid=GATEWAY_PID, peer_uid=AGENT_UID, **req):
    return medchron_dispatch(v, action, {"action": action, **req}, peer_pid, peer_uid)


def _held_task(v, reason: str) -> str:
    env = {
        "matter": {"id": "m-1", "number": "2026-PI-102", "title": "Example v. Example"},
        "units": [{"client_name": "Alpha Example", "surname": "Example", "dob": "01/02/1980"}],
        "incident": {"date": "2026-01-15", "source": "administrator_request"},
        "requested_by": "admin@example.test",
    }
    j = call(v, "medchron_task_submit", envelope=env)["task_id"]
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=j, state="running", fields={})
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=j, state="held", fields={"reason": reason, "pages": 10})
    return j


def _resume(v, j, peer_uid=ROOT, **extra):
    return call(v, "medchron_task_resume", peer_uid=peer_uid, task_id=j, reason="approved", redo=[], **extra)


def test_an_allowance_hold_still_refuses_a_plain_resume(verbs):
    v, _db, queue = verbs
    j = _held_task(v, ALLOWANCE_HOLD)
    with pytest.raises(ValueError, match="not failed"):
        _resume(v, j)
    assert not (queue / f".resume-{j}.json").exists()


def test_an_approved_overage_resumes_the_hold_and_audits_the_pages(verbs):
    v, db, queue = verbs
    j = _held_task(v, ALLOWANCE_HOLD)
    assert _resume(v, j, **APPROVAL)["queued"] is True
    marker = json.loads((queue / f".resume-{j}.json").read_text())
    assert marker["allowance_approved_pages"] == 200 and marker["allowance_approved_by"] == "Scott"
    conn = sqlite3.connect(db)
    try:
        atype, meta = conn.execute("SELECT action_type, metadata FROM audit_log ORDER BY rowid DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    assert atype == "MEDCHRON_TASK_RUNNING"
    assert json.loads(meta)["allowance_overage_approved"] == {"pages": 200, "by": "Scott"}
    assert "$" not in meta and "USD" not in meta


@pytest.mark.parametrize(
    ("reason", "extra", "match"),
    [
        (AUDIT_HOLD, APPROVAL, "not held on the page allowance"),
        # A page approval never lifts the dollar cap.
        (CAP_HOLD, APPROVAL, "not held on the page allowance"),
        (ALLOWANCE_HOLD, {**APPROVAL, "allowance_approved_pages": 0}, "positive integer"),
        (ALLOWANCE_HOLD, {**APPROVAL, "allowance_approved_pages": True}, "positive integer"),
        (ALLOWANCE_HOLD, {**APPROVAL, "allowance_approved_by": "  "}, "who approved"),
        (ALLOWANCE_HOLD, {"allowance_approved_pages": 5}, "who approved"),
    ],
)
def test_an_approved_overage_is_refused_off_an_allowance_hold_or_malformed(verbs, reason, extra, match):
    v, _db, queue = verbs
    j = _held_task(v, reason)
    with pytest.raises(ValueError, match=match):
        _resume(v, j, **extra)
    assert not (queue / f".resume-{j}.json").exists()


def test_an_approved_overage_is_root_only(verbs):
    v, _db, queue = verbs
    j = _held_task(v, ALLOWANCE_HOLD)
    with pytest.raises(PermissionError):
        _resume(v, j, peer_uid=AGENT_UID, **APPROVAL)
    assert not (queue / f".resume-{j}.json").exists()


# -- a task the firm's workspace took (tasks.medchron.workspace_task, 2026-12-07) ------

TAKEN = "workrunner: taken by the firm's workspace (medical-chronology-maintainer)"
WAITS = "workrunner: waiting on page allowance approval: the matter's file is 1,200 pages, 1,000 remain"
BACK = "workrunner: allowance overage approved by SMD: 200 pages (Scott)"


def _last(db):
    conn = sqlite3.connect(db)
    try:
        atype, meta = conn.execute("SELECT action_type, metadata FROM audit_log ORDER BY rowid DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    return atype, json.loads(meta)


def _record(v, j, state, **fields):
    return call(v, "medchron_task_record", peer_uid=ROOT, task_id=j, state=state, fields=fields)


def _waiting_task(v, matter: str = "m-2") -> str:
    """Taken by the workspace, then waiting on SMD's approval: RUNNING throughout."""
    j = call(v, "medchron_task_submit", envelope=_env_of_matter(matter))["task_id"]
    _record(v, j, "running", reason=TAKEN)
    _record(v, j, "running", reason=WAITS)
    return j


def _back(v, j, **over):
    fields = {"reason": BACK, "allowance_overage": {"pages": 200, "by": "Scott"}, **over}
    return call(v, "medchron_task_record", peer_uid=ROOT, task_id=j, state="running", fields=fields)


def test_a_workspace_tasks_approval_keeps_it_running_and_is_billed(verbs):
    v, db, queue = verbs
    j = _waiting_task(v)
    assert _back(v, j)["job"]["state"] == "running"
    atype, meta = _last(db)
    # A note on the running task, not a new start (``test_the_firm_sees_one_building_line...``).
    assert atype == "MEDCHRON_TASK_PROGRESS" and meta["reason"] == BACK
    assert meta["allowance_overage_approved"] == {"pages": 200, "by": "Scott"}  # the resume's own record
    assert not (queue / f".resume-{j}.json").exists()  # no daemon woken


def _types(db) -> list[str]:
    conn = sqlite3.connect(db)
    try:
        return [
            r[0]
            for r in conn.execute(
                "SELECT action_type FROM audit_log WHERE action_type LIKE 'MEDCHRON_TASK_%' ORDER BY rowid"
            )
        ]
    finally:
        conn.close()


def test_the_firm_sees_one_building_line_however_often_the_workspace_records(verbs):
    """A take, three progress notes with their cost, the allowance wait and SMD's approval back: ONE
    MEDCHRON_TASK_RUNNING row (the firm's portal line "Is building a medical chronology package"), the
    rest MEDCHRON_TASK_PROGRESS (kept off the firm's feed). FALSIFIER: audit every running record under
    the state's own type and the firm reads that line six times."""
    v, db, _queue = verbs
    j = call(v, "medchron_task_submit", envelope=_env_of_matter("m-7"))["task_id"]
    _record(v, j, "running", reason=TAKEN)
    for n, cents in enumerate((40, 90, 150)):
        _record(v, j, "running", stage=f"batch_{n}")  # the stage note alone writes no row, as before
        _record(v, j, "running", cents=cents, debit_now=True)
    _record(v, j, "running", reason=WAITS)
    _back(v, j)
    assert _types(db) == ["MEDCHRON_TASK_SUBMITTED", "MEDCHRON_TASK_RUNNING"] + ["MEDCHRON_TASK_PROGRESS"] * 5


NOTE = "task_for_workspace: medical-chronology-maintainer"
#: Each audit type the firm's portal feed shows, and its line (activity-language.ts CLIENT_LANGUAGE);
#: every other MEDCHRON_TASK_* type is suppressed there (tests/activity-language.test.ts pins both).
FEED = {
    "MEDCHRON_TASK_SUBMITTED": "Started a medical chronology package for a matter",
    "MEDCHRON_TASK_RUNNING": "Is building a medical chronology package",
    "MEDCHRON_TASK_HELD": "Paused a medical chronology package and surfaced why",
    "MEDCHRON_TASK_DELIVERED": "Filed a medical chronology package on the matter",
    "MEDCHRON_TASK_FAILED": "Could not finish a medical chronology package",
}


def replay(v, matter: str) -> str:
    """A chronology the firm's workspace runs end to end, as the seat records it: submitted, the kind
    gate's note, the take, three stage notes each with its cost, the allowance wait, SMD's approval back,
    a release, the take again, and the delivery."""
    j = call(v, "medchron_task_submit", envelope=_env_of_matter(matter))["task_id"]
    _record(v, j, "submitted", reason=NOTE)  # the kind gate's same-state note (work_kind_proof.py)
    _record(v, j, "running", reason=TAKEN)
    for n, cents in enumerate((40, 90, 150)):
        _record(v, j, "running", stage=f"batch_{n}")
        _record(v, j, "running", cents=cents, debit_now=True)
    _record(v, j, "running", reason=WAITS)
    _back(v, j)
    _record(v, j, "submitted", reason=NOTE)  # released (workspace_take.release)
    _record(v, j, "running", reason=TAKEN)  # taken again
    delivered = {"folder_id": "f", "covered": {"covered": [], "uncovered": []}, "cents": 300, "pages": 9}
    _record(v, j, "delivered", delivery={"files": [], "by": "workrunner"}, **delivered)
    return j


def test_the_firm_sees_one_started_and_one_building_line_for_a_whole_workspace_chronology(verbs):
    """FALSIFIER: write the kind gate's note as MEDCHRON_TASK_SUBMITTED, or the take after a release as
    MEDCHRON_TASK_RUNNING, and the firm reads "Started" or "Is building" twice for one chronology."""
    v, db, _queue = verbs
    replay(v, "m-9")
    types = _types(db)
    assert types == [
        "MEDCHRON_TASK_SUBMITTED",
        "MEDCHRON_TASK_KIND_HELD",
        "MEDCHRON_TASK_RUNNING",
        *["MEDCHRON_TASK_PROGRESS"] * 5,
        "MEDCHRON_TASK_RELEASED",
        "MEDCHRON_TASK_PROGRESS",
        "MEDCHRON_TASK_DELIVERED",
    ]
    assert [FEED[t] for t in types if t in FEED] == [
        "Started a medical chronology package for a matter",
        "Is building a medical chronology package",
        "Filed a medical chronology package on the matter",
    ]


def test_a_cleared_work_kind_note_is_a_note_too(verbs):
    """The gate clears its note when the kind is proven again (reason ""): a note, never a second start."""
    v, db, _queue = verbs
    j = call(v, "medchron_task_submit", envelope=_env_of_matter("m-10"))["task_id"]
    _record(v, j, "submitted", reason=NOTE)
    _record(v, j, "submitted", reason="")
    _record(v, j, "running")
    assert _types(db) == [
        "MEDCHRON_TASK_SUBMITTED", "MEDCHRON_TASK_KIND_HELD", "MEDCHRON_TASK_KIND_HELD", "MEDCHRON_TASK_RUNNING",
    ]  # fmt: skip


def test_an_old_route_running_record_keeps_its_running_row(verbs):
    """The old route's start writes MEDCHRON_TASK_RUNNING whatever came before, exactly as it did."""
    v, db, _queue = verbs
    j = call(v, "medchron_task_submit", envelope=_env_of_matter("m-8"))["task_id"]
    _record(v, j, "running")
    _record(v, j, "running")  # a daemon restart's second start of the same attempt
    assert _types(db) == ["MEDCHRON_TASK_SUBMITTED", "MEDCHRON_TASK_RUNNING", "MEDCHRON_TASK_RUNNING"]


@pytest.mark.parametrize(
    ("over", "match"),
    [
        ({"reason": "resumed"}, "keeps the task in the workspace"),
        ({"allowance_overage": {"pages": 0, "by": "Scott"}}, "positive integer"),
        ({"allowance_overage": {"pages": 5, "by": " "}}, "who approved"),
        ({"allowance_overage": 5}, "an object"),
    ],
)
def test_a_workspace_approval_is_refused_off_its_one_move(verbs, over, match):
    v, db, _queue = verbs
    j = _waiting_task(v)
    with pytest.raises(ValueError, match=match):
        _back(v, j, **over)
    assert _last(db)[1]["reason"] == WAITS


@pytest.mark.parametrize("hold", [ALLOWANCE_HOLD, CAP_HOLD])
def test_an_old_route_hold_takes_no_workspace_approval(verbs, hold):
    """An old-route hold is approved only by the resume, as it always was."""
    v, db, _queue = verbs
    j = _held_task(v, hold)
    with pytest.raises(ValueError, match="illegal transition|does not wait in the workspace"):
        _back(v, j)
    assert _last(db)[0] == "MEDCHRON_TASK_HELD"


def test_a_workspace_approval_needs_the_wait(verbs):
    v, _db, _queue = verbs
    j = call(v, "medchron_task_submit", envelope=_env_of_matter("m-3"))["task_id"]
    _record(v, j, "running", reason=TAKEN)
    with pytest.raises(ValueError, match="does not wait in the workspace"):
        _back(v, j)


def test_a_workspace_approval_is_root_only(verbs):
    v, _db, _queue = verbs
    j = _waiting_task(v)
    with pytest.raises(PermissionError):
        call(v, "medchron_task_record", peer_uid=AGENT_UID, task_id=j, state="running",
             fields={"reason": BACK, "allowance_overage": {"pages": 200, "by": "Scott"}})  # fmt: skip


def test_running_goes_back_to_submitted_only_off_a_workspace_take(verbs):
    """The release edge: a ``workrunner`` row, back to its task_for_workspace note."""
    v, db, _queue = verbs
    note = {"reason": "task_for_workspace: medical-chronology-maintainer"}
    k = call(v, "medchron_task_submit", envelope=_env_of_matter("m-4"))["task_id"]
    _record(v, k, "running")
    with pytest.raises(ValueError, match="illegal transition running -> submitted"):
        _record(v, k, "submitted", **note)
    _record(v, k, "running", reason=TAKEN)
    with pytest.raises(ValueError, match="task_for_workspace note"):
        _record(v, k, "submitted", reason="back")
    out = _record(v, k, "submitted", **note)
    assert out["job"]["state"] == "submitted"
    # Its own row, never a second submission: a SUBMITTED row with no request on it blanked the task's
    # request in the miss collector (bin/lib/miss_derive.py) and showed the firm a second "Started".
    atype, meta = _last(db)
    assert atype == "MEDCHRON_TASK_RELEASED"
    assert (meta["state"], meta["prev_state"], meta["reason"]) == ("submitted", "running", note["reason"])
    _record(v, k, "running", reason=TAKEN)  # taken again
    assert _last(db)[0] == "MEDCHRON_TASK_PROGRESS"  # not a new start: the firm already read "Is building"


def test_the_status_read_marks_the_work_runners_delivery_for_the_seats_reply(verbs):
    """``task_reply.redo_row`` on the seat reads ``reply_in_code``: the broker's words, in code."""
    v, _db, _queue = verbs
    delivered = {"folder_id": "f", "covered": {"covered": [], "uncovered": []}, "cents": 1, "pages": 1}
    ours, old = _waiting_task(v, "m-5"), _waiting_task(v, "m-6")
    _record(v, ours, "delivered", delivery={"files": [], "by": "workrunner"}, **delivered)
    _record(v, old, "delivered", delivery={"files": []}, **delivered)
    assert call(v, "medchron_task_status", task_id=ours)["job"]["reply_in_code"] is True
    assert "reply_in_code" not in call(v, "medchron_task_status", task_id=old)["job"]


def test_debit_now_dates_only_a_work_runner_tasks_own_records(verbs, monkeypatch):
    """A workspace task's spend and delivery are dated for their debit at the record;
    an old-route row is never re-dated (its debit stays on its created cycle)."""
    from workspace_broker import medchron_ledger

    v, _db, _queue = verbs
    ours = call(v, "medchron_task_submit", envelope=_env_of_matter("m-7"))["task_id"]
    old = call(v, "medchron_task_submit", envelope=_env_of_matter("m-8"))["task_id"]
    created = v._db.read(ours)["created_at"]
    _record(v, ours, "running", reason=TAKEN)
    _record(v, old, "running")
    monkeypatch.setattr(medchron_ledger, "_iso_utc", lambda: "2099-01-02T03:04:05.000Z")
    with pytest.raises(ValueError, match="debit_now dates only"):
        _record(v, old, "running", cents=5, debit_now=True)
    with pytest.raises(ValueError, match="debit_now dates only"):
        _record(v, ours, "running", cents=5, debit_now="yes")
    _record(v, ours, "running", cents=5, debit_now=True)
    assert v._db.read(ours)["created_at"] == "2099-01-02T03:04:05.000Z" != created
    _record(v, old, "delivered", cents=9, pages=3)
    assert v._db.read(old)["created_at"] != "2099-01-02T03:04:05.000Z"


def _env_of_matter(matter: str) -> dict:
    return {
        "matter": {"id": matter, "number": "2026-PI-103", "title": "Example v. Example"},
        "units": [{"client_name": "Beta Example", "surname": "Sample", "dob": "03/04/1985"}],
        "incident": {"date": "2026-01-15", "source": "administrator_request"},
        "requested_by": "admin@example.test",
    }


@pytest.mark.parametrize("name", ["MEDCHRON_JOB_RELEASED", "MEDCHRON_TASK_RELEASED"])
def test_a_release_is_found_under_its_older_name_and_todays(tmp_path, name):
    one = "01J" + "0" * 22 + "A"
    db = tmp_path / "a.db"

    class Ledger(WorkspaceRelease):
        def _connect(self):
            return sqlite3.connect(db)

    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE audit_log (action_type TEXT, metadata TEXT)")
        conn.execute("INSERT INTO audit_log VALUES (?, ?)", (name, json.dumps({"task_id": one})))
    assert Ledger().was_released(one) is True
    assert Ledger().was_released(one[:-1] + "B") is False
