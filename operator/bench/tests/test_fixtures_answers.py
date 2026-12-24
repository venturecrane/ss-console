"""Every invented case passes on the real control, on answers saved under the ids its asks have now."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from bench.case import read_json
from bench.run import How, run_case
from bench.tests import fixture_answers as fx

ALL = [pytest.param(f, id=f.name) for f in fx.cases()]
FOLLOW_UP = fx.FIXTURES / "follow-up-while-a-job-runs"


def _drift(folder: Path) -> str:
    """What no longer fits between the case's saved answers and what the control asks, or nothing."""
    try:
        now = fx.answered(folder)["stub"]["verdicts"]
    except fx.Unfit as exc:
        return str(exc)
    held = read_json(folder / "case.json")["stub"]["verdicts"]
    moved = sorted({v["step"] for v, w in zip(held, now, strict=True) if v["ask_id"] != w["ask_id"]})
    if not moved:
        return ""
    return (
        f"{folder.name}: the ask of step {', '.join(moved)} has changed, so its saved answers are no longer found. If "
        f"that was meant, run: python -m {fx.__name__}"
    )


@pytest.mark.parametrize("folder", ALL)
def test_the_saved_answers_are_the_ones_asked_for(folder: Path) -> None:
    assert not (why := _drift(folder)), why


@pytest.mark.parametrize("folder", ALL)
def test_the_control_does_what_the_case_expects(folder: Path) -> None:
    assert run_case(fx.loaded(folder), How()) == ("pass", "")


def _copy(tmp_path: Path, change: str) -> Path:
    folder = tmp_path / FOLLOW_UP.name
    shutil.copytree(FOLLOW_UP, folder)
    path = folder / ("mail.json" if change == "an email" else "case.json")
    raw = json.loads(path.read_text())
    if change == "an email":
        raw["request"]["text"] += " Keep it short."
    elif change == "one more":
        raw["stub"]["verdicts"].append({**raw["stub"]["verdicts"][-1], "step": "operator"})
    else:
        raw["stub"]["verdicts"].pop()
    path.write_text(json.dumps(raw))
    return folder


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ("an email", "has changed, so its saved answers are no longer found"),
        ("one more", "the control never asked for operator"),
        ("one less", "once more than the case has answers for"),
    ],
)
def test_a_case_that_no_longer_fits_says_how(tmp_path: Path, change: str, said: str) -> None:
    assert said in _drift(_copy(tmp_path, change))
