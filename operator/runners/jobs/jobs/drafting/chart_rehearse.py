"""The pleadings chart's $0 rehearsal: a recorded read, the job's own texts,
and an answer key, through the same code the job runs (``check.checked``,
``ledger.build``, ``chart_rows.tables``), compared cell for cell.

Run it where the job's files are (the seat's workspace), never on a laptop:
the texts are the client's::

    python -m jobs.drafting.chart_rehearse --job-data <job>/data --key key.json

``--job-data`` is a finished or stopped chart job's ``data/`` directory: its
saved read (``pleadings-read.json``) and its wall-passed texts. ``key.json`` is
``{"pleadings": [[...], ...], "parties": [[...], ...], "missing": [...]}``, the
rows as a person checked them, header rows left out. Nothing is paid: a date
the read took off a page image alone is checked as unconfirmed (no second
read runs), and the report says how many.

Exit 0 when every cell matches the key, 1 when any differs; the report names
each difference by table, row and column, never the cell's text.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import chart_rows
from .pleadings import check, ledger, read as read_mod


def tables_for(data: Path) -> tuple[chart_rows.Tables, int]:
    """(the chart's rows from the saved read, the image-only dates left unconfirmed)."""
    raw = json.loads((data / read_mod.RESULT_FILE).read_text(encoding="utf-8"))
    ctx = read_mod.PulledContext("rehearsal", read_mod.wall_passed(data), data, read_mod.CHUNK_CHARS, seat=None)
    images = sum(
        1 for p in raw.get("pleadings") or [] if isinstance(p, dict) and (p.get("filed") or {}).get("from_image")
    )
    led = ledger.build(check.checked(raw, read_mod.texts(ctx), None))
    return chart_rows.tables(led), images


def compare(got: chart_rows.Tables, key: dict[str, Any]) -> list[str]:
    """Each difference by place only: table, row, column."""
    out: list[str] = []
    for name, rows in (("pleadings", got.pleadings[1:]), ("parties", got.parties[1:])):
        want = [list(r) for r in key.get(name) or []]
        if len(rows) != len(want):
            out.append(f"{name}: {len(rows)} rows, the key has {len(want)}")
        for i, (g, w) in enumerate(zip(rows, want), 1):
            out += [f"{name} row {i} column {c}" for c, (a, b) in enumerate(zip(g, w), 1) if a != b]
    if sorted(got.missing) != sorted(key.get("missing") or []):
        out.append(f"not-found list: {len(got.missing)} items, the key has {len(key.get('missing') or [])}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="The pleadings chart's $0 rehearsal against an answer key.")
    ap.add_argument("--job-data", required=True, type=Path)
    ap.add_argument("--key", required=True, type=Path)
    a = ap.parse_args(argv)
    got, images = tables_for(a.job_data)
    diffs = compare(got, json.loads(a.key.read_text(encoding="utf-8")))
    cells = sum(len(r) for r in got.pleadings[1:] + got.parties[1:])
    print(f"{cells} cells, {len(diffs)} differences, {images} image-only filed dates unconfirmed at $0")
    for d in diffs:
        print(f"  {d}")
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
