"""What the seat shows the firm's workspace for one negotiation watch run, and reads again before it writes:
the matters, their tabs and who is known on them, and each document to read with its text (``doc_text``).
Read only. Two ways to choose the documents:

* A RUN (``task_view``): the slot's new files by each matter's cursor (``scan``): the offer papers,
  at most ``scan.MAX_DOCS``, and the other new emails, for a look alone (``look``), at most ``look.MOST``.
* GIVEN DOCUMENTS (``given_view``), for a hold-and-check run only, with no task: exactly the files named
  (``--files``), or every file the kind's state holds for SMD or keeps new (``--held``: ``held.json`` and
  ``retrying.json``), each with its matter, oldest first, no cap. Nothing about the slot's cursor is read
  or moved.
* THE HELD INDEX (``held_index``, ``--held --ids-only``): the same held set from the kind's state alone,
  each file's id, its matter and its failed reads, with nothing fetched from Smokeball. A hold-and-check pages
  the held set from it, ``--files`` a slot at a time: every held document fetched and read in one call ran
  past the seat call's timeout on a held set of unknown size (2026-12-13).

With each matter that has a document to read go its EARLIER papers: its other offer papers (named for an offer, or
emails a look said move money) saved in the last ``EARLIER_DAYS`` days, the newest first, then the emails saved near a
document to read and the short papers saved near it (``select.near``: one may be what sent it), then those saved near an
earlier email a look said moves money, at most ``EARLIER_MOST`` in all, so the readers see the whole negotiation (the
demand an offer answers). They are never new, whatever this run made of them. One that cannot be read is left out, and so
is a paper that rides only for when it was saved and has no text, or more than ``select.NEAR_CHARS`` of it.

And, of a matter with a document to read, its EARLIER EMAILS NOBODY EVER LOOKED AT (``scan.Matter.back``: saved before
looks began) are asked the look's question in the same run, and short papers saved beside them ride with them. The
plan's ``back`` is a list, matter by matter, each matter's emails first, newest first, then its papers, nearest first::

    {"file_id", "matter_id", "name", "ext", "saved", "sha256", "text", "scan", "transcriptions",   # as in ``earlier``
     "when": ["<file id>", ...],   # in front of the readers, as an earlier paper, when ANY of these was answered yes
     "look": "<text>"}             # an email only: what the look is asked about it; ``when`` is then its own id alone

An entry with no ``look`` is a paper and is never asked about; its ``when`` are ids of emails in the same list. An id
in ``back`` is in no other list of the plan. ``look_left_micros`` is a whole number, 0 or more: what the day's looks may
still cost (``look.DAY_MICROS`` less what the runs already delivered today paid), new emails and earlier ones together.

``seen`` is a digest of what the workspace's reads rest on (the documents, new and earlier, their bytes'
hashes, the tabs of their matters, and ``back``): the seat writer works the run out again and writes nothing when it differs. The
emails looked at are not in it: nothing is entered from a look.
"""

from __future__ import annotations

import datetime as dt
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Any

from .. import arrivals, hand_delivery
from ..workspace_plan import PlanRefused
from ..workspace_write import Transient
from . import doc_text, look, messages, plan_budget, quotes, scan as scan_mod, seat_view, state as state_mod
from .select import EMAILS, NEAR, NEAR_CHARS, extension, near, saved_at
from .votes import ASKS, READERS

EARLIER_DAYS, EARLIER_MOST = 60, 20


def _log(msg: str) -> None:
    print(msg, file=sys.stderr)


@dataclass
class View:
    """One run's documents and what they are read against."""

    #: Every matter looked at, by id.
    matters: dict[str, scan_mod.Matter]
    tabs: dict[str, list[dict[str, Any]]]
    #: The documents to read, oldest saved first: (matter id, file id).
    planned: list[tuple[str, str]]
    #: Each planned document as the seat reads it (``doc_text.read``), or ``{"unreadable": code, ...}``.
    docs: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Each planned matter's earlier papers, as read, in the order of ``_earlier_ids``.
    earlier: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: How many earlier papers gave no text at all, so ``earlier`` does not hold them.
    unopened: int = 0
    #: What is known of each planned matter (``seat_view.Known``), for the readers.
    known: dict[str, dict[str, Any]] = field(default_factory=dict)
    left: int = 0
    #: The emails to look at, each as ``docs`` holds a document, in the order they are asked about.
    emails: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Of those not fetched for now, the ones past their tries (``gone``).
    spent: set[str] = field(default_factory=set)
    #: The plan's ``back``, as printed (the module's docstring), and what the day's looks may still cost.
    back: list[dict[str, Any]] = field(default_factory=list)
    look_left: int = 0
    #: The earlier emails that can never be opened: nothing to ask, and each would hold one of its matter's places.
    back_gone: set[str] = field(default_factory=set)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    #: Given file ids no matter looked at holds (``given_view``).
    not_found: list[str] = field(default_factory=list)

    @property
    def gone(self) -> set[str]:
        """The emails to look at that are let go unread: never to be opened, or past their tries."""
        lost = (fid for fid, d in self.emails.items() if d.get("unreadable") not in (None, look.FOR_NOW))
        return self.spent | set(lost)

    @property
    def seen(self) -> str:
        mids = sorted({mid for mid, _ in self.planned})
        back = {"back": [[d["file_id"], d["sha256"]] for d in self.back]} if self.back else {}
        return hand_delivery.digest(
            {
                "planned": [fid for _, fid in self.planned],
                "sha": {fid: d.get("sha256") or d.get("unreadable") for fid, d in sorted(self.docs.items())},
                "earlier": {mid: [d["sha256"] for d in self.earlier.get(mid) or []] for mid in mids},
                "tabs": {mid: scan_mod.tabs_digest(self.tabs.get(mid) or []) for mid in mids},
                **back,
            }
        )


def statuses_of(env: dict[str, Any]) -> tuple[str, ...]:
    got = env.get("matter_statuses") or ["Open"]
    return tuple(str(s).strip() for s in got if str(s).strip())


def reader(
    seat: Any,
    env: dict[str, Any],
    ck: plan_budget.Checkpoint | None = None,
    pace: plan_budget.Pace | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], Callable[[str], list[dict[str, Any]]]]:
    """The tabs read so far, and the reader that fills them (each matter's tabs read once; with ``ck``, read
    back from the task's kept reads first, and kept)."""
    layout = seat_view.bind_layout(seat, str(env.get("negotiation_design") or "") or None)
    tabs: dict[str, list[dict[str, Any]]] = {}
    ck = ck or plan_budget.Checkpoint(None)
    pace = pace or plan_budget.Pace(None, emit=lambda _line: None)

    def read_tabs(mid: str) -> list[dict[str, Any]]:
        if mid not in tabs:
            tabs[mid] = ck.memo("tabs", mid, lambda: pace.step("tabs", lambda: seat_view.tabs(layout, seat, mid, _log)))
        return tabs[mid]

    return tabs, read_tabs


def read_doc(seat: Any, m: scan_mod.Matter, fid: str, scratch: Path) -> dict[str, Any]:
    f = next(x for x in m.files if str(x.get("id")) == fid)
    try:
        return doc_text.read(seat, m.id, f, scratch, doc_text.store_root())
    except doc_text.Unreadable as exc:
        return {**scan_mod.doc_of(f), "matter_id": m.id, "unreadable": str(exc) or "unreadable"}


def _seed(raw: Any) -> dt.datetime | None:
    """The slot's seed date: a matter the watch never saw has its files saved before it taken as handled; none
    given takes every file present so. One that cannot be read is a refusal, never a guess."""
    if raw in (None, ""):
        return None
    try:
        when = dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        raise PlanRefused("seed_unusable", "seed_saved_before must be an ISO UTC timestamp") from None
    if when.tzinfo is None:
        raise PlanRefused("seed_unusable", "seed_saved_before must carry its timezone")
    return when.astimezone(dt.timezone.utc)


def _earlier_ids(m: scan_mod.Matter, planned: set[str]) -> list[str]:
    since = now() - dt.timedelta(days=EARLIER_DAYS)
    new = planned | {str(f["id"]) for f in m.named}
    found = [
        f
        for f in m.files
        if str(f["id"]) not in new
        and m.offer_paper(f)
        and seat_view.saved_on_or_after({"created": f.get("created") or f.get("modified")}, since)
    ]
    found.sort(key=scan_mod.saved_key, reverse=True)
    # After the offer papers: past a limit, here or at the readers, what was saved beside one goes first.
    for anchors in ([f for f in m.files if str(f["id"]) in planned], [f for f in found if str(f["id"]) in m.moved]):
        found += [f for f in near(m.files, anchors) if str(f["id"]) not in new]
    return list(dict.fromkeys(str(f["id"]) for f in found))[:EARLIER_MOST]


def _beside(m: scan_mod.Matter, fid: str) -> bool:
    """A paper here only for when it was saved (``select.near``): no email, and nothing says it is of an offer."""
    f = next(x for x in m.files if str(x["id"]) == fid)
    return extension(f) not in EMAILS and not m.offer_paper(f)


def _rides(m: scan_mod.Matter, d: dict[str, Any]) -> bool:
    """Whether an earlier paper, as read, is put in front of the readers (the module's docstring)."""
    if "unreadable" in d or not _beside(m, d["file_id"]):
        return "unreadable" not in d
    return len(d["text"]) <= NEAR_CHARS and bool(messages.clean_body(d["text"].splitlines()))


def _back(v: View, m: scan_mod.Matter, others: set[str], read: Callable[[str], dict[str, Any]]) -> None:
    """One matter's part of the plan's ``back`` (the module's docstring). ``others``: the ids this run has elsewhere, in
    front of its readers already or to be read as new later. At most ``look.BACK_NEAR`` papers ride; one that does not
    is none of them, and at most ``EARLIER_MOST`` are opened to find them."""
    emails = [f for f in m.back if str(f["id"]) not in others]
    had = [(f, read(str(f["id"]))) for f in emails]
    got = [(f, d) for f, d in had if "unreadable" not in d]
    v.back_gone |= {d["file_id"] for _f, d in had if d.get("unreadable") not in (None, look.FOR_NOW)}
    v.back += [{**d, "when": [d["file_id"]], "look": look.item(d["text"])} for _f, d in got]
    papers = [f for f in near(m.files, (f for f, _d in got)) if str(f["id"]) not in others]
    beside = [f for f in papers if _beside(m, str(f["id"]))][:EARLIER_MOST]
    opened = ((p, read(str(p["id"]))) for p in beside)  # one at a time: none is read once enough ride
    for p, d in islice((x for x in opened if _rides(m, x[1])), look.BACK_NEAR):
        at = saved_at(p)
        when = [str(f["id"]) for f, _d in got if at and (t := saved_at(f)) and abs(t - at) <= NEAR]
        v.back.append({**d, "when": when})


def _read_softly(seat: Any, m: scan_mod.Matter, fid: str, scratch: Path) -> dict[str, Any]:
    """One earlier paper, or one email to look at; one that cannot be read, now or ever, is only marked so: it never
    stops a run."""
    try:
        return read_doc(seat, m, fid, scratch)
    except Transient as exc:
        if plan_budget.spent(exc):
            raise
        return {"file_id": fid, "unreadable": look.FOR_NOW}


def _fill(
    v: View,
    seat: Any,
    scratch: Path,
    ck: plan_budget.Checkpoint | None = None,
    pace: plan_budget.Pace | None = None,
    known: bool = True,
    back: plan_budget.Checkpoint | None = None,
    emails: Iterable[tuple[str, str]] = (),
) -> View:
    """Each planned document and its matter's earlier papers read and, for the readers, what is ``known`` of each
    planned matter, read back from ``ck`` first and kept there (a document read as unreadable is kept as such:
    the same file gives the same answer). ``back``: where the earlier papers and the emails to look at are read back
    from. Those are read last, and the earlier emails nobody ever looked at after them all, so they never hold a paper
    back."""
    ck = ck or plan_budget.Checkpoint(None)
    back = back or ck
    pace = pace or plan_budget.Pace(None, emit=lambda _line: None)
    for k, (mid, fid) in enumerate(v.planned, 1):
        v.docs[fid] = ck.memo(
            "docs",
            fid,
            lambda mid=mid, fid=fid: pace.step("docs", lambda: read_doc(seat, v.matters[mid], fid, scratch)),
        )
        pace.line("docs", k=k, of=len(v.planned))
    mids, new = sorted({mid for mid, _ in v.planned}), {fid for _, fid in v.planned}
    emails = list(emails)
    looked_at = {fid for _, fid in emails}

    def softly(m: scan_mod.Matter, fid: str) -> dict[str, Any]:
        return back.memo("docs", fid, lambda: pace.step("docs", lambda: _read_softly(seat, m, fid, scratch)))

    others: dict[str, set[str]] = {}
    for mid in mids:
        m = v.matters[mid]
        ids = back.memo("earlier", mid, lambda m=m: _earlier_ids(m, new))
        others[mid] = {*ids, *new, *(str(f["id"]) for f in m.named)}
        got = [softly(m, fid) for fid in ids]
        v.earlier[mid] = [d for d in got if _rides(m, d)]
        v.unopened += sum(
            "unreadable" in d and d["file_id"] not in looked_at and not _beside(m, d["file_id"]) for d in got
        )
    for mid in mids if known else ():
        v.known[mid] = ck.memo(
            "known",
            mid,
            lambda mid=mid: pace.step("other", lambda: seat_view.known(seat, mid, _log).to_json()),
        )
    for mid, fid in emails:
        v.emails[fid] = softly(v.matters[mid], fid)
    for mid in dict.fromkeys(mid for mid, _ in v.planned):
        _back(v, v.matters[mid], others[mid], lambda fid, mid=mid: softly(v.matters[mid], fid))
    return v


def task_view(
    work_kind: Any,
    env: dict[str, Any],
    seat: Any,
    scratch: Path,
    ck: plan_budget.Checkpoint | None = None,
    pace: plan_budget.Pace | None = None,
) -> View:
    """A run: the slot's new files by each matter's cursor. ``ck``: the task's kept reads (``plan_budget``).
    Written (the plan read), every read is kept and read back. Read only (the seat writer, ``write`` False),
    the open matters, the listings, the tabs of matters it does not plan and the earlier papers are read back,
    and what its "same run" check rests on is read FRESH: each planned document and its matter's tabs."""
    cutoff = _seed(env.get("seed_saved_before"))
    tabs, read_tabs = reader(seat, env, ck, pace)
    state = state_mod.state_dir(getattr(work_kind, "state_dir", None))
    left = max(0, look.DAY_MICROS - state_mod.look_spent(state, today()))
    back_from = now() - dt.timedelta(days=EARLIER_DAYS) if left else None
    try:
        got = scan_mod.scan(seat, state, statuses_of(env), cutoff, read_tabs, _log, ck, pace, back_from)
    except Exception as exc:
        if plan_budget.spent(exc):
            raise
        raise Transient(f"the firm's open matters could not be listed now ({type(exc).__name__})") from exc
    v = View({m.id: m for m in got.matters}, tabs, got.planned, left=got.left, skipped=got.skipped, look_left=left)
    if ck is not None and ck.root is not None and not ck.write:
        refresh_tabs(v, seat, env, {mid for mid, _ in v.planned})
        _fill(v, seat, scratch, known=False, back=ck, emails=got.emails)
    else:
        _fill(v, seat, scratch, ck, pace, emails=got.emails)
    tries = state_mod.load(state / state_mod.ATTEMPTS, {})
    v.spent = {
        fid
        for fid, d in v.emails.items()
        if d.get("unreadable") == look.FOR_NOW and int(tries.get(fid) or 0) + 1 >= scan_mod.MAX_ATTEMPTS
    }
    return v


def refresh_tabs(v: View, seat: Any, env: dict[str, Any], mids: set[str]) -> None:
    """The tabs of ``mids`` read fresh into ``v`` (the seat writer, over a view read back from a checkpoint)."""
    _, fresh = reader(seat, env)
    for mid in sorted(mids):
        v.tabs[mid] = fresh(mid)


def held_ids(state: Path) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """The files the kind's state keeps for SMD (``held.json``) or keeps new (``retrying.json``), and the
    matters ``held.json`` names for them."""
    held = state_mod.load(state / state_mod.HELD, [])
    rows = {
        fid: h
        for h in (held if isinstance(held, list) else [])
        if isinstance(h, dict)
        for fid in state_mod.held_files(h)
    }
    kept = [str(f) for k in scan_mod.retrying(state).values() if isinstance(k, dict) for f in k.get("files") or {}]
    return list(dict.fromkeys([*rows, *kept])), rows


def held_index(state: Path) -> list[dict[str, Any]]:
    """The held set (``held_ids``) from the kind's state alone, nothing fetched: each file's id, its matter
    (``held.json``'s, else the matter ``retrying.json`` keeps it under, else "" when the state names none)
    and its failed reads, in the state's order."""
    ids, rows = held_ids(state)
    attempts = state_mod.load(state / state_mod.ATTEMPTS, {})
    attempts = attempts if isinstance(attempts, dict) else {}
    kept_on = {
        str(fid): str(mid)
        for mid, kept in scan_mod.retrying(state).items()
        if isinstance(kept, dict)
        for fid in (kept.get("files") or {})
    }
    out = []
    for fid in ids:
        h = rows.get(fid) or {}
        out.append(
            {
                "file_id": fid,
                "matter_id": str(h.get("matter_id") or kept_on.get(fid) or ""),
                "held": fid in rows,
                "attempts": int(attempts.get(fid) or 0),
            }
        )
    return out


def given_view(
    work_kind: Any, env: dict[str, Any], seat: Any, scratch: Path, ids: list[str] | None, known: bool = True
) -> View:
    """Exactly the files named (``ids``), or with None every file the kind's state holds or retries; each
    found on its matter, oldest saved first, no cap."""
    state = state_mod.state_dir(getattr(work_kind, "state_dir", None))
    held_rows: dict[str, dict[str, Any]] = {}
    if ids is None:
        ids, held_rows = held_ids(state)
    try:
        rows = {str(m["id"]): m for m in arrivals.open_matters(seat, statuses_of(env))}
    except Exception as exc:
        raise Transient(f"the firm's open matters could not be listed now ({type(exc).__name__})") from exc
    for h in held_rows.values():
        mid = str(h.get("matter_id") or "")
        rows.setdefault(mid, {"id": mid, "number": str(h.get("matter_number") or ""), "title": ""})
    for mid, kept in scan_mod.retrying(state).items():
        rows.setdefault(
            mid, {"id": mid, "number": str(kept.get("number") or ""), "title": str(kept.get("title") or "")}
        )
    tabs, read_tabs = reader(seat, env)
    want, found, matters, skipped = set(ids), [], {}, []
    for mid, row in rows.items():
        if not want - {str(f["id"]) for _, f in found}:
            break
        try:
            files = arrivals.list_files(seat, mid)
            hits = [f for f in files if str(f.get("id")) in want and not f.get("deleted")]
            if hits:
                read_tabs(mid)
        except Exception as exc:  # noqa: BLE001 - a matter that cannot be read waits; its files are reported not found
            skipped.append((mid, type(exc).__name__))
            continue
        if hits:
            cursor, moved = arrivals.cursor(scan_mod.WORK_KIND, mid, data=state), state_mod.moves(state).get(mid) or []
            matters[mid] = scan_mod.Matter(row, files, cursor, moved=set(moved))
            found += [(mid, f) for f in hits]
    found.sort(key=lambda x: scan_mod.saved_key(x[1]))
    planned = [(mid, str(f["id"])) for mid, f in found]
    missing = sorted(want - {fid for _, fid in planned})
    v = View(matters, tabs, planned, skipped=skipped, not_found=missing)
    return _fill(v, seat, scratch, known=known)


def env_of_seat(work_kind: Any) -> dict[str, Any]:
    """What a run's envelope would carry, from the broker's root view (``negotiation_task_status``
    ``settings``), for a hold-and-check run that has no task."""
    return {**work_kind.broker.settings(), "seed_saved_before": ""}


def in_order(tabs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A matter's tabs in the order the readers number them, from 1 (``shown``), and code counts them."""
    return sorted(tabs, key=lambda t: int(t.get("plaintiff_index") or 0))


def shown(tabs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tabs as the readers see them: each numbered from 1, its rows numbered as the firm sees them."""
    return [
        {
            "tab": n,
            "name": str(t.get("name") or ""),
            "rows": [{**r, "row": int(r["row"]) + 1} for r in t.get("rows") or []],
        }
        for n, t in enumerate(in_order(tabs), start=1)
    ]


def _other_matters(v: View, mid: str) -> list[dict[str, str]]:
    """The other open matters that share a client with ``mid``: the client's name alone then says nothing."""
    mine = set(v.matters[mid].row.get("client_ids") or [])
    return [
        {"number": str(m.row.get("number") or ""), "title": str(m.row.get("title") or "")}
        for other, m in v.matters.items()
        if other != mid and mine & set(m.row.get("client_ids") or [])
    ]


def to_json(v: View, firm: quotes.Firm) -> dict[str, Any]:
    """The plan the workspace works from."""
    mids = [mid for mid in v.matters if any(p == mid for p, _ in v.planned)]
    new = [v.docs[fid] for _, fid in v.planned]
    earlier = [d for mid in mids for d in v.earlier.get(mid) or []]
    return {
        #: The instructions this seat decides on, which the workspace reads with and its record names, and how
        #: many readers each matter gets.
        "asks": ASKS,
        "readers": READERS,
        "seen": v.seen,
        "planned": [fid for _, fid in v.planned],
        "max_docs": scan_mod.MAX_DOCS,
        "left": v.left,
        "documents": new,
        "earlier": earlier,
        #: The emails to ask about, each as the look is given it (``look.item``), and how many new ones wait past them.
        "emails": [{"file_id": fid, "text": look.item(d["text"])} for fid, d in v.emails.items() if "text" in d],
        "emails_waiting": sum(len(m.emails) for m in v.matters.values()) - len(v.emails),
        "back": v.back,
        "look_left_micros": v.look_left,
        #: Of the papers, how many give no text or have a page or attachment without any, and the emails let go
        #: unread: the run's ending line.
        "not_read": len(v.gone)
        + v.unopened
        + sum("unreadable" in d or doc_text.as_doc(d).unread for d in new)
        + sum(doc_text.as_doc(d).unread for d in earlier if not _beside(v.matters[d["matter_id"]], d["file_id"])),
        "matters": [
            {
                "matter_id": mid,
                "number": str(v.matters[mid].row.get("number") or ""),
                "title": str(v.matters[mid].row.get("title") or ""),
                "seed": v.matters[mid].seed,
                "tabs": shown(v.tabs.get(mid) or []),
                "known": {**(v.known.get(mid) or seat_view.Known().to_json()), "other_matters": _other_matters(v, mid)},
            }
            for mid in mids
        ],
        "firm": {"domains": sorted(firm.domains), "names": list(firm.names)},
        "not_found": v.not_found,
        "skipped": len(v.skipped),
    }


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def today() -> str:
    return dt.date.today().isoformat()


__all__ = [
    "View",
    "env_of_seat",
    "given_view",
    "held_ids",
    "held_index",
    "in_order",
    "task_view",
    "read_doc",
    "refresh_tabs",
    "shown",
    "statuses_of",
    "to_json",
    "today",
]
