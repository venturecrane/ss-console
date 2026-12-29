"""What the list printed when word patterns decided, beside what it prints now.

``litigation_calendar_was.jsonl`` holds the saved exam entries grouped as cases
(in the exam's order six at a time, and four at a time by what each was first read as) and the inputs
of the 2026-12-28 reviews. ``was`` is what the pattern code printed for each
(origin/main at c5796dbd2, run once: that code is gone). ``now`` stands only
where the dates differ, for a person to read. All invented.
Run with ``-s`` to print every case that differs."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from tasks.litigation import courtdates, depos
from litigation_testkit import read_as

HERE = Path(__file__).parent
TODAY = dt.date(2026, 12, 28)


def _cases() -> list[dict[str, Any]]:
    return [json.loads(line) for line in (HERE / "litigation_calendar_was.jsonl").read_text("utf-8").splitlines()]


def printed(c: dict[str, Any]) -> list[list[str]]:
    """``[what, date, the entry's words or the deponent]`` for every date of the case."""
    events = [
        {"subject": e["words"], "startTime": f"{e['day']}T09:00:00", "allDay": e["all_day"], "ltb": e["lawtoolbox"],
         "isDeleted": False, "reading": read_as(e["is"], who=e["who"], moved=e["moved"], day=e["moved_to"])}
        for e in c["entries"]
    ]  # fmt: skip
    papers = {"date": c["papers"], "event": "Notice", "source": {"name": "x.pdf"}} if c["papers"] else None
    m = {"case_name": c["case_name"], "next_court_date": papers}
    got = courtdates.merge(m, events, TODAY)
    out = [["Next court date", got["next"]["date"], ""]] if got["next"] else []
    out += [[label, r["date"], r["what"]] for label, r in got["rows"]]
    out += [["Flag", c["papers"], got["flag"]]] if got["flag"] else []
    rows = depos.depositions(m, events, [], [], TODAY)["rows"]
    return out + [["Deposition", r["date_set"]["date"] or "", r["deponent"]] for r in rows]


def dates(rows: list[list[str]]) -> list[tuple[str, str]]:
    return sorted((what, day) for what, day, _words in rows)


def test_every_date_that_differs_from_the_pattern_code_is_a_known_one():
    wrong = []
    for c in _cases():
        now = printed(c)
        if dates(now) != dates(c["was"]):
            print(f"\n{c['case']}")
            for e in c["entries"]:
                print(f"    {e['day']} {'all day' if e['all_day'] else '9:00 AM'} {e['words']}")
            print(f"  was {[r for r in c['was'] if r not in now]}\n  now {[r for r in now if r not in c['was']]}")
        if dates(now) != dates(c.get("now", c["was"])):
            wrong.append(c["case"])
    assert wrong == []


def test_the_cases_hold_every_exam_entry_as_the_exam_reads_it():
    exam = json.loads((HERE / "litigation_calendar_answer_key.json").read_text("utf-8"))
    want = {
        (k["words"], k.get("day"), k["want"], k.get("who", ""), k.get("moved", False), k.get("moved_to", ""))
        for k in exam
    }
    for how in ("in order", "by kind"):
        mine = [e for c in _cases() if c["case"].startswith(how) for e in c["entries"]]
        assert {(e["words"], e["own_day"], e["is"], e["who"], e["moved"], e["moved_to"]) for e in mine} == want
