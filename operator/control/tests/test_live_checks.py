"""The seat's safeguards before an email is taken up and before work is offered: they are the seat's own, and the cap
counts requests, not every email."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from control.coordinator import limits, schema
from control.coordinator.facts import Work
from control.live import before_offer
from control.live.before_offer import DAILY_CAP, DAY_S, HARD_STOP, MAY_NOT_ASK, SeatChecks
from control.ports import PortFailed
from control.tests.live_world import OVERLAY
from control.tests.world import PAT, REN, START, World, said

assert OVERLAY.is_dir()


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def checks(w: World, cap: int = 2, stopped: bool = False, may: bool = True) -> SeatChecks:
    return SeatChecks(w.store, lambda: stopped, lambda: cap, lambda _s: may)


def use(w: World, **how) -> None:
    w.checks.listing = checks(w, **how).listing  # type: ignore[method-assign]
    w.checks.offering = checks(w, **how).offering  # type: ignore[method-assign]


def work(request_id: str, origin: str, senders: tuple[str, ...]) -> Work:
    return Work(request_id, origin, senders, "", "work", "")


def new(w: World, name: str, sender: str = PAT, **more) -> str:
    return w.email(name, f"Please draft {name}.", conversation=f"c-{name}", subject=name, sender=sender, **more)


def test_a_new_request_past_the_cap_goes_the_older_way_and_is_never_read(w: World) -> None:
    use(w)
    first, second = new(w, "a"), new(w, "b")
    asked = len(w.reader.asked)
    third = new(w, "c", sender=REN)
    assert [w.state(first), w.state(second)] == ["offered", "offered"]
    assert w.why(third) == "released" and len(w.reader.asked) == asked


def test_a_follow_up_in_the_thread_reaches_the_work_at_the_cap(w: World) -> None:
    use(w, cap=1)
    first = new(w, "a")
    w.reader.says = [said("work", joins=1, relation="same")]
    assert w.email("a2", "And add the date.", conversation="c-a", subject="a", sender=REN) == first
    assert w.state(first) == "offered"


def test_past_the_cap_having_open_work_buys_no_read_of_an_email_in_another_thread(w: World) -> None:
    use(w, cap=1)
    new(w, "a")
    asked = len(w.reader.asked)
    assert w.why(new(w, "other")) == "released" and len(w.reader.asked) == asked


def test_a_follow_up_in_a_new_thread_reaches_the_work_under_the_cap(w: World) -> None:
    use(w, cap=2)
    first = new(w, "a")
    w.reader.says = [said("work", joins=1, relation="same")]
    assert new(w, "a2") == first


def test_follow_ups_are_not_counted(w: World) -> None:
    use(w, cap=2)
    first = new(w, "a")
    for n in range(4):
        w.reader.says = [said("work", joins=1, relation="same")]
        assert w.email(f"a-{n}", "And this.", conversation="c-a", subject="a") == first
    assert w.state(new(w, "b")) == "offered"


def test_the_count_begins_again_each_day(w: World) -> None:
    use(w, cap=1)
    new(w, "a")
    assert w.why(new(w, "b", sender=REN)) == "released"
    w.clock.at = (START // DAY_S + 1) * DAY_S + 1
    assert w.state(new(w, "c", sender=REN)) == "offered"


def test_a_hard_stop_and_a_person_who_may_not_ask(w: World) -> None:
    use(w, stopped=True)
    assert w.why(new(w, "a")) == "released"
    use(w, may=False)
    assert w.why(new(w, "b")) == "released"
    assert checks(w, stopped=True).listing("a", PAT) == HARD_STOP
    assert checks(w, may=False).offering(work("r", limits.EMAIL, (PAT,))) == MAY_NOT_ASK


def test_a_correction_is_smds_own_and_is_not_counted_or_asked_who(w: World) -> None:
    assert checks(w, cap=0, may=False).offering(work("r", limits.CORRECTION, (PAT,))) == ""


def test_what_cannot_be_read_is_asked_again(w: World, tmp_path: Path) -> None:
    def broken(*_a):
        raise OSError

    for made in (
        SeatChecks(w.store, broken, lambda: 9, lambda _s: True),
        SeatChecks(tmp_path / "none.db", lambda: False, lambda: 9, lambda _s: True),
    ):
        with pytest.raises(PortFailed):
            made.listing("a", PAT)
    with pytest.raises(PortFailed):
        SeatChecks(w.store, lambda: False, lambda: 9, broken).offering(work("r", limits.EMAIL, (PAT,)))


# -- the seat's own ---------------------------------------------------------------------------------------------

CUSTOMER = {
    "customer_id": "firm",
    "connectors": {"Email": {"adapter": "msgraph", "enabled": True}},
    "scope": {"inbound_allow_from": ["@firm.example"], "admins": [PAT]},
    "safety": {"sticky_stop": {"inbound_daily_cap": 1}},
}


def test_on_the_seat_each_is_read_where_it_is_kept(w: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from shared import cost_breaker
    from shared.sticky_stop import StickyStopLevel

    customer = tmp_path / "customer.yaml"
    customer.write_text(json.dumps(CUSTOMER))
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(customer))
    level = ["ok"]
    monkeypatch.setattr(cost_breaker, "read_level", lambda: level[0])
    seat = before_offer.on_the_seat(w.store, customer)
    a = new(w, "a")
    assert seat.listing("a", PAT) == ""
    assert seat.offering(work(a, limits.EMAIL, (PAT,))) == ""
    assert seat.offering(work(a, limits.EMAIL, (PAT, REN))) == MAY_NOT_ASK
    b = new(w, "b", sender=REN)
    assert seat.listing("b", REN) == DAILY_CAP
    assert seat.offering(work(b, limits.EMAIL, (PAT,))) == DAILY_CAP
    level[0] = StickyStopLevel.HARD_STOP.value
    assert seat.listing("a", PAT) == HARD_STOP
    level[0] = "unknown"
    with pytest.raises(PortFailed):
        seat.listing("a", PAT)


def test_every_table_the_count_reads_is_the_coordinators(w: World) -> None:
    conn = schema.connect_read_only(w.store)
    try:
        for sql, n in ((before_offer._BEFORE, 2), (before_offer._LISTED, 1), (before_offer._MAY_JOIN, 7)):
            conn.execute(sql, ("",) * n)
        assert len(before_offer._TAKES_MAIL) == 4
    finally:
        conn.close()
