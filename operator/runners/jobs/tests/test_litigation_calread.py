"""The calendar reader (``litigation/calread.py``) with a scripted model: what
code checks, keeps and asks again. No test here calls a model; the saved
entries are run by hand with ``tests/tools/calread_free.py``. Invented names."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jobs.limits import LimitHold
from jobs.litigation import calread, courtdates, printout
from jobs.litigation.tools import dump
from litigation_testkit import M1, M2, LitSeat, matter_docs, read_as

KEY = Path(__file__).parent / "litigation_calendar_answer_key.json"


def ev(subject: str, day: str = "2027-03-01", **kw: Any) -> dict[str, Any]:
    return {"subject": subject, "startTime": f"{day}T09:00:00", "allDay": False, "isDeleted": False, "ltb": False, **kw}


class Doorway:
    """Answers each batch with ``answer(rows asked)``; ``sent`` is every batch's words."""

    def __init__(self, answer: Any) -> None:
        self.answer, self.sent = answer, []

    def call(self, stage: str, *, messages: list[dict[str, Any]], **_kw: Any) -> Any:
        asked = [json.loads(line) for line in messages[0]["content"].splitlines()]
        self.sent.append([a["words"] for a in asked])
        text = json.dumps({"entries": self.answer(asked)})
        return SimpleNamespace(message=SimpleNamespace(content=[{"type": "text", "text": text}]))


def trials(asked: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"n": a["n"], **read_as("trial")} for a in asked]


def _run(tmp_path: Path, events: dict[str, list[dict[str, Any]]], answer: Any = trials, job: str = "a") -> Any:
    seat = LitSeat({M1: matter_docs()})
    seat.events = events
    data = tmp_path / job
    data.mkdir(exist_ok=True)
    firm = SimpleNamespace(model=lambda _role: "m", get=lambda _key: 2)
    return SimpleNamespace(
        data=data, state=tmp_path / "state", firm=firm, seat=seat, _seat=seat, _halt=None, log=lambda _m: None,
        doorway=Doorway(answer),
    )  # fmt: skip


def _calendar(run: Any) -> dict[str, list[dict[str, Any]]]:
    return calread.calendar(run, run.seat, [M1, M2])


def test_words_are_read_once_and_kept_across_jobs_without_the_words(tmp_path: Path):
    events = {M1: [ev("Jury selection"), ev("Jury  selection", "2027-04-01"), ev("gone", isDeleted=True), ev(" ")],
              M2: [ev("Jury selection")]}  # fmt: skip
    first = _run(tmp_path, events)
    got = _calendar(first)
    assert first.doorway.sent == [["Jury selection"]]
    assert [e["reading"]["is"] for e in got[M1]] == ["trial", "trial"]
    assert "selection" not in (tmp_path / "state" / calread.NAME).read_text()
    again = _run(tmp_path, events, job="b")
    assert _calendar(again) == got and again.doorway.sent == []
    changed = {
        M1: [
            ev("Jury selection", allDay=True),
            ev("Jury selection", additionalData={"LawToolBox": {}}),
            ev("Jury selection Dept 2"),
        ]
    }
    third = _run(tmp_path, changed, job="c")
    _calendar(third)
    assert sum(len(b) for b in third.doorway.sent) == 3


@pytest.mark.parametrize("bad", [
    lambda a: [], lambda a: trials(a) * 2, lambda a: [{**trials(a)[0], "is": "party"}],
    lambda a: [{**trials(a)[0], "off": "no"}], lambda a: [{**trials(a)[0], "n": 9}],
    lambda a: [{"n": 1, **read_as("deposition", who="Someone Else")}],
    lambda a: [{"n": 1, **read_as("trial", off=True, to="4/5")}],
])  # fmt: skip
def test_an_entry_not_answered_once_with_allowed_values_is_asked_again_then_its_calendar_is_not_read(
    tmp_path: Path, bad: Any
):
    run = _run(tmp_path, {M1: [ev("Trial")], M2: []}, bad)
    got = _calendar(run)
    assert run.doorway.sent == [["Trial"], ["Trial"]]
    assert got == {M2: []}
    [m] = courtdates.shown([{"matter_id": M1}], got, courtdates.dt.date(2026, 12, 28))
    assert m["court_dates"]["read"] is False


def test_only_the_missed_entries_are_asked_again(tmp_path: Path):
    run = _run(tmp_path, {M1: [ev("Trial"), ev("CMC")]}, lambda asked: trials(asked)[:1])
    assert len(_calendar(run)[M1]) == 2 and run.doorway.sent == [["Trial", "CMC"], ["CMC"]]


def test_many_entries_go_in_batches_and_every_one_is_read(tmp_path: Path):
    run = _run(tmp_path, {M1: [ev(f"Trial day {i}") for i in range(2 * calread.BATCH + 1)]})
    assert len(_calendar(run)[M1]) == 2 * calread.BATCH + 1
    assert sorted(len(b) for b in run.doorway.sent) == [1, calread.BATCH, calread.BATCH]


def test_a_limit_stops_the_run_and_every_call_failing_fails_it(tmp_path: Path):
    def held(_asked: Any) -> Any:
        raise LimitHold("per_job_cap_usd", "per_job_cap_usd: reached")

    with pytest.raises(LimitHold):
        _calendar(_run(tmp_path, {M1: [ev("Trial")]}, held))

    def down(_asked: Any) -> Any:
        raise ConnectionError("down")

    with pytest.raises(ConnectionError):
        _calendar(_run(tmp_path, {M1: [ev("Trial")]}, down, job="b"))


def test_the_deponent_is_kept_as_its_place_in_the_entry(tmp_path: Path):
    run = _run(tmp_path, {M1: [ev("Depo of  J. Li")]}, lambda _a: [{"n": 1, **read_as("deposition", who="J. Li")}])
    assert _calendar(run)[M1][0]["reading"]["who"] == "J. Li"
    assert "Li" not in (tmp_path / "state" / calread.NAME).read_text()


@pytest.mark.parametrize("words,to,day,on", [
    ("Trial continued to 4/5", "4/5", "2027-04-05", True), ("Trial continued to 4/5", "4/5", "2027-03-01", False),
    ("MSC advanced to March 3", "March 3", "2027-03-03", True), ("Trial cont'd to 4/5/27", "4/5/27", "2027-04-05", True),
    ("Trial cont'd to 4/5/27", "4/5/27", "2028-04-05", False), ("now 5/1 at 9:00", "5/1", "2027-05-01", True),
    ("reset to Sept. 2nd", "Sept. 2nd", "2027-09-02", True), ("reset to 3-9-27", "3-9-27", "2027-03-09", True),
    ("moved to spring", "spring", "2027-03-01", False), ("vacated", "", "2027-03-01", False),
])  # fmt: skip
def test_an_entry_moved_to_its_own_day_is_on(tmp_path: Path, words: str, to: str, day: str, on: bool):
    run = _run(tmp_path, {M1: [ev(words, day)]}, lambda _a: [{"n": 1, **read_as("trial", off=True, to=to)}])
    got = _calendar(run)
    assert (courtdates.kind(got[M1][0]) == "trial") is on
    assert calread.undated(got) == (to == "spring")
    assert not to or to not in (tmp_path / "state" / calread.NAME).read_text()


def test_new_instructions_or_a_new_model_read_every_entry_again(tmp_path: Path, monkeypatch: Any):
    events = {M1: [ev("Trial")]}
    _calendar(_run(tmp_path, events))
    other = _run(tmp_path, events, job="b")
    other.firm.model = lambda _role: "another"
    _calendar(other)
    monkeypatch.setattr(calread, "SYSTEM", calread.SYSTEM + " More.")
    changed = _run(tmp_path, events, job="c")
    _calendar(changed)
    assert other.doorway.sent == changed.doorway.sent == [["Trial"]]


def test_the_saved_entries_are_whole():
    cases = json.loads(KEY.read_text(encoding="utf-8"))
    assert len({(c["words"], c.get("day")) for c in cases}) == len(cases) >= 80
    assert {c["want"] for c in cases} == {*calread.IS, None} - {calread.NOTHING}
    for c in cases:
        assert ("who" in c) == (c["want"] == calread.DEPOSITION) and c.get("who", "") in c["words"]


def test_the_replay_works_a_saved_list_out_again_from_a_readings_file(tmp_path: Path, capsys: Any):
    entries = [ev("Jury selection"), ev("Depo of J. Li", "2027-01-05"), ev("CMC moved to spring")]
    said = [read_as("trial"), read_as("deposition", who="J. Li"), read_as("cmc", off=True, to="spring")]
    rows = [{"n": n, **r} for n, r in enumerate(said, 1)]
    none = {"date": None, "event": None, "source": None}
    m = {"matter_id": M1, "number": "1", "case_name": "Gamma v. Delta", "next_court_date": none}
    printed = {**m, "defendants": [], "depositions": {"calendar_read": True, "details_read": False, "rows": []}}
    for name, body in (("shown", [printed]), ("final", [m]), ("calendar", {M1: entries}),
                       ("book-printout", {"as_of": "2026-12-28"})):  # fmt: skip
        dump(tmp_path / f"{name}.json", body)
    readings, recipe, out = tmp_path / "r.json", tmp_path / "recipe.yaml", tmp_path / "x.pdf"
    dump(readings, calread.checked(entries, {"entries": rows}, "m"))
    recipe.write_text('sections: ["dates", "depositions"]')
    assert (
        printout.main(
            [
                str(tmp_path),
                "--readings",
                str(readings),
                "--read-model",
                "m",
                "--layout",
                str(recipe),
                "--out",
                str(out),
            ]
        )
        == 0
    )
    got = capsys.readouterr().out
    assert "calendars_read: 1 of 1" in got and "calendar_dates_gained: 2" in got and "calendar_dates_lost: 0" in got
    assert "moved_to_no_date: 1" in got
    text = "\n".join(printout.text_of(out))
    assert "2027-03-01" in text and "2027-01-05" in text and "J. Li" in text
