"""Programs the firm's settings declare that can do part of a request's work. This code knows none of them.

Each is an entry of ``eight.ready_made`` in workspaces.json:

  name, describe    what the Lead reads to choose it
  start             the program, a list of words, run in ``operator/`` on its own until it ends: exit 0, it did its work
  status            optional: a command that says where it stands. It is asked only when nothing is running
  accept            optional: a command asked about every piece of finished work before it is saved (:func:`accept`)
  record            optional: the name in the seat's delivery record for what ``accept`` answers
  record_for        with ``record``, always: which requests the seat needs that on, {field: [values]} as cost.py
                    ``is_named`` reads it. A request it names is not saved without it
  share_of_limit    the part of what is left of the request's cost limit that one run is given
  work_waits        true when the work needs what it makes: the next agent is not started while it goes on
  limit_usd, limit_for, limit_not_for    optional: cost.py ``limit``

In a command {python} {repo} {seat_app} {home_root} {row} are filled in, and the word {words} becomes what the agent
gave after ``start``. A started program finds "<row> <run>" in OPS_SIDE_RUN, its money in worker-runs/<run>.given, and
writes what it spent to worker-runs/<run>.json as {"total_cost_usd": n}. One that does not is counted at all it had.
An entry that is wrong or half written fails tests/plumbing/test_settings.py, before it can reach a firm.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from eight.plumbing import Row, cost, files, save, since
from eight.plumbing.thread import whole

FOLDER, LOCK, PASSED, BROKE = "ready", "ready/lock", "ready/passed.json", "ready/broke.txt"
TRIES, ASK_S = 3, 900.0
#: accept's exits: 1, the Worker can put it right; 3, nobody here can. Each with its plain lines on stdout.
MENDABLE, FINAL = 1, 3
#: The program, and its exit written down after it: nothing of ours stays behind to wait for it.
RUN = '"$@"; echo $? > "$0"'


class Finding(NamedTuple):
    name: str  # the run's
    line: str
    fixable: bool


class Unanswered(Exception):
    """An accept command that broke or said nothing: the work was not judged, so it is not saved."""


def declared(settings: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(e["name"]): e for e in settings.get("ready_made") or []}


def ready(home: Path, rest: list[str], settings: dict[str, Any], say: Callable[[str], None]) -> bool:
    """The agents' ``ready`` verb: no words, the runs there are; else ``<name> start [words]`` or ``<name> status``."""
    runs = declared(settings)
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


# -- one at a time -----------------------------------------------------------------------------------------------------


def _hold(home: Path) -> int | None:
    """The request's one place for a run, or None when it is taken. The program holds it on, through its own copy of
    this handle, until it is gone: no process id to be reused, and nothing to clear after a kill."""
    (home / FOLDER).mkdir(parents=True, exist_ok=True)
    lock = os.open(home / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(lock)
        return None
    return lock


def running(home: Path) -> bool:
    if (home / LOCK).exists() and (lock := _hold(home)) is not None:
        os.close(lock)
        return False
    return (home / LOCK).exists()


def awaited(home: Path, settings: dict[str, Any]) -> bool:
    """Whether the next agent must wait: a run is going whose entry says the work needs what it makes."""
    return running(home) and declared(settings)[_begun(home)[-1]["name"]]["work_waits"] is True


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
    if (lock := _hold(home)) is None:
        return False, f"{_GOING} Only one goes at a time, so nothing was started now."
    try:
        mine = [r for r in _begun(home) if (r["name"], r["words"]) == (name, words)]
        if mine and mine[-1]["worked"]:
            return True, f"{name} has done this already. {_said(home, entry, mine[-1], settings)}"
        if mine:  # its own program is asked first: that closes off a run which was killed, so this one goes on from it
            last = _said(home, entry, mine[-1], settings)
            if len(mine) >= TRIES:
                return False, f"{name} did not finish in {TRIES} tries: do without it. {last}"
        if (money := cost.reserve(home, name, float(entry["share_of_limit"]))) is None:
            return False, f"{name} was not started: the request has reached its cost limit. Do without it."
        run = home / FOLDER / money.result.stem
        whole(run.with_suffix(".run"), json.dumps({"name": name, "words": words, "at": time.time()}))
        env = _env(settings) | {"OPS_SIDE_RUN": f"{home.name} {run.name}"}
        cmd = ["/bin/sh", "-c", RUN, str(run.with_suffix(".end")), *_filled(entry["start"], home, settings, words)]
        with run.with_suffix(".out").open("w", encoding="utf-8") as out:
            subprocess.Popen(cmd, cwd=_at(settings), env=env, stdin=subprocess.DEVNULL, stdout=out,  # noqa: S603 - the settings' own command; the agent's words go to it as arguments, never into the shell's text
                             stderr=subprocess.DEVNULL, pass_fds=(lock,), start_new_session=True)  # fmt: skip
        return True, f"{name} has started. {_GOING}"
    finally:
        os.close(lock)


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
    """The program's own last line: what it made and where, or why not. Only the last: what it says above that is meant
    for whoever ran it before, and may promise what nobody here does."""
    if "status" in entry:
        text = _ask(entry["status"], home, settings).stdout
    else:
        out = home / FOLDER / f"{run['run']}.out"
        text = out.read_text(encoding="utf-8", errors="replace") if out.is_file() else ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return f"It says: {lines[-1]}" if lines else "It left no word."


# -- the settings' commands --------------------------------------------------------------------------------------------


def _at(settings: dict[str, Any]) -> Path:
    return Path(settings["repo"]) / "operator"


def _env(settings: dict[str, Any]) -> dict[str, str]:
    at = _at(settings)
    ours = {k: v for k, v in os.environ.items() if k != since.STEP}  # a run is no Lead: it reads nothing for one
    return {**ours, "PYTHONPATH": f"{at}:{at / 'runners' / 'jobs'}"}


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
        return subprocess.run(argv, cwd=_at(settings), env=_env(settings), input=given, capture_output=True,  # noqa: S603 - the settings' own command, no shell
                              text=True, errors="replace", timeout=ASK_S, check=False)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(argv, -1, "", "")


# -- what a run has to say about the finished work ---------------------------------------------------------------------


def accept(
    home: Path, row: Row, result: dict[str, Any], made: list[dict[str, Any]], settings: dict[str, Any]
) -> list[Finding]:
    """Every declared ``accept`` asked about the work, whether or not its run was used: work made without the run that
    should have made it is the very thing one of them is there to stop. Any finding refuses the save. ``made``: the
    files handed back, as the Worker listed them. Raises :class:`Unanswered`.

    The command is given one JSON object on stdin: row, result and files (path, name,
    file_id, base: the copy of the file it revises). It exits 0, having printed nothing or one JSON object for
    the delivery record; or 1 or 3, having said in plain lines what is wrong."""
    if save.began(home):  # what the client has is not judged again, and what was said of it stays for the record
        return []
    (home / PASSED).unlink(missing_ok=True)
    listed = []
    for f in made:
        fid = str(f.get("file_id") or "")
        base, path = files.fetched(home, fid), str(f.get("path") or "")
        name = str(f.get("name") or (base.name.removeprefix(f"{fid} ") if base else Path(path).name))
        listed.append({"path": path, "name": name, "file_id": fid, "base": str(base or "")})
    given = json.dumps({"row": row.raw, "result": result, "files": listed})
    found: list[Finding] = []
    record: dict[str, Any] = {}
    for name, entry in declared(settings).items():
        if "accept" not in entry:
            continue
        got = _ask(entry["accept"], home, settings, given)
        lines = [line.strip() for line in got.stdout.splitlines() if line.strip()]
        if got.returncode in (MENDABLE, FINAL) and lines:  # with no line it crashed: Python's own exit is 1 too
            found += [Finding(name, line, got.returncode == MENDABLE) for line in lines]
        elif got.returncode != 0:
            whole(home / BROKE, got.stderr)  # here alone: it may hold the client's words
            raise Unanswered(name)
        elif lines and "record" in entry:
            record[entry["record"]] = json.loads(lines[-1])
    if not found:
        save.keep(home / PASSED, record)
    return found


def for_the_record(home: Path) -> dict[str, Any] | None:
    """What the accepted work adds to the seat's delivery record, passed on unread; None when no work was accepted. Kept
    on disk, so a finish that goes on after a death sends the same and does not judge again what is already saved."""
    return save.load(home / PASSED) if (home / PASSED).exists() else None
