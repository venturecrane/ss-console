"""The live reader of a folder, its launcher and the wrapper both standing in: no agent is run."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from control.ports import STATUSES, Ask, Limit
from control.reasoners import live


@pytest.fixture
def ask(tmp_path: Path) -> Ask:
    folder = tmp_path / "supervisor" / "in"
    folder.mkdir(parents=True)
    (folder / "brief.md").write_text("Read it.", encoding="utf-8")
    return Ask("supervisor", "a" * 64, [], folder, "verdict/2", Limit(2.5, 900, 1), "third")


class Launched:
    def __init__(self) -> None:
        self.runs: list[tuple[list[str], Path]] = []

    def __call__(self, argv: list[str], run: Path) -> None:
        self.runs.append((argv, run))


def end(handle: str, code: int = 0, **result: Any) -> None:
    said = {"type": "result", "is_error": False, "subtype": "success", "total_cost_usd": 0.4, **result}
    (Path(handle) / "said.json").write_text(f"starting\n{json.dumps(said)}\n", encoding="utf-8")
    (Path(handle) / "ended.json").write_text(json.dumps({"code": code}), encoding="utf-8")


def test_start_launches_the_walled_run_and_comes_straight_back(ask: Ask) -> None:
    launched = Launched()
    reader = live.Live({"third": "the-model"}, launched)
    handle = reader.start(ask)
    argv, run = launched.runs[0]
    assert argv == [*live.AGENT, live.READ_ONLY, str(ask.material), str(run / "out"), "2.50", "900", "the-model"]
    task = (run / "task.txt").read_text(encoding="utf-8")
    assert task.startswith("Read it.") and str(ask.material) in task
    assert reader.result(handle) is None


def test_any_later_process_reads_the_answer_and_a_second_run_is_its_own(ask: Ask) -> None:
    reader = live.Live({"third": "m"}, Launched())
    one, two = reader.start(ask), reader.start(ask)
    assert one != two and list((Path(two) / "out").iterdir()) == []
    end(two, result='{"findings": []}')
    later = live.Live({}, Launched())
    got = later.result(two)
    assert got is not None and later.result(one) is None
    assert (got.ask_id, got.status, got.answers, got.spent_usd) == (ask.ask_id, "answered", [{"findings": []}], 0.4)


@pytest.mark.parametrize(
    ("code", "result", "status", "spent"),
    [
        (0, {"result": '```json\n{"a": 1}\n```'}, "answered", 0.4),
        (0, {"result": 'Here it is: {"a": 1}'}, "malformed", 0.4),
        (0, {"result": "[1]"}, "malformed", 0.4),
        (0, {"result": "{}"}, "malformed", 0.4),
        (1, {"subtype": "error_max_budget_usd", "is_error": True}, "over_limit", 0.4),
        (124, {}, "over_limit", 0.4),
        (137, {"total_cost_usd": None}, "over_limit", 2.5),
        (0, {"is_error": True}, "unreached", 0.4),
        (4, {}, "unreached", 0.4),
        (2, {}, "unreached", 0.0),
        (live.NOT_STARTED, {}, "unreached", 0.0),
    ],
)
def test_how_a_run_ended_is_one_of_the_four(
    ask: Ask, code: int, result: dict[str, Any], status: str, spent: float
) -> None:
    reader = live.Live({"third": "m"}, Launched())
    handle = reader.start(ask)
    end(handle, code, **result)
    got = reader.result(handle)
    assert got is not None and status in STATUSES and (got.status, got.spent_usd) == (status, spent)


def test_a_run_that_said_nothing_is_charged_all_it_was_given(ask: Ask) -> None:
    reader = live.Live({"third": "m"}, Launched())
    handle = reader.start(ask)
    (Path(handle) / "ended.json").write_text('{"code": 0}', encoding="utf-8")
    got = reader.result(handle)
    assert got is not None and (got.status, got.spent_usd) == ("unreached", 2.5)


def test_what_is_no_folder_and_a_handle_never_given_are_refused(ask: Ask, tmp_path: Path) -> None:
    reader = live.Live({"third": "m"}, Launched())
    with pytest.raises(ValueError):
        reader.start(Ask("checker", "b", [], [], "items/1", Limit(1, 1, 1), "third"))
    with pytest.raises(ValueError):
        reader.result(str(tmp_path))


@pytest.mark.parametrize(("argv", "code"), [([sys.executable, "-c", "print(input()); raise SystemExit(3)"], 3), (["/no/such/program"], live.NOT_STARTED)])  # fmt: skip
def test_the_attendant_keeps_what_was_said_and_how_it_ended(
    ask: Ask, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str], code: int
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    run = Path(live.Live({"third": "m"}, Launched()).start(ask))
    live.attend(run, argv)
    assert json.loads((run / "ended.json").read_text(encoding="utf-8")) == {"code": code}
    assert (run / "said.json").read_text(encoding="utf-8").strip() == ("Read it." if code == 3 else "")


def test_in_a_rehearsal_no_run_is_started_and_none_already_told_is_attended(
    ask: Ask, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from control.reasoners import REHEARSAL_ENV, InRehearsal

    launched = Launched()
    run = Path(live.Live({"third": "m"}, launched).start(ask))
    monkeypatch.setenv(REHEARSAL_ENV, str(tmp_path))
    with pytest.raises(InRehearsal):
        live.Live({"third": "m"}, launched).start(ask)
    ran = tmp_path / "ran"
    with pytest.raises(InRehearsal):
        live.attend(run, [sys.executable, "-c", f"open({str(ran)!r}, 'w')"])
    assert len(launched.runs) == 1 and not ran.exists()
