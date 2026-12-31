"""Programs the firm's settings declare that can do part of a request's work. This code knows none of them.

Each is an entry of ``eight.ready_made`` in workspaces.json:

  name, describe    what the Lead reads to choose it. A Word file it makes lies in <name>/<run>/filed/ (changes.py)
  start             the program, a list of words, run in ``operator/`` on its own until it ends: exit 0, it did its work
  status            optional: a command that says where it stands. It is asked only when nothing is running
  accept            optional: a command that judges what is about to be saved, asked on EVERY save and reply, whatever
                    the request is. On its stdin, as JSON: row (the request as the seat gives it), result (the
                    Worker's) and files (path name file_id base; base: the client's copy, "" for a new file). Exit 0:
                    passed, its last line, if any, a JSON object the reply's record takes as it is. 1: the Worker is to
                    fix what it printed. 3: it is SMD's, for what it printed. Anything else, and an exit 1 or 3 with
                    nothing printed, is no judgment: it is asked again later, and never passes
  share_of_limit    the part of what is left of the request's cost limit that one run is given,
                    and never more than cost.py ``beside``
  work_waits        true when the work needs what it makes: the next agent is not started while it goes on
  limit_usd, limit_for, limit_not_for    optional: cost.py ``limit``
  work_kind         the kind of work (contracts/work-kinds.yaml) it does, for the report of what a request cost
  routine           the kind of scheduled run it is for: the Coordinator alone starts it, never an agent, and no request
                    pays for it. Its ``status`` prints one word, the seat's: queued, running, delivered or failed

Beside them ``eight.report`` is one command, :func:`report`. In a command {python} {repo} {seat_app} {home_root} {row}
are filled in, and the word {words} becomes what the agent gave after ``start``. A started program finds "<row> <run>" in OPS_SIDE_RUN, its money in worker-runs/<run>.given, and
writes what it spent to worker-runs/<run>.json as {"total_cost_usd": n}. One that does not is counted at all it had.
An entry that is wrong or half written fails tests/plumbing/test_settings.py, before it can reach a firm.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from document_deliverables.plumbing import cost
from document_deliverables.plumbing.thread import whole

FOLDER, LOCK = "ready", "ready/lock"
TRIES, ASK_S = 3, 900.0
GOING, OVER = ("queued", "running"), ("delivered", "failed")  # what a routine's ``status`` may print
#: The other paid run a lead's side runs share their half with (prepare_reads.py ``BESIDE``): its check's own read.
CHECKED = "verify"
RUN = '"$@"; echo $? > "$0"'  # the program, and its exit written down after it: nothing of ours stays to wait for it


def declared(settings: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(e["name"]): e for e in settings.get("ready_made") or []}


def ready(home: Path, rest: list[str], settings: dict[str, Any], say: Callable[[str], None]) -> bool:
    """The agents' ``ready`` verb: no words, the runs there are; else ``<name> start [words]`` or ``<name> status``."""
    runs = {name: e for name, e in declared(settings).items() if "routine" not in e}
    if not runs:
        say("There is no ready-made run for this client: the work is yours to do.")
        return not rest
    if not rest:
        for name, e in runs.items():
            say(f"{name}: {e['describe']}")
        say(f"`ready {home.name} <name> start` starts one, `ready {home.name} <name> status` says where it stands.")
        return True
    if rest[0] not in runs or rest[1:2] not in (["start"], ["status"]) or (rest[1] == "status" and rest[2:]):
        say(f"Give one of these names, then `start` or `status`: {', '.join(runs)}.")
        return False
    entry = runs[rest[0]]
    ok, line = _start(home, entry, rest[2:], settings) if rest[1] == "start" else _stands(home, entry, settings)
    say(line)
    return ok


@contextlib.contextmanager
def _hold(home: Path) -> Iterator[int | None]:
    """The request's one place for a run, or None when it is taken. The program holds it on, through its own copy of
    this handle, until it is gone: no process id to be reused, and nothing to clear after a kill."""
    (home / FOLDER).mkdir(parents=True, exist_ok=True)
    with (home / LOCK).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield None
        else:
            yield lock.fileno()


def running(home: Path) -> bool:
    if not (home / LOCK).exists():
        return False
    with _hold(home) as lock:
        return lock is None


def awaited(home: Path, settings: dict[str, Any]) -> bool:
    """Whether the next agent must wait: a run is going whose entry says the work needs what it makes, or is no longer there."""
    return running(home) and declared(settings).get(_begun(home)[-1]["name"], {}).get("work_waits", True) is True


def _begun(home: Path) -> list[dict[str, Any]]:
    """Every run started on the request, oldest first, each with its ``run`` and whether it ``worked`` (None: it was
    cut short, or is still going)."""
    out = []
    for path in (home / FOLDER).glob("*.run"):
        end = path.with_suffix(".end")
        code = end.read_text(encoding="utf-8").strip() if end.is_file() else ""
        kept = json.loads(path.read_text(encoding="utf-8"))
        out.append({**kept, "run": path.stem, "worked": code == "0" if code else None})
    return sorted(out, key=lambda r: r["at"])


def _start(home: Path, entry: dict[str, Any], words: list[str], settings: dict[str, Any]) -> tuple[bool, str]:
    name = str(entry["name"])
    with _hold(home) as lock:
        if lock is None:
            return False, f"{_GOING} Only one goes at a time, so nothing was started now."
        mine = [r for r in _begun(home) if (r["name"], r["words"]) == (name, words)]
        if mine and mine[-1]["worked"]:
            return True, f"{name} has done this already. {_said(home, entry, mine[-1], settings)}"
        if mine:  # its own program is asked first: that closes off a run which was killed, so this one goes on from it
            last = _said(home, entry, mine[-1], settings)
            if len(mine) >= TRIES:
                return False, f"{name} did not finish in {TRIES} tries: do without it. {last}"
        most = cost.beside(home, [*declared(settings), CHECKED])
        if (money := cost.reserve(home, name, float(entry["share_of_limit"]), most=most)) is None:
            return False, f"{name} was not started: the request has reached its cost limit. Do without it."
        _launch(home, entry, money.result.stem, words, lock, settings)
        return True, f"{name} has started. {_GOING}"


def _launch(home: Path, entry: dict[str, Any], name: str, words: list[str], lock: int, settings: dict[str, Any],
            errors: int = subprocess.DEVNULL) -> None:  # fmt: skip
    run = home / FOLDER / name
    whole(run.with_suffix(".run"), json.dumps({"name": str(entry["name"]), "words": words, "at": time.time()}))
    cmd = ["/bin/sh", "-c", RUN, str(run.with_suffix(".end")), *_filled(entry["start"], home, settings, words)]
    with run.with_suffix(".out").open("w", encoding="utf-8") as out:
        at = _there(settings, OPS_SIDE_RUN=f"{home.name} {name}")
        subprocess.Popen(cmd, **at, stdin=subprocess.DEVNULL, stdout=out, stderr=errors,  # noqa: S603 - the settings' own command; the agent's words go to it as arguments, never into the shell's text
                         pass_fds=(lock,), start_new_session=True)  # fmt: skip


def start_routine(home: Path, name: str, settings: dict[str, Any]) -> bool:
    """The routine's program started; False when one is alive. What it says, errors too, is kept in its ``.out``."""
    with _hold(home) as lock:
        if lock is not None:
            run = f"{name}-{len(_begun(home)) + 1}"
            _launch(home, declared(settings)[name], run, [], lock, settings, errors=subprocess.STDOUT)
        return lock is not None


def report(repo: Path, seat_app: str, home: Path) -> None:
    """The firm's ``eight.report`` started on its own: the seat is told what each request cost. Nothing waits for it, and
    whatever keeps it from starting is written in the log and stops nothing: the next one tells what this one did not."""
    try:
        settings = cost.settings(repo, seat_app)
        if "report" in settings:
            cmd = _filled(settings["report"], home / "workrunner" / "all", settings)
            with (home / "logs" / "monitor.log").open("a", encoding="utf-8") as log:
                subprocess.Popen(cmd, **_there(settings),  # noqa: S603 - the settings' own command, no shell
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - no request may stop or wait for what it cost to be told
        print(f"EIGHT report not started: {type(exc).__name__}")


def standing(home: Path, name: str, settings: dict[str, Any]) -> str:
    """The word of the routine's ``status``, or the code of a seat that could not be asked."""
    got = _ask(declared(settings)[name]["status"], home, settings)
    said = got.stdout.strip()
    return said if got.returncode == 0 and said in GOING + OVER else "seat_error_routine_status"


_GOING = "A run is going, on its own: ask `status` every few minutes, and wait for it where the work needs it."


def _stands(home: Path, entry: dict[str, Any], settings: dict[str, Any]) -> tuple[bool, str]:
    mine = [r for r in _begun(home) if r["name"] == entry["name"]]
    if not mine:
        return True, f"{entry['name']} has not been started on this request."
    if running(home) and _begun(home)[-1]["name"] == entry["name"]:
        return True, _GOING
    last = mine[-1]
    how = "has finished" if last["worked"] else "ended without finishing: start it again, or do without it"
    return bool(last["worked"]), f"{entry['name']} {how}. {_said(home, entry, last, settings)}"


def _said(home: Path, entry: dict[str, Any], run: dict[str, Any], settings: dict[str, Any]) -> str:
    """The program's own last line: what it made and where, or why not. The lines above it are for others."""
    if "status" in entry:
        text = _ask(entry["status"], home, settings).stdout
    else:
        out = home / FOLDER / f"{run['run']}.out"
        text = out.read_text(encoding="utf-8", errors="replace") if out.is_file() else ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return f"It says: {lines[-1]}" if lines else "It left no word."


class Refused(Exception):
    """An ``accept`` did not pass the work. ``fix``: the Worker can put it right; else it is SMD's. ``lines``: what it
    printed. None of either: it gave no judgment."""

    def __init__(self, name: str, lines: list[str], fix: bool = False) -> None:
        super().__init__(name)
        self.name, self.lines, self.fix = name, lines, fix


def accept(home: Path, raw: dict[str, Any], result: dict[str, Any], files: list[dict[str, Any]],
           settings: dict[str, Any]) -> dict[str, Any]:  # fmt: skip
    """What every ``accept`` declared adds to the reply's record, once all have passed the work; else :class:`Refused`."""
    out: dict[str, Any] = {}
    for name, entry in declared(settings).items():
        if "accept" not in entry:
            continue
        got = _ask(entry["accept"], home, settings, json.dumps({"row": raw, "result": result, "files": files}))
        lines = [line.strip() for line in got.stdout.splitlines() if line.strip()]
        try:
            added = json.loads(lines[-1]) if lines and got.returncode == 0 else {}
        except ValueError:
            added = None
        if got.returncode != 0 or not isinstance(added, dict):
            judged = lines if got.returncode in (1, 3) else []
            raise Refused(name, judged, fix=got.returncode == 1)
        out |= added
    return out


def _there(settings: dict[str, Any], **more: str) -> dict[str, Any]:
    at = Path(settings["repo"]) / "operator"
    return {"cwd": at, "env": {**os.environ, "PYTHONPATH": f"{at}:{at / 'runners' / 'tasks'}", **more}}


def _filled(cmd: list[str], home: Path, settings: dict[str, Any], words: list[str] | None = None) -> list[str]:
    known = {"python": sys.executable, "repo": settings["repo"], "seat_app": settings["seat_app"], "row": home.name}
    known["home_root"] = str(home.parent)
    out: list[str] = []
    for word in cmd:
        out += (words or []) if word == "{words}" else [re.sub(r"\{(\w+)\}", lambda m: str(known[m[1]]), word)]
    return out


def _ask(cmd: list[str], home: Path, settings: dict[str, Any], given: str = "") -> subprocess.CompletedProcess[str]:
    """A command run to its end. One that cannot be, or takes too long, answers with an exit no command here uses."""
    argv = _filled(cmd, home, settings)
    try:
        return subprocess.run(argv, **_there(settings), input=given, capture_output=True,  # noqa: S603 - the settings' own command, no shell
                              text=True, errors="replace", timeout=ASK_S, check=False)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(argv, -1, "", "")
