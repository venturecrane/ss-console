"""``calread_free.py compare``: what a saved litigation list would say
differently now that a model reads its calendar entries.

It needs from the task's data dir ``final.json`` (the cases and the court
papers' dates), ``calendar.json`` (the entries) and ``book-printout.json`` (the
list's own day), and stops when one is missing. ``discovery_details.json`` and
``files/`` name some deponents; without them both sides go without, and it says so.

The screen gets counts, case numbers in ``final.json``'s order and the reader's
answers, never a name or a word of an entry. Those go to ``calendar-compare.json``
in the data dir, the one file it writes.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import calendar_answers

from tasks.litigation import calread, courtdates, discdetails
from tasks.litigation.printpage import NEXT_LABEL
from tasks.litigation.printreplay import as_of
from tasks.litigation.tools import dump

DETAIL = "calendar-compare.json"
NEEDS = {
    "final.json": "the cases and their court papers' dates",
    courtdates.CALENDAR_NAME: "the calendar entries (a list made before 2026-10-29 saved none)",
    "book-printout.json": "the day the list was made",
}
DEPOSITION = "Deposition"
#: One printed thing: its label, its date (a deposition's two), and its other words.
Row = tuple[str, tuple[str, ...], str]


def _before(checkout: Path, data: Path, today: str) -> list[dict[str, Any]]:
    """The answers of the code in ``checkout``, worked out in a process of its own."""
    runners = checkout.resolve() / "operator" / "runners"
    root = runners / ("tasks" if (runners / "tasks").is_dir() else "jobs")  # the folder's name before 2026-12-29
    code = root / root.name / "litigation"
    if not (code / "courtdates.py").is_file():
        raise SystemExit("--before is not a checkout of the repository: it has no tasks/litigation/courtdates.py")
    if (code / "calread.py").is_file():
        raise SystemExit("--before already holds the calendar reader; give a checkout from before it was merged")
    r = subprocess.run(  # noqa: S603 - no shell: this Python, a script beside this one, a folder and a day
        [sys.executable, "-B", str(Path(calendar_answers.__file__).resolve()), str(data.resolve()), today],
        capture_output=True, text=True, check=False, env={**os.environ, "PYTHONPATH": str(root)},
    )  # fmt: skip
    if r.returncode:
        kind = re.match(r"[\w.]+", (r.stderr.strip().splitlines() or [""])[-1])  # its message could hold a name
        raise SystemExit(
            f"the code in --before could not work this list out ({kind.group(0) if kind else 'no reason'})"
        )
    got = json.loads(r.stdout)
    if not Path(got["code"]).resolve().is_relative_to(root):
        raise SystemExit("the code in --before was not the code that ran")
    return got["cases"]


def _rows(case: dict[str, Any]) -> dict[str, Row]:
    """``{what it is a row for: row}``: one per kind of court date and one per deponent."""
    out: dict[str, Row] = {}
    for label, date, time, what, source in case["dates"]:
        out[label] = (label, (date,), " | ".join((time, what, source)))
    for name, *cells in case["depositions"]:
        days = tuple(c[:10] if re.match(r"\d{4}-\d\d-\d\d", c) else "" for c in cells[:2])
        slot, n = f"{DEPOSITION}: {name}", 2
        while slot in out:
            slot, n = f"{DEPOSITION}: {name} ({n})", n + 1
        out[slot] = (DEPOSITION, days, name)
    return out


def _event(row: Row) -> tuple[str, ...] | None:
    """What makes two rows under different labels one event; None for a
    deponent with no date, and for the next court date, which repeats another row."""
    if row[0] == NEXT_LABEL:
        return None
    if row[0] == DEPOSITION:
        return (DEPOSITION, *row[1]) if any(row[1]) else None
    return (*row[1], row[2])


def _differences(was: dict[str, Row], now: dict[str, Row]) -> list[tuple[str, Row | None, Row | None]]:
    """``(kind of difference, today's row, ours)``. A row that only went from
    one label or name to another is one difference, not one lost and one gained."""
    gone = {s: r for s, r in was.items() if s not in now}
    new = {s: r for s, r in now.items() if s not in was}
    out: list[tuple[str, Row | None, Row | None]] = []
    for slot, old in was.items():
        if slot not in now:
            to = next((s for s, r in new.items() if _event(r) and _event(r) == _event(old)), None)
            if to:
                row = new.pop(to)
                del gone[slot]
                what = "name changed" if old[0] == DEPOSITION else f"label changed to {row[0]}"
                out.append((f"{old[0]}: {what}", old, row))
        elif old[1] != now[slot][1]:
            out.append((f"{old[0]}: {_how(old, now[slot])}", old, now[slot]))
        elif old[2] != now[slot][2]:
            out.append((f"{old[0]}: same date, other words", old, now[slot]))
    out += [(f"{r[0]}: lost", r, None) for r in gone.values()]
    return out + [(f"{r[0]}: gained", None, r) for r in new.values()]


def _how(old: Row, now: Row) -> str:
    """How a deponent's (or a kind's) dates differ, under one label."""
    had, has = any(old[1]), any(now[1])
    return "date changed" if had and has else "date gained" if has else "date lost"


def _entries(row: Row | None, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The calendar entries a row may come from: on one of its days, and with
    its words (a deposition's: any word of the deponent's)."""
    if row is None:
        return []
    out = []
    for e in events:
        said = calread.words(e)
        days = {str(e.get("startTime") or "")[:10], (courtdates.day_of(e) if "reading" in e else None) or ""} - {""}
        if row[0] == DEPOSITION:
            mine = set(re.findall(r"\w{2,}", row[2].lower())) & set(re.findall(r"\w{2,}", said.lower()))
        else:
            mine = bool(said) and said in row[2]
        if mine and days & set(row[1]):
            out.append(e)
    return out


def _answer(e: dict[str, Any]) -> str:
    """A reading's values, with no word of the entry's."""
    r = e.get("reading")
    if r is None:
        return "unread"
    said = [k for k in ("off", "moved") if r[k]] + (["to another day"] if r["day"] else [])
    return " ".join([r["is"], *([] if r["itself"] else ["only about it"]), *said])


def _states(was: dict[str, Any], now: dict[str, Any]) -> list[str]:
    out = []
    if was["calendar"] != now["calendar"]:
        out.append(f"calendar marked {now['calendar']}")
    if was["flag"] != now["flag"]:
        out.append(f"papers and calendar give two answers: {'now said' if now['flag'] else 'no longer said'}")
    return out


def compare(data: Path, readings: Path, model: str, before: Path) -> None:
    for name, what in NEEDS.items():
        if not (data / name).is_file():
            raise SystemExit(f"this data dir has no {name}, which holds {what}; the lists cannot be compared")
    if not readings.is_file():
        raise SystemExit("there is no readings file at --readings")
    today = as_of(data).isoformat()
    calendar = json.loads((data / courtdates.CALENDAR_NAME).read_text(encoding="utf-8"))
    read = calread.attach(calendar, calread.load(readings), model)
    entries = [e for es in read.values() for e in es]
    unread = sum("reading" not in e for e in entries)
    if entries and unread == len(entries):
        raise SystemExit("no entry has a reading: wrong --readings, another --model, or instructions changed since")
    for name in (discdetails.DETAILS_NAME, "files"):
        if not (data / name).exists():
            print(f"note: no {name} in this data dir; deponents named only there are missing on both sides")

    finals = json.loads((data / "final.json").read_text(encoding="utf-8"))
    was, now = _before(before, data, today), calendar_answers.answers(data, today, read)
    kinds: Counter[str] = Counter()
    lines, detail = [], []
    for n, (m, a, b) in enumerate(zip(finals, was, now, strict=True), 1):
        events, found = read.get(str(m["matter_id"]), []), []
        for kind in _states(a, b):
            found.append({"difference": kind})
            lines.append(f"case {n}: {kind}")
        for kind, old, new in _differences(_rows(a), _rows(b)):
            mine = _entries(old, events) + [e for e in _entries(new, events) if e not in _entries(old, events)]
            found.append({"difference": kind, "today": old, "ours": new, "entries": mine})
            said = "; ".join(sorted({_answer(e) for e in mine})) or "no calendar entry found for it"
            lines.append(f"case {n}: {kind} [{said}]")
        kinds.update(f["difference"] for f in found)
        if found:
            detail.append(
                {"case": n, "matter_id": m["matter_id"], "number": m.get("number"), "case_name": m.get("case_name"),
                 "differences": found, "today": a, "ours": b, "calendar": events}
            )  # fmt: skip
    dump(data / DETAIL, {"as_of": today, "cases": detail})
    print(f"list day: {today}\nentries: {len(entries)}, unread: {unread}")
    print(f"cases compared: {len(finals)}\nthe same: {len(finals) - len(detail)}\ndifferent: {len(detail)}")
    print("\n".join(f"  {k}: {c}" for k, c in sorted(kinds.items())))
    print("\n".join(lines))
    print(f"with words: {DETAIL} in the data dir")
