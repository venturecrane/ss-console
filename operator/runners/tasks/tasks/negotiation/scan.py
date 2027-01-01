"""What one negotiation watch run is to read, worked out on the seat the same way twice: once for the
firm's workspace (``plan_by_workspace``, read only) and again by the seat writer before it enters
anything (``enter_by_workspace``), which refuses to write when the two differ.

For every open matter, and every matter that left Open with a document kept new: its files, its cursor, and its NEW files. A matter the watch has never seen is
seeded (``seat_view.seed_split``), and its earlier offer-named files are read quietly when its tabs
hold no offer. Of the new files, the ones whose NAME is offer-related are read, and the emails an earlier look said move
money (``state.MOVES``). At most ``MAX_DOCS`` a run, oldest saved first whatever chose them, so none is passed over: the rest
stay new for the next run. The other new emails are looked at (``look``), at most ``look.MOST`` a run, one from each
matter in turn, oldest first; the rest stay new. Then the EARLIER emails nobody ever looked at of the matters this run
reads a paper of (``Matter.back``), at most ``look.BACK_MOST`` and inside the same most: saved before looks began, they
were taken as handled unread, and one may hold what the new paper answers.

Read only: nothing here writes the firm's records or the kind's state.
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
from . import look, plan_budget, seat_view, state as state_mod
from .select import EMAILS, EXTENSIONS, extension, full_name, select

WORK_KIND = "negotiation"
#: The most papers one run reads: more than arrive between two runs, so none waits long. One run marked 27 emails as
#: moving money, and runs name up to 20 papers beside them (2026-12-30). What a run may spend bounds it first
#: (packs/law_ca/negotiation/batches.py ``fit``), and a paper takes 2 to 3 seconds to fetch.
MAX_DOCS = 60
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
    #: Its emails an earlier look said move money: read as a paper named for an offer is.
    moved: set[str] = field(default_factory=set)
    named: list[dict[str, Any]] = field(default_factory=list)
    unnamed: list[dict[str, Any]] = field(default_factory=list)
    #: Its earlier emails nobody ever looked at that this run asks about, newest first; none unless a paper of it is
    #: read this run. Never new: an answer about one moves no cursor.
    back: list[dict[str, Any]] = field(default_factory=list)

    @property
    def id(self) -> str:
        return str(self.row["id"])

    @property
    def seed(self) -> bool:
        return self.prior is None

    @property
    def emails(self) -> list[dict[str, Any]]:
        """Its new emails to look at, oldest saved first."""
        return [f for f in self.unnamed if extension(f) in EMAILS]

    def offer_paper(self, f: dict[str, Any]) -> bool:
        """Named for an offer, or an email a look said moves money."""
        return select(f) or (str(f["id"]) in self.moved and not f.get("deleted"))


@dataclass
class Scan:
    matters: list[Matter]
    #: The offer papers this run reads, at most ``MAX_DOCS``: (matter id, file id).
    planned: list[tuple[str, str]]
    #: New offer papers left for a later run (past the cap).
    left: int
    #: The emails this run looks at, at most ``look.MOST``: (matter id, file id).
    emails: list[tuple[str, str]] = field(default_factory=list)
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
    back_from: dt.datetime | None = None,
) -> Scan:
    """Every matter this run plans, its new files, the offer papers it reads and the emails it looks at. ``ck``: the
    task's kept reads (the open matters and each matter's listing), read back before Smokeball is asked; ``pace``: the
    try's clock (``plan_budget``), which stops the scan cleanly before a step once its budget is spent and prints a
    progress line every ``PROGRESS_EVERY`` matters. ``back_from``: an earlier email saved before it is too old to be
    asked about; None asks about none."""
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
            m.back = _never_asked(m, state, back_from)
        except Exception as exc:
            if plan_budget.spent(exc):
                raise  # the try's budget, never this matter: the next try resumes here
            log(f"negotiation: a matter could not be looked at ({type(exc).__name__})")
            skipped.append((mid, type(exc).__name__))
            continue
        matters.append(m)
        if n % PROGRESS_EVERY == 0:
            pace.line("listing", n=n, of=len(rows), skipped=len(skipped))
    named = sorted(((m.id, f) for m in matters for f in m.named), key=lambda x: saved_key(x[1]))
    planned = [(mid, str(f["id"])) for mid, f in named[:MAX_DOCS]]
    pace.line("listed", n=len(rows), skipped=len(skipped), named=len(named), planned=len(planned))
    waiting = sorted((m for m in matters if m.emails), key=lambda m: saved_key(m.emails[0]))
    emails = look.in_turn([(m.id, str(f["id"])) for f in m.emails] for m in waiting)[: look.MOST]
    asked = ck.memo("back", "all", lambda: _asked_back(matters, planned, look.MOST - len(emails)))
    for m in matters:  # the run's own once chosen: the writer may come after midnight, or after one was deleted
        by_id = {str(f["id"]): f for f in m.files}
        m.back = [by_id[fid] for fid in asked.get(m.id) or [] if fid in by_id]
    return Scan(matters, planned, max(0, len(named) - MAX_DOCS), emails, skipped)


def _never_asked(m: Matter, state: Path, back_from: dt.datetime | None) -> list[dict[str, Any]]:
    """The emails of a matter with a new offer paper that no look was ever asked about, newest first, at most
    ``look.BACK_EACH``: handled already, saved since ``back_from`` and by the day looks began, and not asked since."""
    if not m.named or back_from is None:
        return []
    began = str(state_mod.moves(state).get(state_mod.SINCE) or "")
    passed = {str(f["id"]) for f in [*m.named, *m.unnamed]} | state_mod.asked_back(state, m.id)
    found = [
        f
        for f in m.files
        if extension(f) in EMAILS
        and readable(f)
        and str(f["id"]) not in passed
        and not m.offer_paper(f)
        and seat_view.saved_on_or_after({"created": f.get("created") or f.get("modified")}, back_from)
        and (not began or doc_of(f)["saved"] <= began)
    ]
    return sorted(found, key=saved_key, reverse=True)[: look.BACK_EACH]


def _asked_back(matters: list[Matter], planned: list[tuple[str, str]], room: int) -> dict[str, list[str]]:
    """The earlier emails this run asks about, ``{matter id: [file ids]}``: the matters it reads a paper of, the one of
    the oldest paper first, until ``look.BACK_MOST`` or ``room`` is taken. The rest wait for the matter's next paper."""
    by_id, room, out = {m.id: m for m in matters}, min(room, look.BACK_MOST), {}
    for mid in dict.fromkeys(mid for mid, _ in planned):
        if got := [str(f["id"]) for f in by_id[mid].back[: max(0, room)]]:
            out[mid], room = got, room - len(got)
    return out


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
    prior = arrivals.cursor(WORK_KIND, mid, data=state)
    m = Matter(row, files, prior, moved=set(state_mod.moves(state).get(mid) or []))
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
    m.named = sorted((f for f in new if m.offer_paper(f)), key=saved_key)
    m.unnamed = sorted((f for f in new if not m.offer_paper(f) and readable(f)), key=saved_key)
    if m.named or m.unnamed:
        read_tabs(mid)  # the tabs the run decides against; a matter whose tabs do not read waits
    return m


__all__ = [
    "WORK_KIND",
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
