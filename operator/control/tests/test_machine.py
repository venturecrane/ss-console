"""The transition table is the whole of what may happen to a record's state."""

from __future__ import annotations

import sqlite3
from itertools import product
from pathlib import Path

import pytest

from control.coordinator import limits, machine, schema
from control.coordinator.machine import TRANSITIONS, Refused

STATES = (*limits.OPEN, limits.CLOSED)
MAKERS = sorted({by for _f, _t, by in TRANSITIONS})


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    return schema.connect(tmp_path / "records.db")


def _in(conn: sqlite3.Connection, state: str) -> str:
    request_id = machine.open_request(conn, control="live", follows=None, key=f"email:{state}", now=1.0)
    if state == limits.CLOSED:
        conn.execute(
            "UPDATE requests SET state = 'closed', closed_at = 1, why = 'released' WHERE id = ?", (request_id,)
        )
    else:
        conn.execute("UPDATE requests SET state = ? WHERE id = ?", (state, request_id))
    return request_id


def _written(conn: sqlite3.Connection, request_id: str) -> tuple:
    events = conn.execute("SELECT COUNT(*) FROM request_events WHERE request_id = ?", (request_id,)).fetchone()[0]
    return events, tuple(machine.row(conn, request_id))


def test_every_move_not_in_the_table_is_refused_and_writes_nothing(conn: sqlite3.Connection) -> None:
    records = {state: _in(conn, state) for state in STATES}
    for frm, to, by in product(STATES, STATES, MAKERS):
        if (frm, to, by) in TRANSITIONS:
            continue
        before = _written(conn, records[frm])
        with pytest.raises(Refused) as refused:
            machine.move(conn, records[frm], frm, to, by, None, now=2.0)
        assert refused.value.code == "no_such_transition"
        assert _written(conn, records[frm]) == before


def test_every_move_in_the_table_is_made_once_with_one_event(conn: sqlite3.Connection) -> None:
    for frm, to, by in sorted(t for t in TRANSITIONS if t[0]):
        request_id = _in_new(conn, frm, to, by)
        sets = {"closed_at": 2.0, "why": "released"} if to == limits.CLOSED else {}
        made = machine.move(conn, request_id, frm, to, by, "once", {"a": 1}, now=2.0, sets=sets)
        after = _written(conn, request_id)
        again = machine.move(conn, request_id, frm, to, by, "once", {"a": 2}, now=9.0, sets=sets)
        assert again.replayed and (again.n, again.at, again.facts) == (made.n, made.at, {"a": 1})
        assert _written(conn, request_id) == after and after[0] == 2


def _in_new(conn: sqlite3.Connection, frm: str, to: str, by: str) -> str:
    request_id = machine.open_request(conn, control="live", follows=None, key=f"email:{frm}{to}{by}", now=1.0)
    conn.execute("UPDATE requests SET state = ? WHERE id = ?", (frm, request_id))
    return request_id


def test_a_record_that_moved_meanwhile_refuses_the_old_move(conn: sqlite3.Connection) -> None:
    request_id = _in(conn, limits.OFFERED)
    with pytest.raises(Refused) as refused:
        machine.move(conn, request_id, limits.LISTED, limits.OFFERED, machine.INTAKE, "x", now=2.0)
    assert (refused.value.code, refused.value.detail) == ("wrong_state", {"state": "offered"})


def test_a_key_names_one_kind_of_move(conn: sqlite3.Connection) -> None:
    request_id = _in(conn, limits.LISTED)
    machine.move(conn, request_id, limits.LISTED, limits.OFFERED, machine.INTAKE, "x", now=2.0)
    with pytest.raises(Refused, match="key_reused"):
        machine.move(conn, request_id, limits.OFFERED, limits.WITH_WORKSPACE, machine.WORKSPACE, "x", now=2.0)


def test_nothing_but_the_close_door_closes_and_nothing_leaves_closed() -> None:
    assert {by for _f, to, by in TRANSITIONS if to == limits.CLOSED} == {machine.CLOSE_DOOR}
    assert not [t for t in TRANSITIONS if t[0] == limits.CLOSED]


def test_only_a_close_sets_when_it_closed(conn: sqlite3.Connection) -> None:
    request_id = _in(conn, limits.LISTED)
    with pytest.raises(ValueError, match="close door"):
        machine.move(conn, request_id, "listed", "offered", machine.INTAKE, "x", now=2.0, sets={"closed_at": 2.0})


def test_the_limits_and_endings_name_only_what_there_is() -> None:
    for limit in limits.LIMITS.values():
        assert set(limit.states) <= set(limits.OPEN)
        for step in limit.then:
            assert step.do != limits.CLOSED  # no wait running out ends a request
            for state in limit.states if step.do not in (limits.EXTEND, limits.FLAG) else ():
                assert (state, step.do, machine.CLOCK) in TRANSITIONS
    for ending in limits.ENDINGS.values():
        assert ending.firm == limits.NOTHING or ending.firm in limits.SENTENCES
        assert {(s, limits.CLOSED, machine.CLOSE_DOOR) for s in ending.states} <= TRANSITIONS
    assert set(limits.ENDINGS) == {
        "delivered", "answered", "nothing_asked", "already_answered", "not_a_request", "released", "asked_firm", "corrected"
    }  # fmt: skip
