"""The live Reasoner for a step that reads a folder: one walled agent run (ops-machine/bin/workrunner-agent), started
and left, its answer read from what it wrote.

The folder is ``Ask.material``; its ``brief.md`` is the whole instruction. The run gets a copy of the folder, reads it
and answers in its last message with one JSON object. It writes no file, so what it said is the run's own printed
result, which the attendant keeps as ``said.json``.

A handle is the run's own folder, beside the one it reads, so any later process can ask for the result:

    out/<ask>-<n>/   task.txt   what the run is told
                     limit.json what it may spend
                     out/       the wrapper's own out folder: empty, since the run writes nothing
                     said.json  what it printed
                     ended.json its exit code, written last: until then the run is under way

A run whose attendant died never ends here; control/asking.py gives such an ask up past its wall.

An ask that is not a folder is refused: the tool-less reads of the Checklist have a reader of their own.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from control.ports import Answered, Ask
from control.reasoners import refuse_in_rehearsal

OPERATOR = Path(__file__).resolve().parents[2]
AGENT = ("sudo", "-n", "/opt/ops/bin/workrunner-agent")
#: The wall's reading mode: its own settings and Read, Glob and Grep alone. A wrapper that does not know it refuses
#: the run (exit 2), so a reader never runs with a writer's tools.
READ_ONLY = "--read-only"
#: What the wrapper ends with when it refused before the agent began: nothing was spent.
REFUSED = (2, 3, 5)
#: The wall clock killed it.
KILLED = (124, 137)
#: How a run that met a bound of its own names it.
BOUNDS = ("error_max_budget_usd", "error_max_turns")
NOT_STARTED = 127

_WORDS = "\n\nThe folder is {folder}. Your last message is the one JSON object and nothing else.\n"

Launch = Callable[[list[str], Path], None]


def command(ask: Ask, folder: Path, out: Path, model: str) -> list[str]:
    """On the business's own key the wrapper takes a dollar budget (its ``--accounts`` says so)."""
    return [*AGENT, READ_ONLY, str(folder), str(out), f"{ask.limit.usd:.2f}", str(int(ask.limit.wall_s)), model]


def detached(argv: list[str], run: Path) -> None:
    """Start the attendant in a session of its own and come straight back."""
    subprocess.Popen(  # noqa: S603 - this module by name and the wrapper's fixed argv, no shell
        [sys.executable, "-m", "control.reasoners.live", str(run), *argv],
        cwd=OPERATOR, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )  # fmt: skip


def attend(run: Path, argv: list[str]) -> None:
    """Run it to its end and say how it ended. Its errors are not kept: they may hold a client's words."""
    from workrunner_adapters.accounts import KEEP
    from workrunner_adapters.stock_reader_launch import busy

    refuse_in_rehearsal()
    env = {k: v for k, v in os.environ.items() if k in KEEP}
    with busy(Path.home()), open(run / "task.txt", "rb") as task, open(run / "said.json", "wb") as said:
        try:
            ran = subprocess.run(  # noqa: S603 - the wrapper's fixed argv from start(), no shell
                argv, stdin=task, stdout=said, stderr=subprocess.DEVNULL, env=env, check=False
            )
            code = ran.returncode
        except OSError:
            code = NOT_STARTED
    part = run / "ended.json.part"
    part.write_text(json.dumps({"code": code}), encoding="utf-8")
    part.replace(run / "ended.json")


def _object(text: str) -> dict[str, Any] | None:
    """The message as one JSON object, a code fence round it allowed."""
    fenced = re.fullmatch(r"\s*```(?:json)?\s*\n(.*)\n```\s*", text, re.S)
    try:
        got = json.loads(fenced[1] if fenced else text)
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


class Live:
    def __init__(self, models: Mapping[str, str], launch: Launch = detached) -> None:
        self._models, self._launch = models, launch

    def start(self, ask: Ask) -> str:
        if not isinstance(ask.material, Path):
            raise ValueError("this reader reads a folder")
        refuse_in_rehearsal()
        folder = ask.material
        beside = folder.parent / "out"
        beside.mkdir(parents=True, exist_ok=True)
        n = 1 + sum(1 for _ in beside.glob(f"{ask.ask_id[:24]}-*"))
        run = beside / f"{ask.ask_id[:24]}-{n}"
        (run / "out").mkdir(parents=True)
        brief = (folder / "brief.md").read_text(encoding="utf-8")
        (run / "task.txt").write_text(brief + _WORDS.format(folder=folder), encoding="utf-8")
        (run / "limit.json").write_text(json.dumps({"ask_id": ask.ask_id, "usd": ask.limit.usd}), encoding="utf-8")
        self._launch(command(ask, folder, run / "out", self._models[ask.model_key]), run)
        return str(run)

    def result(self, handle: str) -> Answered | None:
        run = Path(handle)
        if not (run / "limit.json").is_file():
            raise ValueError("no such handle")
        if not (run / "ended.json").is_file():
            return None
        limit = json.loads((run / "limit.json").read_text(encoding="utf-8"))
        code = json.loads((run / "ended.json").read_text(encoding="utf-8"))["code"]
        return _answered(limit["ask_id"], limit["usd"], code, run / "said.json")


def _answered(ask_id: str, given: float, code: int, said: Path) -> Answered:
    from workrunner_adapters.stock_reader_launch import result_of

    if code in (*REFUSED, NOT_STARTED):
        return Answered(ask_id, "unreached", [], 0.0)
    got = result_of(said.read_text(encoding="utf-8", errors="replace") if said.is_file() else "") or {}
    cost = got.get("total_cost_usd")
    spent = float(cost) if isinstance(cost, int | float) else given  # not said: as much as it was given
    if code in KILLED or got.get("subtype") in BOUNDS:
        return Answered(ask_id, "over_limit", [], spent)
    if code != 0 or not got or got.get("is_error"):
        return Answered(ask_id, "unreached", [], spent)
    answer = _object(str(got.get("result") or ""))
    return Answered(ask_id, "answered", [answer], spent) if answer else Answered(ask_id, "malformed", [], spent)


__all__ = ["READ_ONLY", "Launch", "Live", "attend", "command", "detached"]


if __name__ == "__main__":
    attend(Path(sys.argv[1]), sys.argv[2:])
