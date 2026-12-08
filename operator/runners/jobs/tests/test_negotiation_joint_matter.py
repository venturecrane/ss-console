"""A matter with more than one plaintiff: an event goes on the tab whose plaintiff two of the three reads name
(code matches each name to exactly one tab, jobs/negotiation/plaintiff.py), or, when two say it is for all of
them, on the first tab marked joint; every other event is surfaced, never entered (jobs/negotiation/joint.py).
Each tab keeps its own row numbers. Each test was seen failing with the rule switched off. Made-up matters,
names and words only (``negotiation_ws_kit``)."""

from __future__ import annotations

from typing import Any

import pytest
from negotiation_ws_kit import M1, Seat, carrier_email, read

from jobs import arrivals
from jobs.negotiation import enter_outcomes, plaintiff
from jobs.workspace_write import DONE

OFFER = "We are authorized to offer $15,000 to resolve all claims."


def _joint(tmp_path, monkeypatch, second: str = "Sam Example") -> Seat:
    """A seen matter with two plaintiffs' tabs, Dana Example's first, and one carrier offer saved since."""
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.matter()
    seat.sb.tabs[M1][1] = {"name": second, "rows": {}, "details": None}
    seat.sb.add_file("f0", "Intake", b"intake", "2026-09-01T00:00:00Z", ext=".pdf")
    arrivals.commit("negotiation", M1, seat.sb.list_files(M1), data=seat.state)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    return seat


def _run(seat: Seat, capsys, names: tuple[Any, Any, Any]) -> list[dict[str, Any]]:
    job = seat.submit()
    seat.take(job)
    plan = seat.plan(job, capsys)
    reads = [[{**read(0, OFFER, "offer", 15000), "plaintiff": who}] for who in names]
    rec = seat.record(job, plan, {"f1": reads})
    code, out = seat.enter(job, rec, capsys)
    assert code == DONE, out
    return out["outcomes"]


def _rows(seat: Seat, pidx: int) -> list[dict[str, Any]]:
    return list(seat.sb.tabs[M1][pidx]["rows"].values())


def test_an_event_the_reads_place_on_the_first_plaintiff_by_name_is_entered_on_that_tab(tmp_path, monkeypatch, capsys):
    seat = _joint(tmp_path, monkeypatch)
    out = _run(seat, capsys, ("Dana Example", "Ms. Dana Example", "dana example"))
    assert [o["status"] for o in out] == ["enter"]
    assert [r["offer_amount"] for r in _rows(seat, 0)] == ["15000"] and _rows(seat, 1) == []


@pytest.mark.parametrize(
    ("names", "why"),
    [
        (("Example",) * 3, enter_outcomes.UNNAMED_PLAINTIFF),  # a surname both share: not exactly one tab
        (("Jordan Nobody",) * 3, enter_outcomes.UNNAMED_PLAINTIFF),  # no tab's plaintiff
    ],
    ids=["shared_surname", "no_such_plaintiff"],
)
def test_every_other_event_on_a_joint_matter_is_surfaced_and_nothing_is_written(
    tmp_path, monkeypatch, capsys, names: tuple[Any, Any, Any], why: str
) -> None:
    seat = _joint(tmp_path, monkeypatch)
    out = _run(seat, capsys, names)
    assert [(o["status"], o["reason"]) for o in out] == [("surfaced", why)]
    assert _rows(seat, 0) == [] and _rows(seat, 1) == []


def test_an_event_the_reads_place_on_the_second_plaintiff_is_entered_on_that_plaintiffs_own_tab(
    tmp_path, monkeypatch, capsys
):
    seat = _joint(tmp_path, monkeypatch)
    out = _run(seat, capsys, ("Sam Example", "Mr. Sam Example", "SAM"))
    assert [o["status"] for o in out] == ["enter"]
    assert _rows(seat, 0) == [] and [r["offer_amount"] for r in _rows(seat, 1)] == ["15000"]
    (notice,) = seat.notices(seat.ledger.recent()[0]["id"])
    assert "Entered in Negotiation Details for Sam Example, row 1." in notice["text"]


def test_an_event_two_reads_say_is_for_all_plaintiffs_goes_on_the_first_tab_marked_joint(tmp_path, monkeypatch, capsys):
    seat = _joint(tmp_path, monkeypatch)
    out = _run(seat, capsys, (None, None, "Sam Example"))
    assert [o["status"] for o in out] == ["enter"] and _rows(seat, 1) == []
    (row,) = _rows(seat, 0)
    assert row["offer_amount"] == "15000" and row["note"].startswith("Joint, all plaintiffs. Sample Mutual offer")
    (notice,) = seat.notices(seat.ledger.recent()[0]["id"])
    assert "Entered in Negotiation Details for all plaintiffs, row 1." in notice["text"]


def test_each_plaintiffs_tab_keeps_its_own_row_numbers(tmp_path, monkeypatch, capsys):
    seat = _joint(tmp_path, monkeypatch)
    seat.sb.tabs[M1][1]["rows"][0] = {"demand_amount": "50000", "demand_date": "2026-09-01", "note": "Our demand"}
    seat.sb.tabs[M1][1]["details"] = "Entered 9/1/26 from the offer letters and emails saved in this file."
    out = _run(seat, capsys, ("Sam Example",) * 3)
    assert [(o["status"], o["row"]) for o in out] == [("enter", 1)] and _rows(seat, 0) == []


def test_one_read_naming_the_first_plaintiff_is_not_two(tmp_path, monkeypatch, capsys):
    seat = _joint(tmp_path, monkeypatch)
    out = _run(seat, capsys, ("Dana Example", None, "Sam Example"))
    # Surfaced once, for why: a read that did not name the first plaintiff, not decide's "one read names it".
    assert [(o["status"], o["reason"]) for o in out] == [("surfaced", enter_outcomes.UNNAMED_PLAINTIFF)]
    assert _rows(seat, 0) == []


def test_a_matter_with_one_plaintiff_needs_no_name(tmp_path, monkeypatch, capsys):
    seat = _joint(tmp_path, monkeypatch)
    del seat.sb.tabs[M1][1]
    out = _run(seat, capsys, (None, None, None))
    assert [o["status"] for o in out] == ["enter"] and len(_rows(seat, 0)) == 1


@pytest.mark.parametrize(
    ("name", "hit"),
    [("Dana Example", 0), ("Mrs. Dana M. Example", 0), ("DANA", 0), ("Sam", 1), ("Example", None), ("", None),
     (None, None), ("Pat Other", None)],
)  # fmt: skip
def test_a_name_matches_exactly_one_tab_or_none(name: Any, hit: int | None) -> None:
    tabs = [{"plaintiff_index": 0, "name": "Dana Example"}, {"plaintiff_index": 1, "name": "Sam Example"}]
    got = plaintiff.tab_of(name, tabs)
    assert (got or {}).get("plaintiff_index") == hit


def test_a_tab_with_no_name_matches_nothing() -> None:
    assert plaintiff.tab_of("Dana Example", [{"plaintiff_index": 0, "name": ""}]) is None
