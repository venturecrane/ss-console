"""The calendar reader (``tasks.litigation.calread``) without the paid doorway.

    PYTHONPATH=. python tests/tools/calread_free.py exam --model <model>
    PYTHONPATH=. python tests/tools/calread_free.py ask <job data dir> --readings <file> --model <model>
    PYTHONPATH=. python tests/tools/calread_free.py keep <job data dir> --readings <file> --model <model>
    PYTHONPATH=. python tests/tools/calread_free.py compare <job data dir> --readings <file> --model <model> --before <checkout>

``exam`` reads the saved entries (``litigation_calendar_answer_key.json``,
invented) through ``claude -p`` on SMD's own machine, on the subscription, and
prints every miss. Every API key is taken out of the environment and the model
is given no tools. It refuses to run on a client's workspace, where a ``claude``
that code starts is billed to that client (``ops-machine/bin/claude``).

``ask`` and ``keep`` are for a hand-work session on the workspace, which is on
the plan and is itself the reader; they start no model. ``ask`` lays a saved
list's unread entries in ``calendar-asked/`` in the task's data dir:
``instructions.txt`` and ``batch-NNN.txt``. The session, itself on ``--model``,
writes each answer to ``batch-NNN.json``; ``keep`` checks them as the run does
and adds them to ``--readings``. Counts only are printed. Never while a list is
running, when ``--readings`` is the kind's own file. Never run in CI.

``compare`` then says what the saved list would say differently from the code in
``--before``, a checkout from before the reader (``calread_compare.py``).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import calread_compare

from tasks.litigation import calread, courtdates
from tasks.litigation.tools import dump

KEY = Path(__file__).parents[1] / "litigation_calendar_answer_key.json"
FORM = (
    '\n\nReturn ONLY JSON: {"entries":[{"n":1,"is":"trial","itself":true,"off":false,"moved":false,"to":"","who":""}]}'
)
ASKED = "calendar-asked"
#: What marks a client's workspace (``ops-machine/bin/claude``).
WORKSPACE = (Path("/etc/smd-ops-workspace"), Path.home() / ".ops-secrets")
#: The day of a saved entry whose day does not matter.
DAY = "2027-06-17"


def _batches(calendar: dict[str, list[dict[str, Any]]], have: dict[str, Any], model: str) -> list[list[dict[str, Any]]]:
    todo = calread.missing(calendar, have, model)
    return [todo[i : i + calread.BATCH] for i in range(0, len(todo), calread.BATCH)]


def _claude(batch: list[dict[str, Any]], model: str) -> dict[str, dict[str, Any]]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE"))}
    cmd = ["claude", "-p", "--model", model, "--effort", calread.EFFORT, "--system-prompt", calread.SYSTEM + FORM]
    cmd += ["--tools", "", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence"]
    with tempfile.TemporaryDirectory() as empty:
        r = subprocess.run(  # noqa: S603 - no shell: fixed claude flags and the model named on our own command line
            cmd, input=calread.ask(batch), capture_output=True, text=True, env=env, cwd=empty, timeout=300, check=False
        )
    return _answer(batch, r.stdout, model)


def _answer(batch: list[dict[str, Any]], text: str, model: str) -> dict[str, dict[str, Any]]:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return calread.checked(batch, json.loads(m.group(0)) if m else None, model)
    except ValueError:
        return {}


def cases() -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Each saved case with its calendar entry."""
    return [
        (c, {"subject": c["words"], "allDay": c.get("all_day"), "ltb": c.get("lawtoolbox"), "isDeleted": False,
             "startTime": f"{c.get('day', DAY)}T09:00:00"})
        for c in json.loads(KEY.read_text(encoding="utf-8"))
    ]  # fmt: skip


def outcome(e: dict[str, Any]) -> tuple[str | None, str, bool, str]:
    """What the list does with a read entry: the date it is, who is deposed,
    whether a later entry takes its place, and the other day it says it goes to."""
    r = courtdates.event(e)
    if r.get("is") == calread.DEPOSITION:
        return calread.DEPOSITION, r["who"], r["moved"], r["day"]
    k = courtdates.kind(e)
    return k, "", bool(k and r["moved"]), r["day"] if k else ""


def wanted(c: dict[str, Any]) -> tuple[str | None, str, bool, str]:
    return c["want"], c.get("who", ""), c.get("moved", False), c.get("moved_to", "")


def exam(model: str, at_once: int) -> int:
    if any(p.exists() for p in WORKSPACE):
        raise SystemExit("refused: on a client's workspace this would run on that client's key")
    all_cases, have = cases(), {}
    for _ in range(2):  # asked twice at most, as the run does
        batches = _batches({"exam": [e for _c, e in all_cases]}, have, model)
        with ThreadPoolExecutor(min(at_once, 12)) as pool:
            for got in pool.map(lambda b: _claude(b, model), batches):
                have.update(got)
    misses = 0
    for c, e in all_cases:
        [read] = calread.attach({"x": [e]}, have, model)["x"]
        got = outcome(read) if "reading" in read else "NO READING"
        if got != wanted(c):
            misses += 1
            print(f"MISS {c['words']!r} on {c.get('day', DAY)}: want {wanted(c)}, got {got}")
    print(f"{model}: {len(all_cases) - misses}/{len(all_cases)} right")
    return 1 if misses else 0


def ask(data: Path, readings: Path, model: str) -> None:
    out = data / ASKED
    out.mkdir(exist_ok=True)
    for old in out.glob("batch-*"):
        old.unlink()
    (out / "instructions.txt").write_text(calread.SYSTEM + FORM, encoding="utf-8")
    batches = _batches(_calendar(data), calread.load(readings), model)
    for i, batch in enumerate(batches, 1):
        (out / f"batch-{i:03}.txt").write_text(calread.ask(batch), encoding="utf-8")
    print(f"batches to answer: {len(batches)}")


def keep(data: Path, readings: Path, model: str) -> None:
    have = calread.load(readings)
    for asked in sorted((data / ASKED).glob("batch-*.txt")):
        rows = [json.loads(line) for line in asked.read_text(encoding="utf-8").splitlines()]
        batch = [{"subject": r["words"], "allDay": r["all_day"], "ltb": r["lawtoolbox"]} for r in rows]
        answer = asked.with_suffix(".json")
        if answer.is_file():
            have.update(_answer(batch, answer.read_text(encoding="utf-8"), model))
    dump(readings, have)
    print(f"readings: {len(have)}, entries still unread: {len(calread.missing(_calendar(data), have, model))}")


def _calendar(data: Path) -> dict[str, list[dict[str, Any]]]:
    return json.loads((data / courtdates.CALENDAR_NAME).read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("exam", "ask", "keep", "compare"))
    ap.add_argument("data", type=Path, nargs="?")
    ap.add_argument("--readings", type=Path)
    ap.add_argument("--model", required=True)
    ap.add_argument("--at-once", type=int, default=6)
    ap.add_argument("--before", type=Path)
    a = ap.parse_args()
    if a.what == "exam":
        return exam(a.model, a.at_once)
    if a.data is None or a.readings is None:
        ap.error("ask, keep and compare need a data dir and --readings")
    if a.what == "compare":
        if a.before is None:
            ap.error("compare needs --before, a checkout from before the calendar reader")
        calread_compare.compare(a.data, a.readings, a.model, a.before)
        return 0
    (ask if a.what == "ask" else keep)(a.data, a.readings, a.model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
