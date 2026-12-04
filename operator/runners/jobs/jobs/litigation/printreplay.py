"""A job's court-dates PDF rebuilt under a recipe, offline and at $0:
``python -m jobs.litigation.printout <job data dir> --layout <yaml> --out <pdf>``.

Reads the job's ``shown.json`` (what it printed), and its ``final.json`` and
``calendar.json`` (the papers' and the calendar's dates), with "today" frozen
to the job's own as-of day from ``book-printout.json``. The court dates are
merged again (``courtdates.shown``), so a change to the merge shows here too;
a case whose final values carry no papers' date (a discovery job's) keeps the
dates it printed. ``--layout`` is a YAML file holding the ``printout`` map
(alone, or under a ``printout`` key, as in ``litigation-firm.yaml``); absent
means the default recipe.

Prints counts only, never a case's text: rows per section, the court-date
events that printed twice before and once now, and the read-back result.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from collections import Counter
from pathlib import Path
from typing import Any

from . import book, courtdates, layout as layout_mod, printout
from .layout import DEFAULT, Layout
from .printpage import court_rows, dates_in, event_of
from .upcomingpage import depo_rows, disc_rows


def load_layout(path: Path | None) -> Layout:
    """The recipe in a YAML file; a bad key is refused, as at load."""
    if path is None:
        return DEFAULT
    import yaml

    body = yaml.safe_load(path.read_text(encoding="utf-8"))
    if isinstance(body, dict) and set(body) == {layout_mod.KEY}:
        body = body[layout_mod.KEY]
    problems = layout_mod.validate(body)
    if problems:
        raise SystemExit(f"{path}: " + "; ".join(problems))
    return layout_mod.of({layout_mod.KEY: body})


def _json(data: Path, name: str) -> Any:
    p = data / name
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def as_of(data: Path) -> dt.date:
    stats = _json(data, "book-printout.json") or {}
    if not stats.get("as_of"):
        raise SystemExit(f"{data}: book-printout.json has no as_of day")
    return dt.date.fromisoformat(str(stats["as_of"]))


def remerged(
    shown: list[dict[str, Any]], finals: list[dict[str, Any]] | None, cal: Any, today: dt.date
) -> list[dict[str, Any]]:
    """``shown`` with each case's court dates merged again from its final
    papers' date and the calendar; a case with no final papers' date, or no
    calendar file, keeps what it printed."""
    if not isinstance(cal, dict) or not finals:
        return shown
    papers = {str(f.get("matter_id")): f["next_court_date"] for f in finals if "next_court_date" in f}
    out = []
    for m in shown:
        mid = str(m.get("matter_id"))
        if mid not in papers:
            out.append(m)
            continue
        base = {**m, "next_court_date": papers[mid]}
        base.pop("court_dates", None)
        base["matter_flags"] = [f for f in m.get("matter_flags") or [] if not str(f).startswith(courtdates.DISAGREE)]
        out.append(courtdates.shown([base], cal, today)[0])
    return out


def _dupes(m: dict[str, Any], lay: Layout) -> set[tuple[str, str, str]]:
    """Every court-date event (date, time, subject) that prints in more than one row."""
    seen = Counter(event_of(r) for r in court_rows(m, lay))
    return {k for k, n in seen.items() if n > 1}


def counts(before: list[dict[str, Any]], now: list[dict[str, Any]], lay: Layout) -> dict[str, int]:
    """Rows per section under ``lay``, and the events printed twice before
    (the default recipe on what the job printed) and once now."""
    defs = Counter(id(r["m"]) for r in book.defendant_rows(now))
    was = {str(m.get("matter_id")): _dupes(m, DEFAULT) for m in before}
    out: Counter[str] = Counter()
    for m in now:
        out["cases"] += 1
        out["dates_rows"] += len(court_rows(m, lay)) if lay.shows("dates") else 0
        out["defendants_rows"] += defs.get(id(m), 0) if lay.shows("defendants") else 0
        out["discovery_rows"] += len(book._discovery_rows([m])) if lay.shows("discovery") else 0
        out["case_notes"] += int(lay.shows("case_notes") and bool(book.case_notes_text(m)))
        shown = lay.sections_for(m)
        out["disc_responses_due_rows"] += len(disc_rows(m)[0]) if "disc_responses_due" in shown else 0
        depos = dates_in([c for r in depo_rows(m) for c in r[1:]]) if "depositions" in shown else []
        out["depositions_dates_in_file"] += len(depos)
        out["twice_before_once_now"] += len(was.get(str(m.get("matter_id")), set()) - _dupes(m, lay))
    return dict(out)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.litigation.printout")
    ap.add_argument("data", type=Path, help="the job's data dir")
    ap.add_argument("--layout", type=Path, default=None, help="a YAML file holding the printout recipe")
    ap.add_argument("--out", type=Path, required=True, help="where to write the PDF")
    args = ap.parse_args(argv)
    lay = load_layout(args.layout)
    shown = _json(args.data, "shown.json")
    if not isinstance(shown, list):
        raise SystemExit(f"{args.data}: no shown.json")
    today = as_of(args.data)
    now = remerged(shown, _json(args.data, "final.json"), _json(args.data, courtdates.CALENDAR_NAME), today)
    stats = printout.build(now, args.out, today, layout=lay)
    problems = printout.check(args.out, now, lay)
    leaks = printout.scan(args.out)
    for k, v in {**counts(shown, now, lay), "pages": stats["pages"]}.items():
        print(f"{k}: {v}")
    print(f"check: {'ok' if not problems else f'{len(problems)} problems'}; leaks: {len(leaks)}")
    return 0 if not problems and not leaks else 1
