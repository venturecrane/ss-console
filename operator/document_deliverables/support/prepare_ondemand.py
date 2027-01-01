"""The worker's read on demand of a prepared file's pages (prepare_matter.py ``read``): store-first, then
directly, within the worker's own read allowance, page by page, each page's spend reserved before its call and
settled after it, and every page read walled as prepare walls (prepare_layout ``page_walled``).
"""

from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from packs.law_ca.documents.prepared import page_block, split_pages
from document_deliverables.support import chron_records as CR
from document_deliverables.support import order_pages
from document_deliverables.support.prepare_layout import page_walled
from document_deliverables.support.prepare_reads import (
    ALLOWANCE,
    INDEX,
    NO_KEY,
    PAGE_STORE,
    PREPARED,
    RECORDS,
    OWN,
    RUNS,
    TEXT,
    WALL,
    WORK,
    Purse,
    Reader,
    _client,
    _has_key,
    _safe,
    matter_side,
    reserve,
    settle,
    spent_on,
    unsettled,
)

PAID_ROUTE = True  # the worker's page read, on the row's own cap (paid_guard.py, tests/test_paid_guard.py)
#: At most this many pages a call: the rest come back as ``left``, for the next call.
READ_MAX_PAGES = 20
LOCK = ".read.lock"


def parse_pages(text: str) -> list[int]:
    """ "3-5,9" -> [3, 4, 5, 9]; ValueError on anything else."""
    out: set[int] = set()
    for part in text.replace(" ", "").split(","):
        lo, _, hi = part.partition("-")
        a, b = int(lo), int(hi or lo)
        if a < 1 or b < a:
            raise ValueError(part)
        out |= set(range(a, b + 1))
    return sorted(out)


def _where(records: Path) -> dict[str, str]:
    try:
        return dict(json.loads((records / CR.INDEX).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def _wall_inputs(side: Path) -> dict[str, Any]:
    """What prepare walled by (prepare_matter writes it); none kept: no privilege settings, so the shape walls."""
    try:
        return dict(json.loads((side / WORK / WALL).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return {"privilege": None, "client": [], "client_unknown": True}


@contextmanager
def read_lock(row_home: Path) -> Iterator[None]:
    """One read at a time on the row (its allowance and its index are one row's)."""
    runs = row_home / RUNS
    runs.mkdir(parents=True, exist_ok=True)
    fd = os.open(runs / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def read_pages(row_home: Path, file: str, pages: list[int], *, client: Any = None,
               render: Callable[[Path, int, str], str] | None = None) -> dict[str, Any]:  # fmt: skip
    """The named pages of one prepared file read (module doc); its text and the index updated.
    ``{"ok", "text", "read", "no_text", "left", "spent_usd", "error"?}``."""
    from document_deliverables.support import still_ours

    with read_lock(row_home):
        try:
            return _read(row_home, file, pages, client, render)
        except still_ours.RowHeld:  # a person holds the row: no read on the firm's key (still_ours.py)
            return {"ok": False, "error": "held_by_person"}


def _allowance(row_home: Path) -> float | None:
    """This worker's read allowance left (the earlier Supervisor wrote it at each worker start), or None."""
    try:
        given = json.loads((row_home / ALLOWANCE).read_text(encoding="utf-8"))
        reads = spent_on(row_home, "read-") + unsettled(row_home, "read-")
        return float(given["allowance_usd"]) - (reads - float(given.get("reads_before_usd") or 0))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _read(row_home: Path, file: str, pages: list[int], client: Any,
          render: Callable[[Path, int, str], str] | None) -> dict[str, Any]:  # fmt: skip
    from tasks.stages.vision import handwriting_field  # pyright: ignore[reportMissingImports] - the task runner

    out = row_home / PREPARED
    index = json.loads((out / INDEX).read_text(encoding="utf-8"))
    entry = next((f for f in index["files"] if file in (f["name"], f["file_id"]) and not f.get("duplicate_of")), None)
    if entry is None or entry.get("walled") or entry.get("not_read"):
        return {"ok": False, "error": "file_not_prepared" if entry is None else ("walled" if entry.get("walled") else str(entry["not_read"]))}  # fmt: skip
    left = _allowance(row_home)
    if left is None:
        return {"ok": False, "error": "no_read_allowance"}
    if left <= 0:
        return {"ok": False, "error": "read_allowance_spent"}
    client = _client(client)
    if not _has_key(client):
        return {"ok": False, "error": NO_KEY}
    side = matter_side(row_home)
    inputs = _wall_inputs(side)
    entry["_path"] = {**_where(side / RECORDS), **_where(side / RECORDS / OWN)}.get(entry["file_id"] or entry["name"])
    from document_deliverables.support import still_ours

    purse = Purse(left, still_ours.Gate(None, row_home.name, still_ours.ops_home(row_home)))  # no seat here
    reader = Reader(side / WORK, str(index["matter"]), client, purse, row_home.parent / PAGE_STORE, render)
    asked = [n for n in pages if n in entry["no_text"]]
    new, later = asked[:READ_MAX_PAGES], asked[READ_MAX_PAGES:]
    store = order_pages.workspace_store(reader.store.root) if reader.store is not None else None
    got = {n: handwriting_field(t) for n, t in (order_pages.Chained(store).readings(entry["sha256"], new) if new and store else {}).items()}  # fmt: skip
    rest = [n for n in new if n not in got]
    if rest and not purse.fits(reader.page_cost(1, batch=False)):
        return {"ok": False, "error": "over_read_allowance"}
    for n in rest if entry["_path"] else []:
        if any(page_walled(t, inputs) for t in got.values()):
            break
        got |= _one_page(row_home, reader, entry, n)
    if any(page_walled(t, inputs) for t in got.values()):
        _wall(out, index, entry)
        return {"ok": False, "error": "walled"}
    _merge(out, index, entry, got)
    return {"ok": True, "text": str(out / entry["text"]) if entry.get("text") else None, "read": sorted(got),
            "no_text": entry["no_text"], "left": later, "spent_usd": round(purse.spent, 6)}  # fmt: skip


def _one_page(row_home: Path, reader: Reader, entry: dict[str, Any], page: int) -> dict[int, str]:
    """One page read directly: its spend reserved (read-<n>.given, the allowance left) before the call and
    settled after it, so a killed read keeps what it paid; the store is flushed by the read itself."""
    purse, before, held = reader.purse, reader.purse.spent, []
    purse.paid = False
    purse.on_paid = lambda: held.append(reserve(row_home, "read", max(0.0, purse.left - before)))
    try:
        read, _waiting = reader.pages([(entry, page)], 0.0, batched=False)
    finally:
        if held:
            settle(held[0], purse.spent - before)
    return {n: t for (_s, n), t in read.items()}


def _wall(out: Path, index: dict[str, Any], entry: dict[str, Any]) -> None:
    """A file a newly read page shows to be a printed email: walled, its text and summary gone."""
    for key in ("text", "summary"):
        if entry.get(key):
            (out / entry[key]).unlink(missing_ok=True)
    entry.pop("_path", None)
    entry.update(walled=True, text=None, summary=None, read=[], no_text=[])
    for f in index["files"]:
        if f.get("duplicate_of") == entry["name"]:
            f.update(walled=True, text=None, summary=None, read=[], no_text=[])
    (out / INDEX).write_text(json.dumps(index, indent=1), encoding="utf-8")


def _merge(out: Path, index: dict[str, Any], entry: dict[str, Any], got: dict[int, str]) -> None:
    """The pages read into the file's text, in page order, and the index's lists after them."""
    entry.pop("_path", None)
    if not got:
        return
    if not entry.get("text"):
        taken = {Path(f["text"]).stem.casefold() for f in index["files"] if f.get("text")}
        entry["text"] = f"{TEXT}/{_safe(entry['name'], taken)}.txt"
    path = out / entry["text"]
    have = {n: t for (_f, n), t in split_pages(path.read_text(encoding="utf-8")).items()} if path.is_file() else {}
    have |= got
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(page_block(entry["name"], n, have[n]) for n in sorted(have)), encoding="utf-8")
    entry["read"] = sorted(have)
    entry["no_text"] = [n for n in entry["no_text"] if n not in have]
    for f in index["files"]:
        if f.get("duplicate_of") == entry["name"]:
            f.update({k: entry[k] for k in ("read", "no_text", "text")})
    if entry.get("sha256"):
        index["pages_read"][entry["sha256"]] = len(entry["read"])
    (out / INDEX).write_text(json.dumps(index, indent=1), encoding="utf-8")
