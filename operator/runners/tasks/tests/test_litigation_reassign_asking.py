"""What the review of the asking put to the list, one test an input (2026-12-28): real broker, real runner, real kind
report, the fake firm of ``test_litigation_reassign_yes``. Every name, number and id is invented."""

from __future__ import annotations

from typing import Any

import pytest

from reassign_testkit import CHR, DANA, ED1, PAT, WEN, assisting, mid
from test_litigation_reassign_yes import (  # noqa: F401 - pytest finds the imported fixtures by name
    ADMIN,
    ALL,
    LOPEZ,
    LOPEZ_ASKED,
    MOVE_ALL,
    SECOND,
    Firm,
    case,
    firm,
    seat,
    tag,
    who,
)


def moving(email: str) -> str:
    return email.split("Cases that would move ", 1)[1].split("\n\n", 1)[0]


# ---- an exception, and what it matches -------------------------------------------------------


def test_an_exception_that_is_a_colleagues_case_does_not_stop_the_move(firm: Firm) -> None:
    firm.vendor.w["matters"][mid(2)][0]["personAssistingStaffId"] = WEN
    email = firm.list_for(LOPEZ, LOPEZ_ASKED)
    assert (
        'Cases left alone: none.\nThe request says "Do not touch the Lopez matter": none of Pat Doe\'s open or pending '
        "cases matches it.\n\n"
    ) in email
    firm.run(firm.yes(email)["task_id"])
    assert [assisting(firm.vendor, mid(n)) for n in (1, 2, 3, 4)] == [DANA, WEN, DANA, DANA]


@pytest.mark.parametrize("named", ["2305", "#2305", "2305 (Lopez)", "matter 2305", "López", "Lopez's"])
def test_an_exception_is_found_however_its_number_or_name_is_passed(firm: Firm, named: str) -> None:
    assert "2305, because" in firm.list_for(LOPEZ, {**ALL, "leave": case(named, "the Lopez matter")})


def test_an_exception_that_fits_two_cases_leaves_both(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL + " Not the Lee case.", {**ALL, "leave": case("Lee", "Not the Lee case")})
    rows = [f'{n}, because the request says "Not the Lee case"' for n in ("935993", "941740")]
    assert "\n".join(["Cases left alone:", *rows, ""]) in email and "(2): 2291, 2305" in email


def test_an_exception_that_is_the_only_case_says_so(firm: Firm) -> None:
    for n in (1, 3, 4):
        firm.vendor.w["matters"][mid(n)][0]["personAssistingStaffId"] = WEN
    got = firm.ask(LOPEZ, LOPEZ_ASKED)
    assert firm.run(got["task_id"])["verdict"] == "delivered"
    from workspace_broker import fixed_wording

    assert fixed_wording.render("litigation_task", firm.task(got["task_id"])) == [
        "Nothing was changed: there is nothing to move from Pat Doe to Dana Roe.\n\n"
        'Cases left alone:\n2305, because the request says "Do not touch the Lopez matter"\n\n'
        "This covers Pat Doe's open and pending cases."
    ]


class Unreadable(Exception):
    def __init__(self, status: int) -> None:
        super().__init__("no")
        self.status = status


def _client_down(firm: Firm, monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    real = firm.vendor.get

    def get(path: str, **params: Any) -> Any:
        if path == "/contacts/c1":
            raise Unreadable(status)
        return real(path, **params)

    monkeypatch.setattr(firm.vendor, "get", get)


UNREAD = "A client's name could not be read on 2291, so it was not checked by client."


@pytest.mark.parametrize(("named", "status"), [("Lopez", 404), ("Lopez", 500), ("Maria Lopez", 404)])
def test_one_unreadable_client_does_not_stop_a_move(firm: Firm, monkeypatch, named: str, status: int) -> None:
    _client_down(firm, monkeypatch, status)
    email = firm.list_for(LOPEZ, {**ALL, "leave": case(named, "the Lopez matter")})
    assert "2305, because" in email and UNREAD in email


def test_a_client_that_may_be_the_one_named_is_read_again_first(firm: Firm, monkeypatch) -> None:
    _client_down(firm, monkeypatch, 500)
    got = firm.ask(LOPEZ, {**ALL, "leave": case("Maria Lopez", "the Lopez matter")})
    assert firm.run(got["task_id"])["reason"].startswith("read_incomplete:")


# ---- who, and which cases --------------------------------------------------------------------


def test_of_two_names_the_one_that_did_not_settle_is_the_one_told(firm: Firm) -> None:
    text = "Move Pat Doe's and Zed Nobody's cases to Dana Roe"
    email = firm.list_for(text, {**ALL, "from": [*who("Pat Doe", "Pat Doe's"), *who("Zed Nobody", "Zed Nobody's")],
                                 "to": who("Dana Roe", "to Dana Roe")})  # fmt: skip
    assert email == "Nothing was changed: Zed Nobody is not on the firm's staff list in Smokeball."
    assert firm.pages == []


def test_a_case_with_no_number_stays_and_is_said(firm: Firm) -> None:
    firm.vendor.w["matters"][mid(3)][0]["number"] = ""
    email = firm.list_for(MOVE_ALL, ALL)
    assert "(3): 2291, 2305, 941740" in email
    assert "stay where they are (1):\n1: no case number, so I cannot show you which it is\n" in email
    firm.run(firm.yes(email)["task_id"])
    assert [assisting(firm.vendor, mid(n)) for n in (1, 2, 3, 4)] == [DANA, DANA, PAT, DANA]


def test_a_named_case_a_limit_keeps_back_is_printed_by_its_number(firm: Firm) -> None:
    words = "litigation cases 2291 and 935993"
    asked = {**ALL, "from": who("Pat Doe", "Pat Doe's"), "litigation_only": True, "litigation_only_words": words,
             "keep_to": [*case("2291", words), *case("935993", words)]}  # fmt: skip
    email = firm.list_for(f"Move Pat Doe's {words} to Dana Roe", asked)
    assert moving(email).endswith("(1): 935993")
    assert "1: not in litigation (including 2291, named in the request)\n2: not one of the ones named\n" in email


def test_one_person_named_twice_is_printed_once(firm: Firm) -> None:
    text = "Move Pat's cases (Pat Doe) to Dana Roe"
    email = firm.list_for(text, {**ALL, "from": [*who("Pat", "Pat's cases"), *who("Pat Doe", "Pat Doe")]})
    assert email.startswith("Here is what would move from Pat Doe to Dana Roe.") and "Pat Doe and Pat" not in email


def test_a_person_with_no_cases_is_said(firm: Firm) -> None:
    text = "Move Pat Doe's and Wendy's cases to Dana Roe"
    email = firm.list_for(text, {**ALL, "from": [*who("Pat Doe", "Pat Doe's"), *who("Wendy", "Wendy's")]})
    assert "open and pending cases. Wendy Sample has no open or pending cases.\n" in email


def test_a_case_listed_under_two_statuses_is_one_case(firm: Firm, monkeypatch) -> None:
    real = firm.vendor.get

    def get(path: str, **params: Any) -> Any:
        return real(path, **{**params, "Status": "Open"} if path == "/matters" else params)

    monkeypatch.setattr(firm.vendor, "get", get)
    email = firm.list_for(LOPEZ, {**ALL, "leave": case("2305", "the Lopez matter")})
    assert "(3): 2291, 935993, 941740\n" in email and email.count("2305") == 1


# ---- the answer that changes the list --------------------------------------------------------


def test_a_second_administrator_is_not_told_they_wrote_it(firm: Firm) -> None:
    first = firm.list_for(LOPEZ, LOPEZ_ASKED)
    new = firm.list_for("yes, but leave 2291 with her",
                        {**LOPEZ_ASKED, "list": tag(first),
                         "leave": [*LOPEZ_ASKED["leave"], *case("2291", "leave 2291 with her")]}, SECOND)  # fmt: skip
    assert '2305, because the request says "Do not touch the Lopez matter"' in new and "you wrote" not in new


def test_an_answer_can_lift_an_exception_and_a_limit(firm: Firm) -> None:
    text = "Move Pat Doe's cases to Dana Roe, Lawyer's only. Do not touch the Lopez matter"
    base = {"from": who("Pat Doe", "Pat Doe's cases"), "to": who("Dana Roe", "to Dana Roe")}
    firm.vendor.w["matters"][mid(1)][0]["personResponsibleStaffId"] = CHR
    email = firm.list_for(text, {**base, "attorneys": who("Lawyer", "Lawyer's only"), "leave": LOPEZ_ASKED["leave"]})
    assert "(2): 935993, 941740" in email
    more = firm.list_for("Actually move 2305 too, and Senior's as well", {**base, "list": tag(email)})
    assert "From Pat Doe, the responsible attorney is Carl Senior (1): 2291" in more and "left alone" not in more
    assert "(3): 2305, 935993, 941740" in more
    # The words of the first email still count two answers later.
    last = firm.list_for("and only 2305", {**base, "keep_to": case("2305", "only 2305"), "list": tag(more)})
    assert moving(last).endswith("(1): 2305")


def test_the_first_list_stays_open_until_the_new_one_is_sent(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    old = firm.first
    got = firm.ask("yes, but leave 2291 with her",
                   {**ALL, "list": tag(email), "leave": case("2291", "leave 2291 with her")})  # fmt: skip
    assert firm.task(old)["state"] == "held"
    firm.box.post_status = 503
    firm.run(got["task_id"])
    assert firm.task(old)["state"] == "held" and firm.yes(email)["accepted"] is True


def test_the_list_is_what_the_new_one_changes_even_for_another_colleague(firm: Firm) -> None:
    email = firm.list_for(MOVE_ALL, ALL)
    old = firm.first
    firm.vendor.w["matters"][mid(1)][0].update(personAssistingStaffId=WEN, personResponsibleStaffId=ED1)
    firm.list_for("No, Wendy's instead", {**ALL, "from": who("Wendy", "Wendy's instead"), "list": tag(email)})
    assert firm.task(old)["close_reason"].startswith("a newer list") and firm.yes(email)["accepted"] is False


def test_no_email_asks_anything_but_the_go_ahead(firm: Firm) -> None:
    email = firm.list_for(LOPEZ, LOPEZ_ASKED, ADMIN)
    assert email.count("?") == 1 and email.endswith("Should I go ahead?")
