"""The list of what would move, and what a yes to it moves (2026-12-28).

A first run writes nothing: it ends waiting for a go-ahead with its list. The second run moves only what is on the
approved list and still the outgoing person's. Invented names, numbers and ids throughout."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from litigation_testkit import make_inputs, make_task
from reassign_testkit import (
    CHR, DANA, ED1, OTHER, PAT, SPEC, WEN, Vendor, again, assignees, assisting, attendees, eid, event, task_run,
    make_first, make_second, mid, tid, verdict, world,
)  # fmt: skip
from tasks.proof import holds

ALL = {"from_names": ["Pat"], "to_name": "Dana", "attorney_names": [], "litigation_only": False}


def named(case: str, words: str) -> dict[str, str]:
    return {"case": case, "words": words}


def clients(w: dict[str, Any]) -> dict[str, Any]:
    """Pat's three cases, each with a title and a client."""
    for n, (title, who) in {
        1: ("Lopez v. Acme", "Maria Lopez"),
        3: ("Injury", "Ann Lee"),
        4: ("Injury", "Bo Lee"),
    }.items():
        row = w["matters"][mid(n)][0]
        row["title"], row["clientIds"] = title, [f"c{n}"]
        first, last = who.split()
        w.setdefault("contacts", {})[f"c{n}"] = {"id": f"c{n}", "person": {"firstName": first, "lastName": last}}
    return w


class Book(Vendor):
    """The fake with a contact list."""

    def get(self, path: str, **params: Any) -> Any:
        if path.startswith("/contacts/"):
            return self.w["contacts"][path.rsplit("/", 1)[1]]
        return super().get(path, **params)


def numbers(rows: list[dict[str, Any]]) -> list[str]:
    return [r["number"] for r in rows]


# ---- the first run ----------------------------------------------------------------------


def test_a_plain_request_waits_for_a_yes_too_and_writes_nothing(tmp_path: Path) -> None:
    v = Vendor(world())
    out = verdict(make_first(tmp_path, v, **ALL))
    assert out["verdict"] == "held" and out["reason"].startswith("awaiting_go:") and v.writes == []
    plan = out["plan"]
    assert numbers(plan["cases"]) == ["100001", "100003", "100004"] and plan["left"] == []
    assert (plan["from"], plan["to"], plan["to_id"]) == (["Pat Example"], "Dana Newhire", DANA)
    assert holds.classify("litigation", out["reason"]) == (holds.AWAITING_GO, None)  # its own ending, nobody paged


def test_the_lopez_matter_is_left_alone(tmp_path: Path) -> None:
    v = Book(clients(world()))
    leave = [named("Lopez", "Do not touch the Lopez matter")]
    first = verdict(make_first(tmp_path, v, **ALL, leave=leave))
    assert numbers(first["plan"]["cases"]) == ["100003", "100004"]
    assert first["plan"]["left"] == [{"id": mid(1), "number": "100001", "index": 0}]
    assert eid(1) not in first["plan"]["events"]["ids"]
    out = verdict(make_second(tmp_path, v, first["plan"], **ALL, leave=leave))
    assert out["verdict"] == "delivered" and out["counts"]["cases_moved"] == 2
    assert assisting(v, mid(1)) == PAT and attendees(v, eid(1)) == [PAT] and assignees(v, tid(2)) == [PAT, CHR, PAT]


def test_every_calendar_event_still_leaves_the_events_of_a_case_left_alone(tmp_path: Path) -> None:
    leave = [named("100001", "leave 100001 with pat")]
    plan = verdict(make_first(tmp_path, Vendor(world()), **ALL, all_events=True, leave=leave))["plan"]
    assert plan["events"]["ids"] == [eid(3), eid(4)]
    assert (plan["events"]["on_cases"], plan["events"]["another_case"], plan["events"]["no_case"]) == (1, 0, 1)


def test_an_exception_that_fits_two_cases_leaves_both(tmp_path: Path) -> None:
    v = Book(clients(world()))
    plan = verdict(make_first(tmp_path, v, **ALL, leave=[named("Lee", "not the Lee case")]))["plan"]
    assert numbers(plan["left"]) == ["100003", "100004"] and numbers(plan["cases"]) == ["100001"]


def test_a_case_to_keep_to_that_fits_two_holds_and_names_them(tmp_path: Path) -> None:
    v = Book(clients(world()))
    out = verdict(make_first(tmp_path, v, **ALL, keep_to=[named("Lee", "just the Lee case")]))
    assert out["verdict"] == "held" and out["reason"].startswith("case_unresolved:") and v.writes == []
    assert out["plan"]["unresolved"] == [{"how": "keep_to", "index": 0, "numbers": ["100003", "100004"]}]


def test_a_case_that_is_not_the_outgoing_persons_holds(tmp_path: Path) -> None:
    v = Book(clients(world()))
    out = verdict(make_first(tmp_path, v, **ALL, keep_to=[named("100005", "just 100005")]))
    assert out["plan"]["unresolved"] == [{"how": "keep_to", "index": 0, "numbers": []}] and v.writes == []


def test_only_the_cases_named_move(tmp_path: Path) -> None:
    plan = verdict(make_first(tmp_path, Vendor(world()), **ALL, keep_to=[named("100003", "just 100003")]))["plan"]
    assert numbers(plan["cases"]) == ["100003"]


def test_a_calendar_that_cannot_be_read_makes_no_list(tmp_path: Path) -> None:
    class Down(Vendor):
        def get(self, path: str, **params: Any) -> Any:
            return "not a listing" if path == "/events" else super().get(path, **params)

    out = verdict(make_first(tmp_path, Down(world()), **ALL))
    assert out["verdict"] == "failed" and out["reason"].startswith("read_incomplete:") and "plan" not in out


def test_a_case_with_no_number_stays_and_the_others_still_move(tmp_path: Path) -> None:
    w = world()
    w["matters"][mid(3)][0]["number"] = ""
    out = verdict(make_first(tmp_path, Vendor(w), **ALL))
    assert out["reason"].startswith("awaiting_go:") and numbers(out["plan"]["cases"]) == ["100001", "100004"]
    assert [(o["why"], o["n"]) for o in out["plan"]["outside"]] == [("no_number", 1)]


# ---- the yes ----------------------------------------------------------------------------


def test_a_case_that_joined_after_the_list_is_counted_not_moved(tmp_path: Path) -> None:
    v = Vendor(world())
    plan = verdict(make_first(tmp_path, v, **ALL))["plan"]
    v.w["matters"][mid(9)] = ({"id": mid(9), "number": "100009", "personResponsibleStaffId": ED1,
                               "personAssistingStaffId": PAT}, {}, [])  # fmt: skip
    v.w["events"][eid(9)] = event(9, mid(9), [PAT])
    out = verdict(make_second(tmp_path, v, plan, **ALL))
    assert out["verdict"] == "delivered" and out["counts"]["cases_moved"] == 3 and out["counts"]["cases_since"] == 1
    assert assisting(v, mid(9)) == PAT and attendees(v, eid(9)) == [PAT]


def test_an_approved_case_no_longer_theirs_is_left_and_counted(tmp_path: Path) -> None:
    v = Vendor(world())
    plan = verdict(make_first(tmp_path, v, **ALL))["plan"]
    v.w["matters"][mid(3)][0]["personAssistingStaffId"] = OTHER
    out = verdict(make_second(tmp_path, v, plan, **ALL))
    assert out["counts"]["cases_moved"] == 2 and out["counts"]["cases_skipped"] == 1
    assert assisting(v, mid(3)) == OTHER


def test_what_the_yes_approved_is_what_moves_whatever_else_the_task_says(tmp_path: Path) -> None:
    """The ids bind: a spec whose words now cover more moves nothing more."""
    v = Vendor(world())
    plan = verdict(make_first(tmp_path, v, **ALL, keep_to=[named("100003", "just 100003")]))["plan"]
    out = verdict(make_second(tmp_path, v, plan, **ALL))
    assert out["counts"]["cases_moved"] == 1 and assisting(v, mid(1)) == PAT and assisting(v, mid(3)) == DANA


def test_each_write_records_who_was_there_before(tmp_path: Path) -> None:
    v = Vendor(world())
    v.w["matters"][mid(1)][0]["personAssistingStaffs"] = [{"id": CHR}]
    plan = verdict(make_first(tmp_path, v))["plan"]
    r = make_second(tmp_path, v, plan)
    before = {w["path"]: w["before"] for w in verdict(r)["writes"]}
    assert before[f"/matters/{mid(1)}"] == {
        "main": PAT, "additional": [CHR], "tasks": {tid(1): [PAT], tid(2): [PAT]},
    }  # fmt: skip
    assert before[f"/tasks/{tid(2)}"]["assignees"] == [PAT, CHR]
    assert before[f"/events/{eid(2)}"] == {"attendees": [OTHER, WEN, CHR]}
    assert all(x["before"] for x in r.journal.rows() if x["phase"] == "intent")


def test_a_second_run_asked_again_writes_nothing_more(tmp_path: Path) -> None:
    v = Vendor(world())
    r = make_second(tmp_path, v, verdict(make_first(tmp_path, v, **ALL))["plan"], **ALL)
    assert verdict(r)["verdict"] == "delivered"
    sent = len(v.writes)
    assert verdict(again(tmp_path, r, v))["verdict"] == "delivered" and len(v.writes) == sent


# ---- a task and a runner of different ages ------------------------------------------------


def test_a_task_from_before_the_list_is_refused_not_run(tmp_path: Path) -> None:
    old = {k: SPEC[k] for k in ("from_names", "to_name", "attorney_names", "litigation_only", "statuses", "all_events")}
    v = Vendor(world())
    jd = make_task(tmp_path / "old", report="reassign", reassign=old, scope={"all": True}, request_text="move them")
    with pytest.raises(Exception, match="reassign carries exactly"):
        task_run(jd, make_inputs(tmp_path / "inputs"), v).run()
    assert v.writes == []


def test_the_runner_from_before_the_list_refuses_the_new_task() -> None:
    """The key check that runner makes, as released."""
    keys = {"from_names", "to_name", "attorney_names", "litigation_only", "statuses"}

    def old_accepts(raw: dict[str, Any]) -> bool:
        return keys <= set(raw) <= keys | {"all_events"}

    assert old_accepts({k: SPEC[k] for k in keys}) and not old_accepts(SPEC)
