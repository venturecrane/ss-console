"""The calendar reader (``litigation/calread.py``) with a scripted model: what
code checks, keeps and asks again. No test here calls a model; the saved
entries are run by hand with ``tests/tools/calread_free.py``. Invented names."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tasks.limits import LimitHold
from tasks.litigation import calread, courtdates, printout
from tasks.litigation.tools import dump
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


def _run(tmp_path: Path, events: dict[str, list[dict[str, Any]]], answer: Any = trials, task: str = "a") -> Any:
    seat = LitSeat({M1: matter_docs()})
    seat.events = events
    data = tmp_path / task
    data.mkdir(exist_ok=True)
    firm = SimpleNamespace(model=lambda _role: "m", get=lambda _key: 2)
    return SimpleNamespace(
        data=data, state=tmp_path / "state", firm=firm, seat=seat, _seat=seat, _halt=None, log=lambda _m: None,
        doorway=Doorway(answer),
    )  # fmt: skip


def _calendar(run: Any) -> dict[str, list[dict[str, Any]]]:
    return calread.calendar(run, run.seat, [M1, M2])


def test_words_are_read_once_and_kept_across_tasks_without_the_words(tmp_path: Path):
    events = {M1: [ev("Jury selection"), ev("Jury  selection", "2027-04-01"), ev("gone", isDeleted=True), ev(" ")],
              M2: [ev("Jury selection")]}  # fmt: skip
    first = _run(tmp_path, events)
    got = _calendar(first)
    assert first.doorway.sent == [["Jury selection"]]
    assert [e["reading"]["is"] for e in got[M1]] == ["trial", "trial"]
    assert "selection" not in (tmp_path / "state" / calread.NAME).read_text()
    again = _run(tmp_path, events, task="b")
    assert _calendar(again) == got and again.doorway.sent == []
    changed = {
        M1: [
            ev("Jury selection", allDay=True),
            ev("Jury selection", additionalData={"LawToolBox": {}}),
            ev("Jury selection Dept 2"),
        ]
    }
    third = _run(tmp_path, changed, task="c")
    _calendar(third)
    assert sum(len(b) for b in third.doorway.sent) == 3


@pytest.mark.parametrize("bad", [
    lambda a: [], lambda a: trials(a) * 2, lambda a: [{**trials(a)[0], "is": "party"}],
    lambda a: [{**trials(a)[0], "off": "no"}], lambda a: [{**trials(a)[0], "n": 9}],
    lambda a: [{"n": 1, **read_as("trial", off=True, to="4/5")}],
])  # fmt: skip
def test_an_entry_not_answered_once_with_allowed_values_is_asked_again_then_its_calendar_is_not_read(
    tmp_path: Path, bad: Any
):
    run = _run(tmp_path, {M1: [ev("Trial")], M2: []}, bad)
    got = _calendar(run)
    assert run.doorway.sent == [["Trial"], ["Trial"]]
    assert [courtdates.how_read(got[m]) for m in (M1, M2)] == [(False, False), (True, False)]


def test_one_unread_entry_leaves_the_rest_of_its_case(tmp_path: Path):
    run = _run(
        tmp_path, {M1: [ev("Trial"), ev("odd")]}, lambda a: [r for r in trials(a) if len(a) == 2 and r["n"] == 1]
    )
    got = _calendar(run)[M1]
    assert courtdates.how_read(got) == (False, True) and [courtdates.kind(e) for e in got] == ["trial", None]


@pytest.mark.parametrize("words,said,kept", [
    ("Depo of Pat O\u2019Brien", "Pat O'Brien", "Pat O\u2019Brien"),
    ("DEPO OF GAMMA EXAMPLE", "Gamma Example", "GAMMA EXAMPLE"), ("Depo of J.Li", "J. Li", "J.Li"),
    ("Depo re medical - Cal", "Cal", "Cal"), ("Depo of Ann", "Someone Else", ""), ("Smith depo 9am", "", ""),
    ("Smith v. Roe et al, depo of Al", "Al", "Al"), ("Depo of Smith, Pat noticed by Jones", "Pat Smith", ""),
])  # fmt: skip
def test_a_tidied_name_is_found_and_one_not_there_keeps_the_reading_without_it(
    tmp_path: Path, words: str, said: str, kept: str
):
    run = _run(tmp_path, {M1: [ev(words)]}, lambda _a: [{"n": 1, **read_as("deposition", who=said)}])
    [e] = _calendar(run)[M1]
    assert e["reading"]["is"] == "deposition" and e["reading"]["who"] == kept and len(run.doorway.sent) == 1


def test_only_the_missed_entries_are_asked_again(tmp_path: Path):
    run = _run(tmp_path, {M1: [ev("Trial"), ev("CMC")]}, lambda asked: trials(asked)[:1])
    assert len(_calendar(run)[M1]) == 2 and run.doorway.sent == [["Trial", "CMC"], ["CMC"]]


def test_many_entries_go_in_batches_and_every_one_is_read(tmp_path: Path):
    run = _run(tmp_path, {M1: [ev(f"Trial day {i}") for i in range(2 * calread.BATCH + 1)]})
    assert len(_calendar(run)[M1]) == 2 * calread.BATCH + 1
    assert sorted(len(b) for b in run.doorway.sent) == [1, calread.BATCH, calread.BATCH]


@pytest.mark.parametrize("stop", [LimitHold("per_job_cap_usd", "per_job_cap_usd: reached"), ConnectionError("down")])
def test_failed_calls_fail_the_run_only_when_no_case_has_a_reading_and_a_limit_never(tmp_path: Path, stop: Exception):
    def fails(_asked: Any) -> Any:
        raise stop

    none_read = _run(tmp_path, {M1: [ev("Trial")], M2: []}, fails)
    if isinstance(stop, LimitHold):
        assert courtdates.how_read(_calendar(none_read)[M1]) == (False, False)
    else:
        with pytest.raises(type(stop)):
            _calendar(none_read)
    _calendar(_run(tmp_path, {M1: [ev("Trial")]}, task="b"))
    new = _run(tmp_path, {M1: [ev("Trial")], M2: [ev("Trial"), ev("lunch")]}, fails, task="c")
    got = _calendar(new)
    assert [courtdates.how_read(got[m]) for m in (M1, M2)] == [(True, False), (False, True)]
    assert len(new.doorway.sent) == (1 if isinstance(stop, LimitHold) else 2)  # a limit is not tried again


def test_an_answer_cut_off_is_asked_again_in_halves(tmp_path: Path):
    def cut(asked: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return trials(asked) if len(asked) <= calread.BATCH // 2 else []

    run = _run(tmp_path, {M1: [ev(f"Trial day {i}") for i in range(calread.BATCH)]}, cut)
    assert courtdates.how_read(_calendar(run)[M1]) == (True, False)


@pytest.mark.parametrize("bad", [None, "trial", {"is": "trial"}, {**read_as("trial"), "who": [0], "to": [0, 1]}])
def test_a_kept_reading_of_another_shape_is_read_again(tmp_path: Path, bad: Any):
    events, path = {M1: [ev("Trial")]}, tmp_path / "state" / calread.NAME
    _calendar(_run(tmp_path, events))
    dump(path, dict.fromkeys(json.loads(path.read_text()), bad))
    again = _run(tmp_path, events, task="b")
    assert courtdates.kind(_calendar(again)[M1][0]) == "trial" and again.doorway.sent == [["Trial"]]


def test_readings_that_cannot_be_saved_are_still_used(tmp_path: Path):
    (tmp_path / "state").write_text("a file where the folder should be")
    run = _run(tmp_path, {M1: [ev("Trial")]})
    assert courtdates.kind(_calendar(run)[M1][0]) == "trial" and run.doorway.sent == [["Trial"]]


def test_a_run_that_may_read_nothing_new_asks_nothing_and_never_fails(tmp_path: Path):
    _calendar(_run(tmp_path, {M1: [ev("Trial")]}))
    run = _run(tmp_path, {M1: [ev("Trial")], M2: [ev("CMC")]}, task="b")
    run.kept_readings_only = True
    got = _calendar(run)
    assert run.doorway.sent == [] and [courtdates.how_read(got[m])[0] for m in (M1, M2)] == [True, False]


def test_two_writers_of_one_file_never_share_a_temporary_file(tmp_path: Path):
    def write(n: int) -> None:
        for _ in range(100):
            dump(tmp_path / "x.json", {"n": n})

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(write, range(4)))
    assert json.loads((tmp_path / "x.json").read_text())["n"] in range(4) and len(list(tmp_path.iterdir())) == 1


def test_the_deponent_is_kept_as_its_place_in_the_entry(tmp_path: Path):
    run = _run(tmp_path, {M1: [ev("Depo of  J. Li")]}, lambda _a: [{"n": 1, **read_as("deposition", who="J. Li")}])
    assert _calendar(run)[M1][0]["reading"]["who"] == "J. Li"
    assert "Li" not in (tmp_path / "state" / calread.NAME).read_text()


@pytest.mark.parametrize("words,to,day,counts_on", [
    ("Trial continued to 4/5", "4/5", "2027-04-05", "2027-04-05"),
    ("Trial continued to 4/5", "4/5", "2027-03-01", "2027-04-05"),
    ("MSC advanced to March 3", "March 3", "2027-03-17", "2027-03-03"),
    ("Trial cont'd to 4/5/27", "4/5/27", "2028-04-05", "2027-04-05"), ("now 5/1 at 9:00", "5/1", "2027-04-24", "2027-05-01"),
    ("reset to Sept. 2nd", "Sept. 2nd", "2027-08-02", "2027-09-02"), ("reset to 3-9-27", "3-9-27", "2027-02-09", "2027-03-09"),
    ("to 4/5.", "4/5.", "2027-03-05", "2027-04-05"), ("CMC cont\u2019d to Mon 6/2", "Monday 6/2", "2027-05-02", "2027-06-02"),
    ("now 5/1 at 9am", "5/1 at 9am", "2027-04-01", "2027-05-01"), ("to the 5th of April", "5th of April", "2027-03-05", "2027-04-05"),
    ("to April 5 2027", "April 5 2027", "2027-03-05", "2027-04-05"), ("to 5 April", "5 April", "2027-03-05", "2027-04-05"),
    ("to 2027-04-05", "2027-04-05", "2027-03-05", "2027-04-05"), ("to 4/5-4/9", "4/5-4/9", "2027-03-05", "2027-04-05"),
    ("to 2/29", "2/29", "2028-02-01", "2028-02-29"), ("Trial continued to 1/5", "1/5", "2026-12-10", "2027-01-05"),
    ("Trial continued to 9/9", "9/9", "2027-02-01", "2027-09-09"), ("Trial moved up to 6/2", "6/2", "2027-09-09", "2027-06-02"),
    ("Trial continued to 1/5/26", "1/5/26", "2026-12-10", "2026-01-05"), ("to Jan 5", "Jan 5", "2026-12-10", "2027-01-05"),
    ("moved to spring", "spring", "2027-03-01", None), ("vacated", "", "2027-03-01", None),
])  # fmt: skip
def test_an_entry_that_moved_counts_on_the_day_it_states(tmp_path: Path, words: str, to: str, day: str, counts_on: Any):
    run = _run(tmp_path, {M1: [ev(words, day)]}, lambda _a: [{"n": 1, **read_as("trial", off=True, to=to)}])
    got = _calendar(run)
    [e] = got[M1]
    assert (courtdates.kind(e) and courtdates.day_of(e)) == counts_on
    assert calread.undated(got) == (to == "spring")
    assert not to or to not in (tmp_path / "state" / calread.NAME).read_text()


def test_new_instructions_or_a_new_model_read_every_entry_again(tmp_path: Path, monkeypatch: Any):
    events = {M1: [ev("Trial")]}
    _calendar(_run(tmp_path, events))
    other = _run(tmp_path, events, task="b")
    other.firm.model = lambda _role: "another"
    _calendar(other)
    monkeypatch.setattr(calread, "SYSTEM", calread.SYSTEM + " More.")
    changed = _run(tmp_path, events, task="c")
    _calendar(changed)
    assert other.doorway.sent == changed.doorway.sent == [["Trial"]]


def test_the_saved_entries_are_whole():
    cases = json.loads(KEY.read_text(encoding="utf-8"))
    assert len({(c["words"], c.get("day")) for c in cases}) == len(cases) >= 80
    assert {c["want"] for c in cases} == {*calread.IS, None} - {calread.NOTHING}
    for c in cases:
        assert ("who" in c) == (c["want"] == calread.DEPOSITION) and c.get("who", "") in c["words"]
        assert c["want"] or not c.get("moved")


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
