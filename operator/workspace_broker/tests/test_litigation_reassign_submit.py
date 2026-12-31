"""Asking to move a colleague's cases, on the broker's edge (2026-12-28).

The agent passes what the email asks for as values with the person's words; code checks the words are theirs, who the
sender is, that the seat has the work switched on and holds such an act for a yes, and refuses what it cannot apply.
What is queued is a first run, which carries no approved cases. The whole path, list and yes, is in
``runners/tasks/tests/test_litigation_reassign_yes.py``. Every value is invented."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import task_intake
from workspace_broker.establishment_store import EstablishmentStore
from workspace_broker.litigation_reassign import read, validate
from workspace_broker.tests.test_litigation_verbs import (  # noqa: F401 - the fixture is used by name
    ADMIN,
    REF,
    _yaml,
    audit_rows,
    call,
    queued,
    seat,
    submit,
)

ASK = "Please move all of Pat Doe's cases to Dana Roe. Do not touch the Lopez matter."
ASKED = {
    "from": [{"name": "Pat Doe", "words": "all of Pat Doe's cases"}],
    "to": [{"name": "Dana Roe", "words": "to Dana Roe"}],
    "leave": [{"case": "Lopez", "words": "Do not touch the Lopez matter"}],
    "when": "now",
}
M1 = "bbbbbbbb-0000-4000-8000-000000000001"
T1 = "cccccccc-0000-4000-8000-000000000001"
E1 = "dddddddd-0000-4000-8000-000000000001"
STAFF = "aaaaaaaa-0000-4000-8000-000000000001"


def _on(switch: str = "enabled", exposure: str = "asks_first") -> str:
    text = _yaml().replace(
        "          folder_name: 'Litigation Status'\n",
        f"          folder_name: 'Litigation Status'\n          staff_reassignment: '{switch}'\n",
    )
    return text.replace(
        "  - slug: operator\n",
        f"  - slug: operator\n    entitlements: {{exposure: {{commitment: {exposure}}}}}\n",
    )


@pytest.fixture
def moving(seat, tmp_path):
    broker, db, yaml_path, queue, _firm = seat
    yaml_path.write_text(_on())
    for child in ("staging", "runs", "results"):
        (tmp_path / "spool" / child).mkdir(parents=True)
    broker.customer_slug, broker.customer_path, broker.audit_db_path = "firm", yaml_path, db
    broker.establishment = EstablishmentStore(tmp_path / "spool", broker.ledger, pending_db_path=db)
    broker.establishment.customer_path = yaml_path
    return broker, db, yaml_path, queue


def ask(broker, asked=None, text=ASK, sender=ADMIN, ref=REF) -> dict:
    return call(broker, "staff_reassign_submit", requester=sender, message_ref=ref, request_text=text,
                asked=ASKED if asked is None else asked)  # fmt: skip


def test_the_values_are_queued_as_a_first_run_with_nothing_approved(moving) -> None:
    broker, db, _y, queue = moving
    out = ask(broker)
    assert out["accepted"] is True, out
    env = json.loads(queued(queue)[0].read_text())
    assert env["report"] == "reassign" and env["scope"] == {"all": True}
    assert env["reassign"] == {
        "from_names": ["Pat Doe"],
        "to_name": "Dana Roe",
        "attorney_names": [],
        "litigation_only": False,
        "statuses": ["Open", "Pending"],
        "all_events": False,
        "leave": [{"case": "Lopez", "words": "Do not touch the Lopez matter"}],
        "keep_to": [],
        "approved": None,
    }
    kind, meta = audit_rows(db)[-1]
    assert kind == "LITIGATION_TASK_SUBMITTED" and meta["reassign"] == env["reassign"]


@pytest.mark.parametrize(
    ("change", "text", "why"),
    [
        ({"leave": [{"case": "Lopez", "words": "leave Lopez with Pat"}]}, ASK, "are not in what the person wrote"),
        ({"from": [{"name": "Pat Doe"}]}, ASK, "needs the person's own words"),
        ({"litigation_only": True}, ASK, "needs the person's own words"),
        ({"when": None}, ASK, 'when must be "now" or "later"'),
        ({"when": "later", "when_words": "after the 15th"}, ASK + " Do it after the 15th.", '"after the 15th" asks'),
        (  # words beside a value that limits nothing: a limit code cannot apply
            {"all_events": False, "all_events_words": "Do not move her calendar"},
            ASK + " Do not move her calendar.",
            '"Do not move her calendar" is a limit that cannot be applied',
        ),
        ({"when_words": "next month"}, ASK + " Do it next month.", '"next month" asks'),
        (
            {"litigation_only": False, "litigation_only_words": "not the big ones"},
            ASK + " But not the big ones.",
            "big",
        ),
        ({"statuses_words": "the quiet ones"}, ASK + " Just the quiet ones.", '"the quiet ones" is a limit'),
        ({"from": [{"name": f"Pat {n}", "words": "Pat"} for n in "ABCDEFG"]}, ASK, "1 to 6 names"),
        ({"also_move": [{"case": "2305", "words": "Pat"}]}, ASK, "carries only"),
        ({"other_limit_words": "only the ones in Mesa"}, ASK + " And only the ones in Mesa.", "only the ones in Mesa"),
        ({"to": []}, ASK, "the email must say who"),
        ({"from": []}, ASK, "whose cases move"),
        ({"to": [{"name": "Pat Doe", "words": "Pat Doe"}]}, ASK, "the same person they come from"),
        ({"approved": {"cases": [M1]}}, ASK, "carries only"),
        ({"list": "0badc0de"}, ASK, "not the id of a list"),
    ],
)
def test_what_code_cannot_check_or_apply_queues_nothing_and_says_why(moving, change, text, why) -> None:
    broker, _db, _y, queue = moving
    out = ask(broker, {**ASKED, **change}, text)
    assert out["accepted"] is False and why in out["reason"], out
    assert queued(queue) == []


@pytest.mark.parametrize(
    ("switch", "exposure", "sender", "why"),
    [
        ("enabled", "confirm", "someone@firm.example", "Named Administrators"),
        ("yes", "confirm", ADMIN, "not switched on for this seat"),
        ("enabled", "blocked", ADMIN, ""),
    ],
)
def test_who_asks_and_what_the_seat_allows_are_checked_first(moving, switch, exposure, sender, why) -> None:
    broker, _db, yaml_path, queue = moving
    yaml_path.write_text(_on(switch, exposure))
    out = ask(broker, sender=sender)
    assert out["accepted"] is False and why in out["reason"], out
    assert queued(queue) == []


def test_one_move_runs_at_a_time_and_a_status_list_is_not_blocked(moving) -> None:
    broker, _db, _y, _queue = moving
    assert ask(broker)["accepted"] is True
    again = ask(broker, ref="<two@mail.firm.example>")
    assert again["accepted"] is False and "a staff reassignment" in again["reason"]
    assert submit(broker, message_ref="<three@mail.firm.example>")["accepted"] is True


def test_a_move_is_never_asked_for_through_the_lists_tool(moving) -> None:
    broker, _db, _y, _queue = moving
    out = submit(broker, request_text=ASK, asked={"report": "reassign", "report_words": "cases to Dana Roe"})
    assert out["accepted"] is False and "report must be one of" in out["reason"]


def test_a_move_is_never_handed_to_the_workspace(moving, monkeypatch) -> None:
    from workspace_broker import handover

    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST}))
    broker, _db, _y, queue = moving
    out = ask(broker)
    assert out["accepted"] is True and "handed_to_workspace" not in out and len(queued(queue)) == 1
    assert task_intake


def test_a_task_from_before_the_yes_is_not_read_as_one_with_it() -> None:
    whole = read(ASKED, ASK)
    with pytest.raises(ValueError, match="carries exactly"):
        validate({k: v for k, v in whole.items() if k != "approved"})


def test_the_write_list_rides_the_audit_row_with_what_was_there_before(moving) -> None:
    broker, db, _y, _queue = moving
    task = ask(broker)["job_id"]

    def record(state: str, **fields):
        return call(broker, "litigation_task_record", pid=1, uid=0, job_id=task, state=state, fields=fields)

    record("running")
    with pytest.raises(ValueError, match="each write is"):
        record("delivered", writes=[{"method": "DELETE", "path": f"/matters/{M1}"}])
    writes = [
        {
            "method": "PATCH",
            "path": f"/matters/{M1}",
            "status": 200,
            "ok": True,
            "before": {"main": STAFF, "additional": []},
        },
        {"method": "PUT", "path": f"/tasks/{T1}", "status": None, "ok": False, "before": {"assignees": [STAFF]}},
        {"method": "PUT", "path": f"/events/{E1}", "status": 200, "ok": True, "before": {"attendees": [STAFF]}},
    ]
    counts = {"cases_moved": 1, "tasks_not_moved": 1, "events_moved": 1, "events_outside_scope": 2}
    record("delivered", counts=counts, writes=writes)
    kind, meta = audit_rows(db)[-1]
    assert kind == "LITIGATION_TASK_DELIVERED" and meta["writes"] == writes and meta["counts"] == counts
    got = call(broker, "litigation_task_status", job_id=task)["job"]
    assert got["report"] == "reassign" and "writes" not in got


def test_a_yes_moves_nothing_when_no_list_waits(moving) -> None:
    broker, _db, _y, queue = moving
    out = call(broker, "staff_reassign_go", requester=ADMIN, message_ref=REF, request_text="Yes", list="a" * 32)
    assert out["accepted"] is False and "nothing was moved" in out["reason"]
    assert queued(queue) == []
    with pytest.raises(PermissionError):  # another process on the seat, whatever it says
        call(broker, "staff_reassign_go", pid=1, requester=ADMIN, message_ref=REF, request_text="Yes", list="a" * 32)
