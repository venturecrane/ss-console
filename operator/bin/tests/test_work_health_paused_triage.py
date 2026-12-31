"""The hourly triage while a client has the Operator paused: work that waits on their resume says so, and nobody at SMD
is told to finish it by hand.

Names the builder conforms to: a keyword ``paused: bool = False`` on ``work_health_owed.smd_owed_items`` and on
``work_health_workspace_eight.items``. Its source is the stop level each heartbeat already carries to the console
(``fleet_status.sticky_stop_level``), which ``work-health.py`` ``Console`` reads into ``status``: the last tests go through
the script, so the column has to be asked for.

Every value is invented."""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from bin.lib import work_health as wh
from bin.lib import work_health_owed as owed_wh
from bin.lib import work_health_workspace_eight as eight

UTC = timezone.utc
NOW = datetime(2031, 3, 4, 18, 0, tzinfo=UTC)
CFG = wh.load_config()
SEAT = "pilot-example"
OWED = "01JOWEDSTAGEDAAAAAAAAAAAAA"
ROW = "01" + "E" * 24  # one the workspace's listing takes: no I, L, O or U
WS = {"app": "ops-example", "slug": "example", "seat": SEAT}
SAYS = "paused, waiting on resume"
BY_HAND = ("by hand", "finish command", "staged.json", "Get it going", "MISS")
ages = pytest.mark.parametrize("minutes", [20, 90, 60 * 30])


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _row(minutes: int = 90, taker: str = "workspace") -> dict[str, Any]:
    return {
        "id": OWED,
        "created_at": _stamp(NOW - timedelta(minutes=minutes + 60)),
        "kind": "workspace_task_stopped",
        "request_ref": "<CAstaged@mail.firm.example>",
        "detail": "invented",
        "taker": taker,
        "reason": "task_stopped",
        "deadline_at": _stamp(NOW + timedelta(hours=70)),
        "claimed_at": _stamp(NOW - timedelta(minutes=minutes + 60)),
        "staged_at": _stamp(NOW - timedelta(minutes=minutes)),
    }


def _owed(row: dict[str, Any], closed: Any = None, **kw: Any) -> list[wh.Item]:
    return owed_wh.smd_owed_items(SEAT, [], CFG, NOW, closed, {"owed": [row], "owed_tasks": []}, **kw)


def _waits(it: wh.Item) -> None:
    said = f"{it.what} {it.todo}"
    assert SAYS in said and not [w for w in BY_HAND if w in said]


# -- the seat's staged row ---------------------------------------------------------------------------------------------


@ages
def test_a_staged_row_of_a_paused_seat_waits_on_the_resume(minutes: int) -> None:
    """FALSIFIER: the line as today, and SMD finishes by hand what the client stopped."""
    (it,) = _owed(_row(minutes), paused=True)
    _waits(it)
    assert it.seat == SEAT and it.task == OWED and OWED in it.key


def test_it_is_one_line_from_hour_to_hour() -> None:
    assert len({_owed(_row(m), paused=True)[0].key for m in (20, 90, 1800)}) == 1


@ages
def test_a_seat_nobody_paused_reads_as_today(minutes: int) -> None:
    (was,), (it,) = _owed(_row(minutes)), _owed(_row(minutes), paused=False)
    assert (it.what, it.todo, it.key, it.kind) == (was.what, was.todo, was.key, was.kind) and SAYS not in it.what


def test_a_row_given_back_to_smd_is_still_smds_under_a_pause() -> None:
    (was,), (it,) = _owed(_row(taker="smd")), _owed(_row(taker="smd"), paused=True)
    assert (it.what, it.todo) == (was.what, was.todo)


def test_a_row_closed_by_hand_is_gone_under_a_pause_too() -> None:
    assert _owed(_row(), {(SEAT, OWED)}, paused=True) == []


# -- the workspace's own line ------------------------------------------------------------------------------------------


def _request(how: str, hours: int = 3, **kw: Any) -> list[wh.Item]:
    listed = eight.parse(f"EIGHT {ROW} finish {hours * 3600} {how} -\nEIGHTLISTED\n")
    return eight.items(WS, {"read_at": NOW.isoformat(), "eight": listed}, NOW, **kw)


@pytest.mark.parametrize("how", ["open", "stopped:seat_paused", "stopped:seat_error_seat_paused"])
def test_a_request_that_stands_still_on_a_paused_seat_waits_on_the_resume(how: str) -> None:
    (it,) = _request(how, paused=True)
    _waits(it)
    assert it.task == ROW


@pytest.mark.parametrize("how", ["person:still_wrong", "stopped:value_error"])
def test_a_request_that_ended_for_another_reason_is_still_smds(how: str) -> None:
    (was,), (it,) = _request(how), _request(how, paused=True)
    assert (it.what, it.todo) == (was.what, was.todo) and it.what.startswith("MISS")


@pytest.mark.parametrize("how", ["open", "person:still_wrong"])
def test_a_request_of_a_seat_nobody_paused_reads_as_today(how: str) -> None:
    (was,), (it,) = _request(how), _request(how, paused=False)
    assert (it.what, it.todo, it.key) == (was.what, was.todo, was.key)


@pytest.mark.parametrize("paused", [False, True])
@pytest.mark.parametrize("by", ["", "seat_error_"])
@pytest.mark.parametrize(
    "code", ["seat_not_permitted", "seat_limit_unread", "seat_stop_unread", "seat_word_added_later"]
)
def test_a_request_the_seat_itself_holds_says_the_seat_is_what_to_mend(
    monkeypatch: pytest.MonkeyPatch, code: str, by: str, paused: bool
) -> None:
    """FALSIFIER: the line of a request that failed, and SMD is sent to finish by hand what the seat refuses by hand too.
    Listed at any age, one line from hour to hour. The last word is one no code here names."""
    monkeypatch.setattr(eight, "PAUSED", eight.PAUSED | {"seat_word_added_later"})
    (it,) = _request(f"stopped:{by}{code}", paused=paused)
    said = f"{it.what} {it.todo}"
    assert f"({code})" in it.what and "Mend the seat" in it.todo and SAYS not in said
    assert "Finish the request" not in said and "finish it by hand" not in said and it.task == ROW
    (old,), (new,) = (_request(f"stopped:{by}{code}", hours=h, paused=paused) for h in (200, 0))
    assert old.key == new.key == it.key


@pytest.mark.parametrize("by", ["", "seat_error_"])
def test_the_clients_pause_on_a_seat_read_as_not_paused_is_an_open_request(by: str) -> None:
    """They resumed and the next look has not come, or the heartbeat is behind. FALSIFIER: read it as a request that
    failed, and SMD is told to finish by hand one that goes on by itself."""
    assert _request(f"stopped:{by}seat_paused", hours=1) == []
    (was,), (it,) = _request("open"), _request(f"stopped:{by}seat_paused")
    assert (it.kind, it.what, it.todo, it.key) == (was.kind, was.what, was.todo, was.key)


# -- from the console's own row ----------------------------------------------------------------------------------------


@pytest.fixture
def cli() -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "work-health.py"
    if "work_health_cli" not in sys.modules:
        spec = importlib.util.spec_from_file_location("work_health_cli", path)
        assert spec and spec.loader
        sys.modules["work_health_cli"] = module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return sys.modules["work_health_cli"]


class _D1:
    """The console's records: one seat's status row, holding only the columns the question names."""

    def __init__(self, level: str) -> None:
        self.row = {
            "customer_slug": SEAT,
            "last_heartbeat_ts": NOW.isoformat(),
            "process_uptime_seconds": 90_000,
            "connectors_json": None,
            "sticky_stop_level": level,
        }

    def execute(self, sql: str, *_a: Any) -> list[dict[str, Any]]:
        if "FROM fleet_status" not in sql:
            return []
        return [{k: v for k, v in self.row.items() if k in sql}]


@pytest.mark.parametrize(("level", "waits"), [("HARD_STOP", True), ("OK", False), ("SOFT_STOP", False)])
def test_the_script_reads_the_pause_from_the_seats_heartbeat(
    level: str, waits: bool, cli: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "customer_yaml", lambda _slug: {})
    monkeypatch.setattr(cli, "graph_check", lambda _slug: (None, None, None))
    monkeypatch.setattr(cli.owed_wh, "read_open_owed", lambda _slug: {"owed": [_row()], "owed_tasks": []})
    console = cli.Console(_D1(level))
    items, _gaps, _resolved = cli.evaluate_seat(SEAT, CFG, console, NOW, [])
    (it,) = [i for i in items if i.task == OWED]
    assert (SAYS in f"{it.what} {it.todo}") is waits
