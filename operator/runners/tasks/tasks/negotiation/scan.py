"""What one negotiation watch run is to read, worked out on the seat the same way twice: once for the
firm's workspace (``plan_by_workspace``, read only) and again by the seat writer before it enters
anything (``enter_by_workspace``), which refuses to write when the two differ.

For every open matter, and every matter that left Open with a document kept new: its files, its cursor, and its NEW files. A matter the watch has never seen is
seeded (``seat_view.seed_split``), and its earlier offer-named files are read quietly when its tabs
hold no offer. Of the new files, the ones whose NAME is offer-related are read, and the emails saved near an offer-named
file of the matter, new or not (``select.near``). An email an earlier run passed unread is new again when an offer-named
file is saved near it: nobody has judged it. At most ``MAX_DOCS`` files a run, the offer-named first, then the oldest
saved: the rest stay new for the next run.

Read only: nothing here writes the firm's records or the lane's state.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import arrivals
from . import plan_budget, seat_view, state as state_mod
from .select import EXTENSIONS, extension, full_name, near, select

LANE = "negotiation"
#: The most documents one run reads (``docs/plans/job-runner/remaining-kinds.md``, "Negotiation").
MAX_DOCS = 20
#: A progress line every this many matters listed (``plan_budget.Pace``).
PROGRESS_EVERY = 25
#: The tries a document that cannot be read gets.
MAX_ATTEMPTS = 3


@dataclass
class Matter:
    """One matter as this run sees it."""

    row: dict[str, Any]
    files: list[dict[str, Any]]
    #: The cursor before this run; None for a matter never seen (seeded now).
    prior: dict[str, str] | None
    #: A never-seen matter's files taken as handled (its seed), and the earlier offer-named files read
    #: quietly (entered, never emailed).
    seeded: list[dict[str, Any]] = field(default_factory=list)
    quiet: set[str] = field(default_factory=set)
    named: list[dict[str, Any]] = field(default_factory=list)
    unnamed: list[dict[str, Any]] = field(default_factory=list)
    #: Files an earlier run passed without reading, their names saying nothing of an offer (``state_mod.NOT_READ``).
    passed: set[str] = field(default_factory=set)
    #: The emails read only for being saved near an offer. Any email of the matter may be one, so the firm is told
    #: nothing of one that cannot be read; SMD is, as of any other.
    beside: set[str] = field(default_factory=set)

    @property
    def id(self) -> str:
        return str(self.row["id"])

    @property
    def seed(self) -> bool:
        return self.prior is None


@dataclass
class Scan:
    matters: list[Matter]
    #: The files this run reads, oldest saved first, at most ``MAX_DOCS``: (matter id, file id).
    planned: list[tuple[str, str]]
    #: Named new files left for a later run (past the cap).
    left: int
    #: Matters this run could not look at (their listing, cursor or tabs did not read): nothing on them
    #: is read, entered or moved; they are looked at again next run. (matter id, the error's type).
    skipped: list[tuple[str, str]] = field(default_factory=list)


def saved_key(f: dict[str, Any]) -> tuple[str, str]:
    """Oldest saved first: the file's creation time, else its modification time, then its id."""
    return (str(f.get("created") or f.get("modified") or ""), str(f.get("id") or ""))


def doc_of(f: dict[str, Any]) -> dict[str, Any]:
    """A file as the plan names it: id, full name, extension and when it was saved."""
    return {
        "file_id": str(f["id"]),
        "name": full_name(f),
        "ext": extension(f),
        "saved": str(f.get("created") or f.get("modified") or "")[:10],
    }


def readable(f: dict[str, Any]) -> bool:
    """A live file in a format the watch can read."""
    return not f.get("deleted") and extension(f) in EXTENSIONS


def tabs_digest(tabs: list[dict[str, Any]]) -> str:
    """The tabs as read: their rows and summaries. A confirm whose tabs differ writes nothing."""
    shape = [
        {"i": t.get("plaintiff_index"), "rows": t.get("rows") or [], "details": t.get("details")}
        for t in sorted(tabs, key=lambda t: int(t.get("plaintiff_index") or 0))
    ]
    return hashlib.sha256(json.dumps(shape, sort_keys=True, default=str).encode()).hexdigest()


def retrying(state: Path) -> dict[str, dict[str, Any]]:
    """``{matter id: {"number", "title", "files": {file id: [keys]}}}``: matters with a
    document kept new (``state_mod.RETRYING``)."""
    got = state_mod.load(state / state_mod.RETRYING, {})
    return got if isinstance(got, dict) else {}


def scan(
    seat: Any,
    state: Path,
    statuses: tuple[str, ...],
    seed_cutoff: dt.datetime | None,
    read_tabs: Callable[[str], list[dict[str, Any]]],
    log: Callable[[str], None],
    ck: plan_budget.Checkpoint | None = None,
    pace: plan_budget.Pace | None = None,
) -> Scan:
    """Every matter this run plans, its new files, and the named files it reads. ``ck``: the job's kept reads
    (the open matters and each matter's listing), read back before Smokeball is asked; ``pace``: the try's
    clock (``plan_budget``), which stops the scan cleanly before a step once its budget is spent and prints a
    progress line every ``PROGRESS_EVERY`` matters."""
    ck = ck or plan_budget.Checkpoint(None)
    pace = pace or plan_budget.Pace(None, emit=lambda _line: None)
    opened = ck.memo("open", "all", lambda: pace.step("open", lambda: list(arrivals.open_matters(seat, statuses))))
    rows = {str(m["id"]): m for m in opened}
    for mid, kept in sorted(retrying(state).items()):
        if mid not in rows and kept.get("files"):
            rows[mid] = {"id": mid, "number": str(kept.get("number") or ""), "title": str(kept.get("title") or "")}
    quiet_kept = state_mod.load(state / state_mod.QUIET, {})
    matters: list[Matter] = []
    skipped: list[tuple[str, str]] = []
    pace.line("listing", n=0, of=len(rows))
    for n, (mid, row) in enumerate(rows.items(), 1):
        try:
            files = ck.memo("files", mid, lambda mid=mid: pace.step("listing", lambda: arrivals.list_files(seat, mid)))
            m = _matter(seat, state, mid, row, seed_cutoff, read_tabs, log, quiet_kept, files)
        except Exception as exc:
            if plan_budget.spent(exc):
                raise  # the try's budget, never this matter: the next try resumes here
            log(f"negotiation: a matter could not be looked at ({type(exc).__name__})")
            skipped.append((mid, type(exc).__name__))
            continue
        matters.append(m)
        if n % PROGRESS_EVERY == 0:
            pace.line("listing", n=n, of=len(rows), skipped=len(skipped))
    named = sorted(((m.id, f) for m in matters for f in m.named), key=lambda x: (not select(x[1]), saved_key(x[1])))
    planned = [(mid, str(f["id"])) for mid, f in sorted(named[:MAX_DOCS], key=lambda x: saved_key(x[1]))]
    pace.line("listed", n=len(rows), skipped=len(skipped), named=len(named), planned=len(planned))
    return Scan(matters=matters, planned=planned, left=max(0, len(named) - MAX_DOCS), skipped=skipped)


def _matter(
    seat: Any,
    state: Path,
    mid: str,
    row: dict[str, Any],
    seed_cutoff: dt.datetime | None,
    read_tabs: Callable[[str], list[dict[str, Any]]],
    log: Callable[[str], None],
    quiet_kept: Any,
    files: list[dict[str, Any]] | None = None,
) -> Matter:
    """One matter's files (``files``, else listed now), cursor, seed and new files. Raises when any of them
    cannot be read."""
    files = arrivals.list_files(seat, mid) if files is None else files
    prior = arrivals.cursor(LANE, mid, data=state)
    m = Matter(row, files, prior)
    if prior is None:
        m.seeded, early = seat_view.seed_split(
            files, seed_cutoff, lambda mid=mid: seat_view.uncovered(lambda: read_tabs(mid), log)
        )
        m.quiet = {str(f["id"]) for f in early}
        base = arrivals.manifest_of(m.seeded)
    else:
        m.quiet = set(quiet_kept.get(mid) or []) if isinstance(quiet_kept, dict) else set()
        base = prior
    new = arrivals.new_since(files, base)
    kept = state_mod.load(state / state_mod.NOT_READ, {})
    m.passed = {str(i) for i in kept.get(mid) or []} if isinstance(kept, dict) else set()
    again = near([f for f in files if str(f["id"]) in m.passed and f not in new], [f for f in new if select(f)])
    beside = near(new, [f for f in files if select(f)])
    read = [*(f for f in new if select(f) or f in beside), *again]
    m.beside = {str(f["id"]) for f in read if not select(f)}
    m.named = sorted(read, key=saved_key)
    m.unnamed = sorted((f for f in new if f not in read and readable(f)), key=saved_key)
    if m.named or m.unnamed:
        read_tabs(mid)  # the tabs the run decides against; a matter whose tabs do not read waits
    return m


__all__ = [
    "LANE",
    "MAX_ATTEMPTS",
    "MAX_DOCS",
    "Matter",
    "Scan",
    "doc_of",
    "readable",
    "retrying",
    "saved_key",
    "scan",
    "tabs_digest",
]
