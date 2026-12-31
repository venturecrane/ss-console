"""The library keeper's reading in the hourly triage (bin/lib/work_health_workspace_stock.py, read by
work_health_workspace_tasks.items): a bad example and a keeper that stopped completing are items, a reading
that did not finish is a gap, never clean. `fly` is replaced by a fake runner; every name and id is invented."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bin.lib import work_health_workspace_stock as stock
from bin.lib import work_health_workspace_tasks as tasks

NOW = datetime(2026, 12, 21, 18, 0, tzinfo=timezone.utc)
LISTING = "VOICELISTED\nSTRUCTURELISTED\nPREFERENCESLISTED\nEIGHTLISTED\nLISTED\n"


def _repo(tmp_path: Path, on: bool = True) -> Path:
    d = tmp_path / "operator" / "ops-machine"
    d.mkdir(parents=True, exist_ok=True)
    entry = {"app": "ops-example-firm", "seat_app": "hermes-example-firm", "workrunner": {"stock_keeper": on}}
    (d / "workspaces.json").write_text(json.dumps({"workspaces": {"example-firm": entry}}))
    return tmp_path


def _runner(reading: str | None, calls: list | None = None):
    def run(argv, env):
        if calls is not None:
            calls.append(argv[-1])
        if argv[1:3] == ["machine", "list"]:
            return 0, json.dumps([{"id": "m1", "state": "started"}])
        if argv[1:3] == ["ssh", "console"] and "stock_keeper health" in argv[-1]:
            return (1, "") if reading is None else (0, reading + "STOCKEND\n")
        return 0, LISTING

    return run


def _epoch(hours: float) -> int:
    return int((NOW - timedelta(hours=hours)).timestamp())


def test_the_reading_is_its_own_bounded_call(tmp_path: Path) -> None:
    calls: list = []
    tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner("STOCKRUN 0 off\nSTOCKLISTED\n", calls))
    (health,) = [c for c in calls if "stock_keeper health" in c]
    assert "hermes-example-firm" in health and "STOCKEND" in health and "timeout" in health
    assert len([c for c in calls if "VOICELISTED" in c]) == 1 and "VOICELISTED" not in health


def test_off_and_a_fresh_pass_are_clean(tmp_path: Path) -> None:
    for reading in ("STOCKRUN 0 off\nSTOCKLISTED\n", f"STOCKRUN {_epoch(3)} ok\nSTOCKLISTED\n"):
        items, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / f"{len(reading)}.json", _runner(reading))
        assert items == [] and gaps == {}


def test_a_bad_example_is_an_item_and_stands_while_unread(tmp_path: Path) -> None:
    """FALSIFIER: without the reading, an example the Operator wrote sits in the library as an attorney's voice."""
    cache = tmp_path / "c.json"
    reading = f"STOCKRUN {_epoch(3)} ok\nSTOCKBAD memo F-77 operator_created\nSTOCKLISTED\n"
    items, gaps = tasks.items(_repo(tmp_path), NOW, cache, _runner(reading))
    (it,) = items
    assert (it.kind, gaps) == (stock.BAD_KIND, {}) and "F-77" in it.what and "library_retire" in it.todo
    later = NOW + timedelta(hours=1)
    items, gaps = tasks.items(_repo(tmp_path), later, cache, _runner(None))
    assert [i.key for i in items] == [it.key]  # carried from the last reading
    assert gaps["example-firm"] == [
        "library keeper not checked: its health reading did not finish (an older checkout, or no tasks venv)."
    ]


def test_an_old_checkout_is_a_gap_never_clean(tmp_path: Path) -> None:
    for out in ("", "STOCKRUN 0 ok\n", "No module named document_deliverables.support.stock_keeper\n"):
        items, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(out))
        assert items == [] and "library keeper not checked" in gaps["example-firm"][0]


def test_a_keeper_switched_on_with_no_pass_in_48_hours_is_an_item(tmp_path: Path) -> None:
    cache = tmp_path / "c.json"
    items, _ = tasks.items(_repo(tmp_path), NOW, cache, _runner("STOCKRUN 0 not_run\nSTOCKLISTED\n"))
    assert items == []  # just switched on: the clock starts at the first hour seen on
    later = NOW + timedelta(hours=49)
    items, _ = tasks.items(_repo(tmp_path), later, cache, _runner("STOCKRUN 0 running\nSTOCKLISTED\n"))
    (it,) = items
    assert it.kind == stock.STALE_KIND and "has not completed a pass" in it.what
    old = f"STOCKRUN {int((later - timedelta(hours=50)).timestamp())} seat_unreachable\nSTOCKLISTED\n"
    (it,) = tasks.items(_repo(tmp_path), later, cache, _runner(old))[0]
    assert "seat_unreachable" in it.what


def test_an_odd_bad_line_is_kept_as_unknown() -> None:
    got = stock.parse("STOCKRUN 5 ok\nSTOCKBAD a b\nSTOCKLISTED\n")
    want = {"kind": "unknown", "file_id": "unknown", "code": "unknown"}
    assert got == {
        "epoch": 5, "code": "ok", "bad": [want], "unchecked": 0, "unlisted": 0, "unruled": {}, "behind": [], "new_kinds": 0, "reader": "", "kinds": None
    }  # fmt: skip
    assert stock.parse("STOCKRUN 5 ok\n") is None


def test_held_examples_it_could_not_check_are_kept_as_information_never_an_item(tmp_path: Path) -> None:
    """FALSIFIER: the count was dropped by the reading, so nobody could see examples the keeper never checked."""
    reading = f"STOCKRUN {_epoch(3)} ok\nSTOCKUNCHECKED 4\nSTOCKUNLISTED 2\nSTOCKLISTED\n"
    assert (stock.parse(reading) or {})["unchecked"] == 4 and (stock.parse(reading) or {})["unlisted"] == 2
    cache = tmp_path / "c.json"
    items, gaps = tasks.items(_repo(tmp_path), NOW, cache, _runner(reading))
    assert items == [] and gaps == {}
    assert json.loads(cache.read_text())["ops-example-firm#stock"]["unchecked"] == 4


def test_a_switch_off_in_the_triages_own_registry_makes_no_call_and_says_no_gap(tmp_path: Path) -> None:
    """FALSIFIER: every workspace was read with the switch off, and an older checkout's unfinished reading
    became the "not checked" gap on every workspace that never had a keeper."""
    calls: list = []
    items, gaps = tasks.items(_repo(tmp_path, on=False), NOW, tmp_path / "c.json", _runner(None, calls))
    assert [c for c in calls if "stock_keeper health" in c] == [] and items == [] and gaps == {}
    # Switched on, an older checkout is still the gap.
    items, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(None))
    assert "library keeper not checked" in gaps["example-firm"][0]


def test_a_request_defect_and_a_seat_with_no_record_are_each_one_item(tmp_path: Path) -> None:
    """FALSIFIER: a pass that ended submit_defect or no_record read as a clean pass."""
    for code, kind in (("submit_defect", stock.DEFECT_KIND), ("no_record", stock.NO_RECORD_KIND)):
        reading = f"STOCKRUN {_epoch(3)} {code}\nSTOCKLISTED\n"
        items, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / f"{code}.json", _runner(reading))
        assert [i.kind for i in items] == [kind] and gaps == {}


def test_a_slot_with_no_rule_and_a_kind_the_seat_lacks_are_information_never_an_item(tmp_path: Path) -> None:
    """The keeper names each library slot it has no rule for, with the code's reason, and each kind the seat's
    image did not know: kept on the reading for the triage, never a miss of their own."""
    reading = (
        f"STOCKRUN {_epoch(3)} ok\nSTOCKUNRULED demand_letter.pre_suit variant_not_read_from_paper\n"
        "STOCKSEATBEHIND complaint\nSTOCKUNCHECKED 0\nSTOCKUNLISTED 0\nSTOCKLISTED\n"
    )
    got = stock.parse(reading) or {}
    assert got["unruled"] == {"demand_letter.pre_suit": "variant_not_read_from_paper"}
    assert got["behind"] == ["complaint"] and got["bad"] == []
    cache = tmp_path / "c.json"
    items, gaps = tasks.items(_repo(tmp_path), NOW, cache, _runner(reading))
    assert items == [] and gaps == {}
    assert json.loads(cache.read_text())["ops-example-firm#stock"]["behind"] == ["complaint"]


def test_new_kinds_are_read_as_a_count_and_a_kind_key_is_never_taken() -> None:
    assert stock.parse("STOCKRUN 5 ok\nSTOCKKIND new 3\nSTOCKLISTED\n")["new_kinds"] == 3  # type: ignore[index]
    assert stock.parse("STOCKRUN 5 ok\nSTOCKKIND new invented_kind\nSTOCKLISTED\n")["new_kinds"] == 0  # type: ignore[index]
