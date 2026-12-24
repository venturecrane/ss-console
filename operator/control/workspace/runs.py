"""A program started and left, so that no tick waits for one: a run of the Lead's, or a check. Any later process can ask
how it ended.

    <run>/words.txt    what it is told on its standard input
    <run>/pid.json     its attendant, by number and start time: a number alone may be another program's by now
    <run>/said.json    what it printed
    <run>/ended.json   its exit code, written last

The attendant (``python -m control.workspace.runs``) keeps the program inside its time and says how it ended. A run
with neither an ending nor a live attendant is ``lost``: the machine went down under it.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from control.reasoners import refuse_in_rehearsal
from workrunner_adapters.seat_home import write_whole

OPERATOR = Path(__file__).resolve().parents[2]
NOT_STARTED, OUT_OF_TIME = 127, 124


@dataclass(frozen=True)
class Ended:
    usd: float = 0.0  # what its whole session has cost so far
    lost: bool = False  # it did not come to its own end


class Leads(Protocol):
    def start(self, run: Path, words: str, session: str, usd: float, wall_s: float) -> None:
        """Start one run of the Lead's and come straight back. ``session`` is its own memory from run to run,
        made by the first."""
        ...

    def ended(self, run: Path) -> Ended | None:
        """None while it runs."""
        ...


class Checks(Protocol):
    def start(self, run: Path, home: Path, attempt: str, wall_s: float) -> None: ...

    def ended(self, run: Path) -> Ended | None: ...


# -- one run ---------------------------------------------------------------------------------------------------


def _born(pid: int) -> str:
    """When a live process started; empty when there is none."""
    got = subprocess.run(  # noqa: S603 - a fixed argv and a number of our own, no shell
        ["/bin/ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, check=False
    )
    return " ".join(got.stdout.split())


def start(run: Path, argv: Sequence[str], words: str, cwd: Path, wall_s: float, env: Mapping[str, str]) -> None:
    run.mkdir(parents=True, exist_ok=True)
    for old in ("ended.json", "pid.json"):
        (run / old).unlink(missing_ok=True)
    write_whole(run / "words.txt", words)
    path = os.pathsep.join([str(OPERATOR), *filter(None, [env.get("PYTHONPATH")])])
    child = subprocess.Popen(  # noqa: S603 - this module by name and the caller's fixed argv, no shell
        [sys.executable, "-m", "control.workspace.runs", str(run), str(wall_s), *argv],
        cwd=cwd, env={**env, "PYTHONPATH": path}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True,
    )  # fmt: skip
    write_whole(run / "pid.json", json.dumps({"pid": child.pid, "born": _born(child.pid)}))


def ended(run: Path) -> int | None:
    """Its exit code; None while it runs; -1 when it is gone without one."""
    code = _code(run)
    if code is not None:
        return code
    try:
        who = json.loads((run / "pid.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return -1
    if who["born"] and _born(int(who["pid"])) == who["born"]:
        return None
    code = _code(run)  # it may have ended between the two looks
    return -1 if code is None else code


def _code(run: Path) -> int | None:
    path = run / "ended.json"
    return int(json.loads(path.read_text(encoding="utf-8"))["code"]) if path.is_file() else None


def attend(run: Path, wall_s: float, argv: Sequence[str]) -> None:
    """Run it to its end or its time's, and say which. What it prints on its error output is not kept: it may hold a
    client's words."""
    from workrunner_adapters.stock_reader_launch import busy

    with busy(Path.home()), open(run / "words.txt", "rb") as words, open(run / "said.json", "wb") as said:
        try:
            child = subprocess.Popen(  # noqa: S603 - the argv start() was given, no shell
                list(argv), stdin=words, stdout=said, stderr=subprocess.DEVNULL, start_new_session=True
            )
        except OSError:
            code = NOT_STARTED
        else:
            try:
                code = child.wait(wall_s)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)  # with all it started
                child.wait()
                code = OUT_OF_TIME
    write_whole(run / "ended.json", json.dumps({"code": abs(code)}))


# -- the two programs ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LiveLeads:
    """The Lead as Claude Code itself, on the business's own key."""

    claude: str
    model: str
    settings: Path
    cwd: Path  # a session is looked up by the folder it ran in
    env: Mapping[str, str]

    def start(self, run: Path, words: str, session: str, usd: float, wall_s: float) -> None:
        from workrunner_adapters import lead_spend

        refuse_in_rehearsal()
        known = lead_spend.transcripts(lead_spend.projects_dir(), session)
        argv = [self.claude, "-p", "--resume" if known else "--session-id", session, "--model", self.model,
                "--settings", str(self.settings), "--max-budget-usd", f"{usd:.2f}", "--permission-mode", "auto",
                "--output-format", "json"]  # fmt: skip
        run.mkdir(parents=True, exist_ok=True)
        write_whole(run / "given.json", json.dumps({"usd": usd, "session": session}))
        start(run, argv, words, self.cwd, wall_s, self.env)

    def ended(self, run: Path) -> Ended | None:
        code = ended(run)
        if code is None:
            return None
        return Ended(0.0 if code == NOT_STARTED else self._spent(run), lost=code != 0)

    @staticmethod
    def _spent(run: Path) -> float:
        """By the session's own record, its helpers' use included; else what the run printed, which is the whole
        session's too; else all it was given."""
        from workrunner_adapters import lead_spend
        from workrunner_adapters.stock_reader_launch import result_of

        given = json.loads((run / "given.json").read_text(encoding="utf-8"))
        got = lead_spend.spent(lead_spend.projects_dir(), given["session"], "")
        if got is None and (said := run / "said.json").is_file():
            got = (result_of(said.read_text(encoding="utf-8", errors="replace")) or {}).get("total_cost_usd")
        return float(got) if isinstance(got, int | float) else float(given["usd"])


@dataclass(frozen=True)
class LiveChecks:
    env: Mapping[str, str]

    def start(self, run: Path, home: Path, attempt: str, wall_s: float) -> None:
        argv = [sys.executable, "-m", "control.workspace.check", str(home), attempt]
        start(run, argv, "", OPERATOR, wall_s, self.env)

    def ended(self, run: Path) -> Ended | None:
        code = ended(run)
        return None if code is None else Ended(lost=code != 0)


if __name__ == "__main__":
    attend(Path(sys.argv[1]), float(sys.argv[2]), sys.argv[3:])

__all__ = ["Checks", "Ended", "Leads", "LiveChecks", "LiveLeads", "attend", "ended", "start"]
