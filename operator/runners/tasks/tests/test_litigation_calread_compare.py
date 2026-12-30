"""``tests/tools/calread_free.py ask``, ``keep`` and ``compare`` on the data dir
of a list saved before the reader. All invented; the code from before is this
code with a word rule in place of the reader."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from litigation_testkit import read_as

TASKS = Path(__file__).parents[1]
#: Each entry's words, day, and what the hand-work session answers (None: it left it out).
ENTRIES: dict[str, list[tuple[str, str, Any]]] = {
    "m1": [("Zeta Trial binders", "2027-02-20", read_as("trial", itself=False)), ("Zeta Trial", "2027-03-01", read_as("trial")),
           ("Zeta Trial selection", "2027-02-10", read_as("hearing")), ("Zeta odd", "2027-03-09", None)],
    "m2": [("Yota Trial", "2027-03-01", read_as("trial"))],
    "m3": [("Trial or depo of Xander", "2027-01-05", read_as("deposition", who="Xander"))],
    "m4": [("Yota Trial selection", "2027-04-01", read_as("hearing"))],
}  # fmt: skip
#: What the code from before does here: "Trial" anywhere is the trial, and nothing is a deposition.
RULE = """

def event(e):
    return {"is": "trial"} if "Trial" in e["subject"] else {}


def how_read(events):
    return events is not None, False


def _moved_to(e):
    return ""


_shown = shown


def shown(ms, calendar, today):
    for es in calendar.values():
        for e in es:
            e["reading"] = {"moved": False}
    return _shown(ms, calendar, today)
"""


@pytest.fixture
def before(tmp_path: Path) -> Path:
    """A checkout from before the reader: links to this code, with its own ``courtdates`` and no ``calread``."""
    code = tmp_path / "checkout" / "operator" / "runners" / "tasks" / "tasks"
    (code / "litigation").mkdir(parents=True)
    for there, here in ((TASKS / "tasks", code), (TASKS / "tasks" / "litigation", code / "litigation")):
        for p in there.iterdir():
            if p.name not in ("litigation", "courtdates.py", "calread.py", "__pycache__"):
                (here / p.name).symlink_to(p)
    ours = (TASKS / "tasks" / "litigation" / "courtdates.py").read_text(encoding="utf-8")
    (code / "litigation" / "courtdates.py").write_text(ours + RULE, encoding="utf-8")
    return tmp_path / "checkout"


@pytest.fixture
def data(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    papers = {"date": "2027-02-20", "event": "Trial", "source": {"name": "Zeta order.pdf"}}
    finals = [{"matter_id": m, "number": f"77{m}", "case_name": "Gamma v. Omega", "defendants": [],
               "next_court_date": papers if m == "m1" else None} for m in ENTRIES]  # fmt: skip
    calendar = {
        m: [{"subject": w, "startTime": f"{day}T09:00:00", "endTime": None, "allDay": False, "isDeleted": False,
             "ltb": False} for w, day, _r in es]
        for m, es in ENTRIES.items()
    }  # fmt: skip
    for name, body in (("final", finals), ("calendar", calendar), ("book-printout", {"as_of": "2026-12-28"})):
        (d / f"{name}.json").write_text(json.dumps(body), encoding="utf-8")
    return d


def _tool(what: str, data: Path, *more: str) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-B", str(TASKS / "tests" / "tools" / "calread_free.py"), what, str(data)]
    cmd += ["--readings", str(data.parent / "readings.json"), "--model", "m", *more]
    return subprocess.run(  # noqa: S603 - no shell: this Python, our own script and a test's folder
        cmd, capture_output=True, text=True, check=False, env={**os.environ, "PYTHONPATH": str(TASKS)}
    )


def _read_by_hand(data: Path) -> None:
    assert _tool("ask", data).returncode == 0
    said = {w: r for es in ENTRIES.values() for w, _day, r in es}
    asked = data / "calendar-asked" / "batch-001.txt"
    rows = [json.loads(line) for line in asked.read_text(encoding="utf-8").splitlines()]
    answer = {"entries": [{"n": r["n"], **said[r["words"]]} for r in rows if said[r["words"]]]}
    asked.with_suffix(".json").write_text(json.dumps(answer), encoding="utf-8")
    assert "still unread: 1" in _tool("keep", data).stdout


def test_a_list_from_before_is_compared_in_counts_and_its_words_stay_in_the_data_dir(data: Path, before: Path):
    _read_by_hand(data)
    held = {p: p.read_bytes() for p in data.parent.rglob("*") if p.is_file()}
    r = _tool("compare", data, "--before", str(before))
    assert r.returncode == 0, r.stderr
    for line in (
        "entries: 7, unread: 1", "cases compared: 4", "the same: 1", "different: 3",
        "  Trial: date changed: 1", "  Trial: lost: 1", "  Hearing: gained: 1", "  Trial: label changed to Hearing: 1", "  Deposition: gained: 1",
        "case 1: calendar marked partly read", "case 1: papers and calendar give two answers: now said",
        "case 3: Trial: lost [deposition]", "case 3: Deposition: gained [deposition]",
    ):  # fmt: skip
        assert line in r.stdout.splitlines(), (line, r.stdout)
    assert not [
        w for w in ("Zeta", "Yota", "Xander", "Gamma", "binders", "order", "77m", "m1") if w in r.stdout + r.stderr
    ]
    now = {p: p.read_bytes() for p in data.parent.rglob("*") if p.is_file()}
    assert {p.name for p in now.keys() - held.keys()} == {"calendar-compare.json"}
    assert all(now[p] == b for p, b in held.items())
    detail = json.loads((data / "calendar-compare.json").read_text(encoding="utf-8"))
    assert [c["case"] for c in detail["cases"]] == [1, 3, 4] and "Zeta Trial binders" in json.dumps(detail)


@pytest.mark.parametrize("name", ["final.json", "calendar.json", "book-printout.json"])
def test_a_data_dir_that_lacks_what_it_needs_stops_and_names_it(data: Path, before: Path, name: str):
    (data / name).unlink()
    r = _tool("compare", data, "--before", str(before))
    assert r.returncode == 1 and f"no {name}" in r.stderr and not (data / "calendar-compare.json").exists()


def test_it_stops_on_a_checkout_that_has_the_reader_and_on_readings_that_answer_nothing(data: Path, before: Path):
    (data.parent / "readings.json").write_text("{}", encoding="utf-8")
    assert "no entry has a reading" in _tool("compare", data, "--before", str(before)).stderr
    _read_by_hand(data)
    assert "already holds the calendar reader" in _tool("compare", data, "--before", str(TASKS.parents[2])).stderr
