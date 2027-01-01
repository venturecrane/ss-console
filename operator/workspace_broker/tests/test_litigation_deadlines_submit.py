"""The deadlines report on the litigation kind's broker edge (2026-10-15).

Which report is what the agent read in the email, passed with the person's own
words and checked in code (``litigation_asked``). A deadlines task files to its own authored folder,
never blocks or is blocked by a status list for the same people, is not
refused by a spent month (it spends nothing), and its counts reach the
agent's status read. Each test fails if the line it defends is removed."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import litigation_asked
from workspace_broker.asked_words import NotTheirWords
from workspace_broker.tests.test_litigation_verbs import (  # noqa: F401 - the fixture is used by name
    ATTORNEY_A,
    ATTORNEY_B,
    REF,
    call,
    queued,
    seat,
    submit,
    _yaml,
)

ASK = (
    "Chris's paralegal is out, please send me the deadlines report and statute report "
    "for Chris's and Craig's cases in litigation"
)


DEADLINES = {
    "report": "deadlines",
    "report_words": "the deadlines report and statute report",
    "workbooks": ["deadlines", "statute"],
}


@pytest.mark.parametrize(
    ("text", "asked", "want"),
    [
        # Each of these four was read wrong, or could not be read, by the patterns this replaced.
        ("We don't need the discovery breakdown, just the status list please.",
         {"report": "status", "report_words": "just the status list please"}, ("status", {})),
        ("Thanks for your service. Please send the litigation list.",
         {"report": "status", "report_words": "send the litigation list", "columns": "all"}, ("status", {})),
        ("When is everything due this month across our cases?",
         {"report": "deadlines", "report_words": "When is everything due this month", "workbooks": ["deadlines"]},
         ("deadlines", {"report": "deadlines", "workbooks": ["deadlines"]})),
        ("Status list please, and skip the deadline report this week.",
         {"report": "status", "report_words": "Status list please"}, ("status", {})),
        # The answer to our own question about whose files names no report, and needs no words for the default one.
        ("Every litigated file I'm tagged on", {"report": "status"}, ("status", {})),
        ("On every litigated file: when was the complaint filed and has anyone answered?",
         {"report": "status", "report_words": "every litigated file", "columns": "court",
          "columns_words": "when was the complaint filed and has anyone answered"}, ("status", {"columns": "court"})),
    ],
)  # fmt: skip
def test_the_report_is_what_was_asked_for_with_the_persons_words(text, asked, want) -> None:
    assert litigation_asked.read(asked, text) == want


@pytest.mark.parametrize(
    ("asked", "why"),
    [
        (None, "report must be one of"),
        ({"report": "statute", "report_words": "status list"}, "report must be one of"),
        ({"report": "deadlines", "workbooks": ["statute"]}, "needs the person's own words"),
        ({"report": "discovery_breakdown", "report_words": "the discovery breakdown"}, "not in what the person wrote"),
        ({"report": "deadlines", "report_words": "status list"}, "workbooks must name"),
        ({"report": "status", "report_words": "status list", "workbooks": ["statute"]}, "deadlines report only"),
        ({"report": "status", "report_words": "status list", "columns": "court"}, "needs the person's own words"),
    ],
)
def test_a_value_without_the_persons_words_is_refused(asked, why) -> None:
    with pytest.raises((litigation_asked.Unasked, NotTheirWords), match=why):
        litigation_asked.read(asked, "Send me the status list.")


def test_a_refused_value_queues_nothing_and_the_court_columns_reach_the_task(seat) -> None:
    broker, _db, _yaml_path, queue, _firm = seat
    out = submit(broker, asked=DEADLINES)
    assert out["accepted"] is False and "not in what the person wrote" in out["reason"] and queued(queue) == []
    text = "The litigation status list, complaint and service dates only."
    asked = {"report": "status", "report_words": "litigation status list", "columns": "court",
             "columns_words": "complaint and service dates only"}  # fmt: skip
    out = submit(broker, request_text=text, asked=asked)
    assert out["accepted"] is True and json.loads(queued(queue)[0].read_text())["columns"] == "court"
    assert json.loads(broker.litigation._db.read(out["task_id"])["asked_json"]) == {"columns": "court"}


def _deadlines_yaml(folder: str | None = "Deadlines") -> str:
    y = _yaml()
    if folder:
        y = y.replace(
            "          folder_name: 'Litigation Status'\n",
            f"          folder_name: 'Litigation Status'\n          deadlines_folder_name: '{folder}'\n",
        )
    return y


def test_a_deadlines_ask_queues_the_deadlines_report_to_its_own_folder(seat) -> None:
    broker, _db, yaml_path, queue, _firm = seat
    yaml_path.write_text(_deadlines_yaml())
    out = submit(broker, request_text=ASK, asked=DEADLINES, scope={"attorneys": ["Avery", "Blake"]})
    assert out["accepted"] is True, out
    assert (out["report"], out["workbooks"]) == ("deadlines", ["deadlines", "statute"])
    env = json.loads(queued(queue)[0].read_text())
    assert env["report"] == "deadlines" and env["folder_name"] == "Deadlines"
    # One side named: a people scope (any staff role), resolved by the runner (2026-10-24).
    assert env["scope"] == {"people": {"names": ["Avery Stone", "Blake Stone"], "requester": None}}


def test_the_deadlines_folder_is_authored_never_defaulted(seat) -> None:
    broker, _db, yaml_path, queue, _firm = seat
    yaml_path.write_text(_deadlines_yaml(folder=None))
    out = submit(broker, request_text=ASK, asked=DEADLINES)
    assert out["accepted"] is False and "where the status list is filed is not authored" in out["reason"]
    assert queued(queue) == []


def test_a_status_list_ask_is_unchanged(seat) -> None:
    broker, _db, yaml_path, queue, _firm = seat
    yaml_path.write_text(_deadlines_yaml())
    out = submit(broker)
    assert out["accepted"] is True and out["report"] == "status"
    env = json.loads(queued(queue)[0].read_text())
    assert "report" not in env and env["folder_name"] == "Litigation Status"


def test_a_deadlines_report_and_a_status_list_for_the_same_people_both_queue(seat) -> None:
    broker, _db, yaml_path, _queue, _firm = seat
    yaml_path.write_text(_deadlines_yaml())
    assert submit(broker, scope={"attorneys": ["Avery"]})["accepted"] is True
    second = submit(
        broker,
        message_ref="<other@mail.firm.example>",
        request_text=ASK,
        asked=DEADLINES,
        scope={"attorneys": ["Avery"]},
    )
    assert second["accepted"] is True, second
    third = submit(
        broker,
        message_ref="<third@mail.firm.example>",
        request_text=ASK,
        asked=DEADLINES,
        scope={"attorneys": ["Avery"]},
    )
    assert third["accepted"] is False and "a deadlines report for the same scope is already underway" in third["reason"]


def test_a_spent_month_does_not_refuse_the_deadlines_report(seat) -> None:
    broker, _db, yaml_path, _queue, firm = seat
    # The ledger stamps rows with the wall clock, so the month is read on it too:
    # a clock pinned to October read a $0 month from November on.
    broker.litigation._now = lambda: datetime.now(timezone.utc)
    yaml_path.write_text(_deadlines_yaml())
    firm.write_text(firm.read_text().replace("monthly_budget_usd: 750", "monthly_budget_usd: 1"))
    task = submit(broker)["task_id"]
    call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="running", fields={})
    call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="failed", fields={"cents": 500})
    status = submit(broker, message_ref="<xxx1@mail.firm.example>")
    assert status["accepted"] is False and "budget is spent" in status["reason"]
    again = submit(broker, message_ref="<yyy1@mail.firm.example>", request_text=ASK, asked=DEADLINES)
    assert again["accepted"] is True, again


def test_the_counts_reach_the_status_read_and_are_integers_only(seat) -> None:
    broker, _db, yaml_path, _queue, _firm = seat
    yaml_path.write_text(_deadlines_yaml())
    task = submit(broker, request_text=ASK, asked=DEADLINES)["task_id"]
    call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="running", fields={})
    with pytest.raises(ValueError, match="counts carries only"):
        call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="running",
             fields={"counts": {"client_name": 1}})  # fmt: skip
    call(broker, "litigation_task_record", pid=1, uid=0, task_id=task, state="running",
         fields={"counts": {"matters_read": 601, "litigation": 176}})  # fmt: skip
    got = call(broker, "litigation_task_status", task_id=task)["job"]
    assert got["report"] == "deadlines" and got["counts"] == {"litigation": 176, "matters_read": 601}
    assert REF  # the request ref is never projected
    assert "request_ref" not in got
