"""The negotiation watch's switch-on bar, scored by code (bin/lib/negotiation_proof.py, bin/negotiation-proof.py):
every real item entered or surfaced in every run, no wrong row, the same rows entered in all three runs,
and a key in a shape the scorer does not read stops it. Made-up file ids and figures only."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from bin.lib import negotiation_proof as p

SCRIPT = Path(__file__).resolve().parents[1] / "negotiation-proof.py"

#: Two files of one carrier offer, one firm demand, a file already on the tab, a file that is no event.
KEY = [
    {"file_id": "F-OFFER-A", "verdict": p.REAL, "side": "theirs", "amount": 15000, "date": "2031-02-03", "event": "e1"},
    {"file_id": "F-OFFER-B", "verdict": p.REAL, "side": "theirs", "amount": 15000, "date": "2031-02-03", "event": "e1"},
    {"file_id": "F-DEMAND", "verdict": p.REAL, "side": "ours", "amount": 90000, "date": None, "event": "e2"},
    {"file_id": "F-ONTAB", "verdict": p.ON_TAB, "side": None, "amount": None, "date": None, "event": None},
    {"file_id": "F-NONE", "verdict": p.NOT_EVENT},
]


def _o(fid: str, status: str, side: str | None, cents: int | None, date: str | None, row: int | None = 0) -> dict:
    kind = {"theirs": "offer", "ours": "demand"}.get(side or "", None)
    return {"file_id": fid, "status": status, "side": side, "kind": kind, "cents": cents, "date": date, "row": row}


GOOD = [
    _o("F-OFFER-A", "enter", "theirs", 1_500_000, "2031-02-03", 1),
    _o("F-OFFER-B", "already_present", "theirs", 1_500_000, "2031-02-03", 1),
    _o("F-DEMAND", "surfaced", "ours", None, None, None),
    _o("F-ONTAB", "already_present", "theirs", 500_000, "2030-12-01", 0),
    _o("F-NONE", "surfaced", None, None, None, None),
]


def _key() -> list[p.KeyItem]:
    return [p._item(k, f"k[{i}]") for i, k in enumerate(KEY)]


def _score(*runs: list[dict[str, Any]]) -> p.Report:
    return p.score(_key(), [(f"r{i + 1}", r) for i, r in enumerate(runs)])


def test_three_runs_that_enter_or_surface_every_real_item_and_nothing_wrong_pass() -> None:
    report = _score(GOOD, GOOD, GOOD)
    assert report.passed, report.problems
    assert report.runs[0].entered == {("F-OFFER-A", "theirs", "offer", 1_500_000, "2031-02-03", 1)}


def test_a_real_item_neither_entered_nor_surfaced_fails() -> None:
    run = [o for o in GOOD if o["file_id"] != "F-DEMAND"]
    report = _score(GOOD, run, GOOD)
    assert not report.passed and any("F-DEMAND" in x and "run r2" in x for x in report.problems)


def test_a_second_file_found_present_counts_only_when_the_run_entered_that_event() -> None:
    run = [o for o in GOOD if o["file_id"] != "F-OFFER-A"]  # B says present, but no run row entered it
    report = _score(run, run, run)
    assert any("F-OFFER-B" in x for x in report.problems)


def test_a_surface_about_another_figure_does_not_cover_a_real_item() -> None:
    run = [o for o in GOOD if o["file_id"] != "F-OFFER-A"]
    run.append(_o("F-OFFER-A", "surfaced", "theirs", 999_900, "2031-02-03", None))
    report = _score(run, run, run)
    assert any("F-OFFER-A" in x and "neither entered nor surfaced" in x for x in report.problems)


@pytest.mark.parametrize(
    ("bad", "says"),
    [
        (_o("F-ONTAB", "enter", "theirs", 500_000, "2030-12-01"), "ALREADY_ON_TAB"),
        (_o("F-NONE", "enter", "theirs", 100_000, "2031-01-01"), "NOT_EVENT"),
        (_o("F-UNKNOWN", "enter", "theirs", 100_000, "2031-01-01"), "not in the key"),
        (_o("F-DEMAND", "enter", "ours", 80_000_00, "2031-01-01"), "disagrees"),
    ],
)
def test_any_wrong_row_fails(bad: dict, says: str) -> None:
    report = _score(GOOD, [*GOOD, bad], GOOD)
    assert not report.passed and any(says in x and "run r2" in x for x in report.problems)


def test_runs_that_enter_different_rows_fail_even_when_each_is_right() -> None:
    other = [dict(o) for o in GOOD]
    other[2] = _o("F-DEMAND", "enter", "ours", 9_000_000, "2031-01-20", 2)
    report = _score(GOOD, other, GOOD)
    assert not report.passed and "the runs did not enter the same rows" in report.problems


def test_fewer_than_three_runs_is_not_a_proof() -> None:
    assert "2 runs scored; the proof is 3" in _score(GOOD, GOOD).problems


def test_a_key_with_no_real_item_proves_nothing() -> None:
    key = [k for k in _key() if k.verdict != p.REAL]
    assert "the key holds no real missing item: nothing to prove" in p.score(key, [("a", [])] * 3).problems


@pytest.mark.parametrize(
    "item",
    [
        {"file_id": "F1"},
        {"file_id": "F1", "verdict": "REAL"},
        {"file_id": "F1", "verdict": p.REAL, "confidence": 0.9},
        {"file_id": "F1", "verdict": p.REAL, "amount": "15k"},
        {"file_id": "F1", "verdict": p.REAL, "date": "2/3/31"},
        {"file_id": "F1", "verdict": p.REAL, "side": "carrier"},
        {"file_id": "", "verdict": p.REAL},
    ],
)
def test_a_key_item_in_any_unexpected_shape_stops_the_scoring(tmp_path: Path, item: dict) -> None:
    (tmp_path / "k.json").write_text(json.dumps([item]))
    with pytest.raises(p.KeyShapeError):
        p.load_key(tmp_path)


def test_the_key_reads_a_list_or_an_items_object_from_every_file(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text(json.dumps(KEY[:2]))
    (tmp_path / "b.json").write_text(json.dumps({"items": KEY[2:]}))
    assert [k.file_id for k in p.load_key(tmp_path)] == [k["file_id"] for k in KEY]
    with pytest.raises(p.KeyShapeError, match="no key files"):
        p.load_key(tmp_path / "missing")


def _cli(tmp_path: Path, runs: list[list[dict]], ending: str = "delivered") -> subprocess.CompletedProcess[str]:
    (tmp_path / "key").mkdir()
    (tmp_path / "key" / "r2.json").write_text(json.dumps(KEY))
    dirs = []
    for i, run in enumerate(runs):
        d = tmp_path / f"run{i + 1}"
        d.mkdir()
        (d / "outcomes.json").write_text(json.dumps(run))
        (d / "slots.json").write_text(json.dumps([{"files": ["F-OFFER-A"], "ending": ending}]))
        dirs.append(str(d))
    return subprocess.run(  # noqa: S603 - this interpreter and the tracked script, fixed flags
        [sys.executable, str(SCRIPT), str(tmp_path / "key"), *dirs, "--json", str(tmp_path / "report.json")],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_the_command_exits_0_on_a_pass_1_on_a_fail_2_on_an_unreadable_run(tmp_path: Path) -> None:
    done = _cli(tmp_path / "a", [GOOD, GOOD, GOOD])
    assert done.returncode == 0 and done.stdout.startswith("PROOF PASSED")
    assert json.loads((tmp_path / "a" / "report.json").read_text())["passed"] is True
    done = _cli(tmp_path / "b", [GOOD, GOOD[1:], GOOD])
    assert done.returncode == 1 and "PROOF FAILED" in done.stdout
    done = _cli(tmp_path / "c", [GOOD, [{"file_id": "x"}], GOOD])
    assert done.returncode == 2 and done.stdout.startswith("NOT SCORED")
    done = _cli(tmp_path / "d", [GOOD, GOOD, GOOD], ending="cost_limit:per_job_cap")
    assert done.returncode == 1 and "ended cost_limit:per_job_cap, not delivered" in done.stdout


def test_a_slot_that_did_not_reach_delivered_fails_the_proof(tmp_path: Path) -> None:
    (tmp_path / "slots.json").write_text(
        json.dumps(
            [{"files": ["F1"], "ending": "delivered"}, {"files": ["F2", "F3"], "ending": "cost_limit:per_job_cap"}]
        )
    )
    stopped = {"r2": p.load_slots(tmp_path)}
    report = p.score(_key(), [("r1", GOOD), ("r2", GOOD), ("r3", GOOD)], stopped)
    assert report.problems == ["run r2: slot 2 (2 documents) ended cost_limit:per_job_cap, not delivered"]
    (tmp_path / "slots.json").write_text(json.dumps([{"files": "F1"}]))
    with pytest.raises(p.KeyShapeError):
        p.load_slots(tmp_path)


def test_a_run_outcome_with_a_status_the_scorer_does_not_know_stops_it(tmp_path: Path) -> None:
    (tmp_path / "outcomes.json").write_text(json.dumps([{**GOOD[0], "status": "written"}]))
    with pytest.raises(p.KeyShapeError, match="unknown status"):
        p.load_run(tmp_path)


@pytest.fixture(autouse=True)
def _dirs(tmp_path: Path) -> None:
    for d in ("a", "b", "c", "d"):
        (tmp_path / d).mkdir()
