"""A resume of a held map never silently re-buys a job's entries (``stages/map_resume``, 2026-12-05).

Invented values only: files a.pdf .. g.pdf, visits v001 .. v007, a clinic of no real name.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs.limits import LimitHold
from jobs.medchron import config as config_mod
from jobs.stages import compose_facts as CF, compose_visits as CV, map_resume as MR

from test_visit_fact_list import Client, each, row, unit

FILES = "abcdefg"


class Paid(Client):
    """`Client`, counting every paid call."""

    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.calls = 0

    def call(self, stage: str, **kw: Any) -> NS:
        self.calls += 1
        return super().call(stage, **kw)


def client() -> Paid:
    return Paid({f"{f}.pdf": [row(f"neck pain {n}", f"{f}.pdf", 1, "complaint")] for n, f in enumerate(FILES, 1)}, each)


def held_map(tmp_path: Path, visits: int = 7) -> tuple[NS, Path, Paid]:
    """A map that paid for its answers and then held (its holds file on disk, as ``compose_visits`` leaves it)."""
    c = client()
    sr, d = unit(tmp_path, [(f"v{n:03d}", {f"{f}.pdf": [1]}) for n, f in enumerate(FILES[:visits], 1)], c)
    assert map_(sr, d) == 0 and c.calls, "the first run pays for its answers"
    (d / CV.HOLDS).write_text(json.dumps([{"i": 1, "vid": "v001", "part": 1, "entries": 0}]) + "\n", encoding="utf-8")
    return sr, d, c


def map_(sr: NS, d: Path) -> int:
    return CV.run(sr, d, "You compose a chronology.", 4000)  # type: ignore[arg-type]


def resumed(sr: NS, c: Paid) -> NS:
    sr.doorway = c
    return sr


def test_a_held_map_resumed_with_no_change_to_its_requests_pays_nothing(tmp_path: Path) -> None:
    sr, d, _ = held_map(tmp_path)
    again = client()
    assert map_(resumed(sr, again), d) == 0
    assert again.calls == 0, "every saved answer reused"
    log = sr.log.__self__  # the list the unit's log appends to
    line = next(x for x in log if x.startswith("map resume of a held map"))
    assert "0 new request(s) to pay" in line and "21 saved answer(s) reused" in line, line


def test_a_resume_that_would_re_buy_more_than_the_lever_holds_before_paying(tmp_path: Path) -> None:
    sr, d, _ = held_map(tmp_path)
    for f in (d / CF.ANSWERS).glob("write-*.json"):
        f.unlink()  # a change to the write request's text: every write answer misses
    again = client()
    with pytest.raises(LimitHold) as got:
        map_(resumed(sr, again), d)
    assert again.calls == 0, "held before any request"
    assert got.value.setting == MR.LEVER
    assert got.value.reason.startswith(f"limit: {MR.LEVER}: a resume of a held map would pay 7 new"), got.value


def test_a_resume_within_the_lever_logs_its_count_before_paying_and_pays_only_that(tmp_path: Path) -> None:
    sr, d, _ = held_map(tmp_path)
    for f in sorted((d / CF.ANSWERS).glob("write-*.json"))[:2]:
        f.unlink()
    again = client()
    assert map_(resumed(sr, again), d) == 0
    assert again.calls == 2
    log = sr.log.__self__
    count = next(i for i, x in enumerate(log) if x.startswith("map resume of a held map"))
    paying = [i for i, x in enumerate(log) if x.startswith("map resume: paying new request")]
    assert "2 new request(s) to pay (at most 5" in log[count] and paying and count < paying[0], log


def test_the_firm_may_raise_the_lever_for_one_job(tmp_path: Path) -> None:
    sr, d, _ = held_map(tmp_path)
    for f in (d / CF.ANSWERS).glob("write-*.json"):
        f.unlink()
    sr.cfg.data["levers"][MR.LEVER] = 10
    again = client()
    assert map_(resumed(sr, again), d) == 0 and again.calls == 7


def test_a_map_that_did_not_hold_before_is_never_guarded(tmp_path: Path) -> None:
    c = client()
    sr, d = unit(tmp_path, [(f"v{n:03d}", {f"{f}.pdf": [1]}) for n, f in enumerate(FILES, 1)], c)
    assert map_(sr, d) == 0 and c.calls == 21, "extract, gap and write per visit"
    assert not any(x.startswith("map resume") for x in sr.log.__self__)


def test_the_counted_doorway_stops_at_the_lever_even_for_a_request_the_count_could_not_see() -> None:
    log: list[str] = []
    door = MR.Counted(NS(call=lambda stage, **kw: "ok", batch_stages=()), 2, 9, log.append)
    assert door.call("compose") == "ok" and door.call("compose") == "ok"
    with pytest.raises(LimitHold, match="reached 3 new paid request"):
        door.call("compose")
    assert door.batch_stages == () and len(log) == 2


def test_the_lever_is_a_known_int_lever() -> None:
    from jobs_testkit import FIRM_CONFIG

    ok = {**FIRM_CONFIG, "levers": {**(FIRM_CONFIG.get("levers") or {}), MR.LEVER: 3}}
    bad = {**FIRM_CONFIG, "levers": {**(FIRM_CONFIG.get("levers") or {}), MR.LEVER: "many"}}
    assert not [e for e in config_mod.validate(ok) if MR.LEVER in e]
    assert [e for e in config_mod.validate(bad) if MR.LEVER in e]
