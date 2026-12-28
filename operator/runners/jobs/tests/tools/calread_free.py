"""The calendar reader (``jobs.litigation.calread``) run on this machine's
Claude subscription instead of the paid doorway, so it costs nothing.

    PYTHONPATH=. python tests/tools/calread_free.py exam --model <model>
    PYTHONPATH=. python tests/tools/calread_free.py job <job data dir> --readings <file> --model <model>

``exam`` reads the saved entries (``litigation_calendar_answer_key.json``,
invented) and prints every miss. ``job`` reads a saved list's own
``calendar.json`` into ``--readings``, for ``python -m jobs.litigation.printout
<job data dir> --readings <file> --out <pdf>``; it prints counts only. The
model must be the firm's ``models.read``. Every API key is taken out of the
environment, and the model is given no tools. Never run in CI.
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

from jobs.litigation import calread, courtdates
from jobs.litigation.tools import dump

KEY = Path(__file__).parents[1] / "litigation_calendar_answer_key.json"
FORM = '\n\nReturn ONLY JSON: {"entries":[{"n":1,"is":"trial","itself":true,"off":false,"who":""}]}'


def _ask(batch: list[dict[str, Any]], model: str) -> dict[str, dict[str, Any]]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE"))}
    cmd = [
        "claude",
        "-p",
        "--model",
        model,
        "--effort",
        calread.EFFORT,
        "--system-prompt",
        calread.SYSTEM + FORM,
        "--tools",
        "",
    ]
    cmd += ["--setting-sources", "", "--strict-mcp-config", "--no-session-persistence"]
    with tempfile.TemporaryDirectory() as empty:
        r = subprocess.run(  # noqa: S603 - no shell: fixed claude flags and the model named on our own command line
            cmd, input=calread.ask(batch), capture_output=True, text=True, env=env, cwd=empty, timeout=300, check=False
        )
    m = re.search(r"\{.*\}", r.stdout, re.S)
    try:
        return calread.checked(batch, json.loads(m.group(0)) if m else None)
    except ValueError:
        return {}


def read(calendar: dict[str, list[dict[str, Any]]], have: dict[str, Any], model: str, at_once: int) -> dict[str, Any]:
    """``have`` with every entry it lacks read, asked twice at most, as the run does."""
    for _ in range(2):
        todo = calread.missing(calendar, have)
        batches = [todo[i : i + calread.BATCH] for i in range(0, len(todo), calread.BATCH)]
        with ThreadPoolExecutor(min(at_once, 12)) as pool:
            for got in pool.map(lambda b: _ask(b, model), batches):
                have = {**have, **got}
    return have


def cases() -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Each saved case with its calendar entry."""
    return [
        (c, {"subject": c["words"], "allDay": c.get("all_day"), "ltb": c.get("lawtoolbox"), "isDeleted": False})
        for c in json.loads(KEY.read_text(encoding="utf-8"))
    ]


def outcome(e: dict[str, Any]) -> tuple[str | None, str]:
    """What the list does with a read entry: the date it is, and who is deposed."""
    r = courtdates.event(e)
    if r.get("is") == calread.DEPOSITION:
        return calread.DEPOSITION, r["who"]
    return courtdates.kind(e), ""


def exam(model: str, at_once: int) -> int:
    all_cases = cases()
    have = read({"exam": [e for _c, e in all_cases]}, {}, model, at_once)
    misses = 0
    for c, e in all_cases:
        read_e = calread.attach({"x": [e]}, have).get("x")
        got = outcome(read_e[0]) if read_e else "NO READING"
        if got != (c["want"], c.get("who", "")):
            misses += 1
            print(f"MISS {c['words']!r}: want {c['want']} {c.get('who', '')!r}, got {got}")
    print(f"{model}: {len(all_cases) - misses}/{len(all_cases)} right")
    return 1 if misses else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("exam", "job"))
    ap.add_argument("data", type=Path, nargs="?")
    ap.add_argument("--readings", type=Path)
    ap.add_argument("--model", required=True)
    ap.add_argument("--at-once", type=int, default=6)
    a = ap.parse_args()
    if a.what == "exam":
        return exam(a.model, a.at_once)
    if a.data is None or a.readings is None:
        ap.error("job needs a data dir and --readings")
    cal = json.loads((a.data / courtdates.CALENDAR_NAME).read_text(encoding="utf-8"))
    have = read(cal, calread.load(a.readings), a.model, a.at_once)
    dump(a.readings, have)
    print(f"readings {len(have)}, entries still unread {len(calread.missing(cal, have))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
