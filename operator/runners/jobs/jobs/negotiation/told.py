"""What the firm was told, per matter: the offers it was emailed about, by the offer itself, and the bytes of every
document decided to the end (2026-12-23).

    <state>/announced/<matter>.json  {"seeded": bool,
                                      "offers": [{side, plaintiff, cls, cents, basis, date, at, on, job, pending,
                                                  notice?}],
                                      "read": {sha256: on}}

THE OFFER KEY. An offer is one offer when it is proven the same, never assumed: a missed offer (no email) is worse
than a doubled one, so where the record cannot prove two readings are one offer, the firm is told.

* ``side``: whose (``theirs`` or ``ours``); ``plaintiff``: the tab index it was made to, ``"all"`` for a joint
  offer to every plaintiff (one key), None when no one tab is proven (that matches only another None);
* ``cls``: a carrier's acceptance, a 998 offer, or any other figure;
* ``cents``: its amount; with no figure (``"policy limits"``), ``basis``, its stated words normalised. Two
  no-figure offers are one only when their bases are the same non-empty words; a figure and no figure never are;
* its date: ``date`` as the paper prints it, else ``at`` (an undated reading: its document's own saved date; an
  undated kept key: the day it was kept). Two keys are one only when their dates are ``SAME_OFFER_DAYS`` or fewer
  apart, so the same amount offered again later is a new offer; a key with no date of either kind matches nothing.

THE RECORD. A confirm takes each matter's lock (``locked``), checks the record, keeps its offers ``pending`` with
the notice it will send, sends, and only after the broker took the delivery marks them told (``mark_told``). A
pending offer another job left (its confirm ended without a delivery) is sent again by the next confirm
(``stale``), so a notice the delivery gate dropped is never kept as told. A record that cannot be read is never
written over: the matter waits and SMD is paged (``Unreadable``). Keys and shas older than ``KEEP_DAYS`` are
dropped at write.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import re
import time
from collections.abc import Iterator
from datetime import date, timedelta, timezone
from datetime import datetime as _dt
from pathlib import Path
from typing import Any

from . import rows as rows_mod, state as state_mod

#: Two readings of one offer whose dates are this many days apart or fewer are the same offer: a letter's
#: printed date and the email that carried it differ by a day or two. The same amount offered again later
#: (more than this many days) is a new offer, and the firm is told.
SAME_OFFER_DAYS = 7
#: A kept key or sha older than this many days is dropped at write: far beyond the window, a year of a matter.
KEEP_DAYS = 365
JOINT = "all"
_AMOUNT = re.compile(r"(?i)(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|m|mil|million)?\b")


class Unreadable(Exception):
    """A matter's record exists and cannot be read: it is never written over, and the matter waits."""


def today() -> str:
    return _dt.now(timezone.utc).date().isoformat()


def cls_of(kind: Any) -> str:
    """The offer's class: a carrier's acceptance, a 998 offer, or any other figure (an offer, demand, counter or
    tender: what a re-read calls a first offer or a counter-offer moves with the tab)."""
    k = str(kind or "").lower()
    if k == "acceptance":
        return "acceptance"
    return "998" if "998" in k else "figure"


def cents_of(amount: Any) -> int | None:
    """An amount in cents: a number of dollars, or a figure as the tab or a letter writes it ("$15,000.00",
    "15000", "15k"). None when there is none."""
    if isinstance(amount, bool):
        return None
    if isinstance(amount, (int, float)):
        return round(float(amount) * 100) if amount > 0 else None
    m = _AMOUNT.search(str(amount or ""))
    if m is None:
        return None
    try:
        v = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    unit = (m.group(2) or "").lower()
    v *= 1_000 if unit in ("k", "thousand") else 1_000_000 if unit else 1
    return round(v * 100) if v > 0 else None


def basis_of(amount: Any) -> str:
    """A no-figure amount's stated words, normalised ("Policy limits." -> "policy limits")."""
    if isinstance(amount, (int, float)) and not isinstance(amount, bool):
        return ""
    return " ".join(re.findall(r"[a-z0-9]+", str(amount or "").lower()))


def offer_key(side: str, kind: Any, amount: Any, day: Any, plaintiff: Any = 0, at: Any = None) -> dict[str, Any]:
    """One offer as the record keeps it (the module's "THE OFFER KEY"). No file, message or stamp: the same offer
    in any document, any version, at any message index, is this one offer."""
    cents = cents_of(amount)
    return {
        "side": "ours" if side == "ours" else "theirs",
        "plaintiff": plaintiff if plaintiff == JOINT or plaintiff is None else int(plaintiff),
        "cls": cls_of(kind),
        "cents": cents,
        "basis": basis_of(amount) if cents is None else "",
        "date": rows_mod.real_date(str(day or "")[:10]),
        "at": rows_mod.real_date(str(at or "")[:10]),
    }


def _when(k: dict[str, Any]) -> date | None:
    for f in ("date", "at"):
        try:
            if k.get(f):
                return date.fromisoformat(str(k[f]))
        except ValueError:
            continue
    return None


def same_offer(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two offer keys are proven one offer (the module's "THE OFFER KEY")."""
    if any(a.get(f) != b.get(f) for f in ("side", "plaintiff", "cls", "cents")):
        return False
    if a.get("cents") is None and (not a.get("basis") or a.get("basis") != b.get("basis")):
        return False
    if not (a.get("date") or a.get("at")) or not (b.get("date") or b.get("at")):
        # An undated tab row proves nothing about a dated offer: it is the same offer only as another offer
        # no paper dates, whatever day the run is.
        return not a.get("date") and not b.get("date")
    da, db = _when(a), _when(b)
    return da is not None and db is not None and abs((da - db).days) <= SAME_OFFER_DAYS


def tab_offers(tabs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every offer the matter's Negotiation Details hold, each under its own tab's plaintiff (a row with the
    joint note under ``"all"``): each row's other-side figure (an acceptance or a 998 when its note says so) and
    its demand. A row with no date is kept undated: it matches only an offer no paper dates."""
    out = []
    for t in tabs or []:
        rows = t.get("rows") or []
        pidx = int(t.get("plaintiff_index") or 0)
        for r in rows.values() if isinstance(rows, dict) else rows:
            if not isinstance(r, dict):
                continue
            raw = str(r.get("note") or "")
            note = raw.lower()
            who = JOINT if raw.startswith("Joint, all plaintiffs.") else pidx
            if r.get("offer_amount") or r.get("offer_date"):
                kind = "acceptance" if "acceptance" in note else "998" if "998" in note else "offer"
                out.append(offer_key("theirs", kind, r.get("offer_amount"), r.get("offer_date"), who))
            if r.get("demand_amount"):
                kind = "998" if "998" in note else "demand"
                out.append(offer_key("ours", kind, r.get("demand_amount"), r.get("demand_date"), who))
    return out


# ---- the record --------------------------------------------------------------------------------------------


def path(state: Path, matter_id: str) -> Path:
    return state_mod.record_path(state, matter_id)


def announced(state: Path, matter_id: str) -> dict[str, Any]:
    """The matter's record: ``seeded``, ``offers`` (each kept key, told or pending) and ``read`` (the shas of
    each document decided to the end). None kept yet: an empty, unseeded record. Raises ``Unreadable``."""
    p = path(state, matter_id)
    if not p.exists():
        return {"seeded": False, "offers": [], "read": [], "_read": {}}
    try:
        got = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Unreadable(f"{p.name}: {type(exc).__name__}") from exc
    if not _shaped(got):
        raise Unreadable(f"{p.name}: not a record")
    offers = list(got["offers"])
    return {"seeded": got.get("seeded") is True, "offers": offers, "read": sorted(got["read"]), "_read": got["read"]}


def _shaped(got: Any) -> bool:
    """A record as ``_write`` writes it, every field the right type: anything else is read as unreadable."""
    if not isinstance(got, dict) or not isinstance(got.get("offers"), list) or not isinstance(got.get("read"), dict):
        return False
    if not isinstance(got.get("seeded", False), bool) or not all(isinstance(v, str) for v in got["read"].values()):
        return False
    text = (type(None), str)
    for o in got["offers"]:
        if (
            not isinstance(o, dict)
            or not isinstance(o.get("cents"), (type(None), int))
            or isinstance(o.get("cents"), bool)
        ):
            return False
        if not all(isinstance(o.get(f), text) for f in ("side", "cls", "basis", "date", "at", "on", "job")):
            return False
        if not isinstance(o.get("plaintiff"), (type(None), int, str)) or not isinstance(
            o.get("notice"), (type(None), dict)
        ):
            return False
    return True


def digest(state: Path, matter_id: str) -> str:
    """The sha256 of the matter's record file as it stands ("" when there is none): an unreadable record pages
    SMD once per version of its bytes."""
    try:
        return hashlib.sha256(path(state, matter_id).read_bytes()).hexdigest()
    except OSError:
        return ""


def readable(state: Path, matter_id: str) -> bool:
    try:
        announced(state, matter_id)
    except Unreadable:
        return False
    return True


#: How long a confirm waits for a matter's lock before it leaves that matter for the next run (seconds).
LOCK_WAIT_SECONDS = 120.0


@contextlib.contextmanager
def locked(state: Path, matter_ids: list[str], wait: float | None = None) -> Iterator[set[str]]:
    """Each matter's record held by this confirm alone, from its check to its mark (taken in id order). Yields
    the matters it holds: one another confirm still holds after ``wait`` seconds is left out, and this confirm
    writes, records and sends nothing on it; the next run tries it again."""
    limit = LOCK_WAIT_SECONDS if wait is None else wait
    got: set[str] = set()
    with contextlib.ExitStack() as stack:
        for mid in sorted(set(matter_ids)):
            p = path(state, mid)
            p.parent.mkdir(parents=True, exist_ok=True)
            fh = stack.enter_context(open(p.with_name(f".{p.name}.lock"), "a+", encoding="utf-8"))
            if _take(fh.fileno(), limit):
                stack.callback(fcntl.flock, fh.fileno(), fcntl.LOCK_UN)
                got.add(mid)
        yield got


def _take(fd: int, limit: float) -> bool:
    end = time.monotonic() + limit
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= end:
                return False
            time.sleep(0.05)


def _write(state: Path, matter_id: str, rec: dict[str, Any], on: str) -> None:
    """The record written whole (atomic replace), its keys and shas older than ``KEEP_DAYS`` dropped."""
    cut = (date.fromisoformat(on) - timedelta(days=KEEP_DAYS)).isoformat()
    offers = [o for o in rec["offers"] if str(o.get("on") or on) >= cut]
    read = {s: d for s, d in rec["_read"].items() if str(d) >= cut}
    state_mod.dump(path(state, matter_id), {"matter_id": matter_id, "seeded": True, "offers": offers, "read": read})


def record(
    state: Path,
    matter_id: str,
    offers: list[dict[str, Any]],
    read: list[str],
    job: str,
    on: str | None = None,
    delivered: Any = None,
) -> None:
    """Add this confirm's offers (each with the notice it sends, kept ``pending``, or none for a seeded one) and
    decided documents. An offer this job already keeps is replaced (a repeated confirm writes the same record); a
    seeded offer already kept is not added again. Another job's pending offer is marked told when that job's
    delivery was taken (``delivered(job)``), else dropped: this confirm sends it again (``stale``). Call inside
    ``locked``."""
    on = on or today()
    rec = announced(state, matter_id)
    took = delivered or (lambda _job: False)
    mine = [o for o in rec["offers"] if o.get("job") == job]
    keep = []
    for o in rec["offers"]:
        if o.get("job") == job:
            continue
        if o.get("pending"):
            if not took(o.get("job")):
                continue
            o = {k: v for k, v in o.items() if k not in ("pending", "notice")}
        keep.append(o)
    for o in offers:
        notice = o.get("notice")
        key = {k: v for k, v in o.items() if k not in ("notice", "job", "pending", "on")}
        if notice is None and any(same_offer(key, k) for k in keep):
            continue
        old = next((k for k in mine if same_offer(key, k)), None)
        kept = {**key, "at": key.get("at"), "on": (old or {}).get("on") or on, "job": job}
        if notice is not None and (old is None or old.get("pending")):
            kept.update(pending=True, notice=notice)
        keep.append(kept)
    rec["offers"] = keep
    rec["_read"] = {**rec["_read"], **{s: rec["_read"].get(s) or on for s in read}}
    _write(state, matter_id, rec, on)


def mark_told(state: Path, matter_id: str, job: str) -> None:
    """This job's pending offers marked told, their notice text dropped: the broker took the delivery. Call
    inside ``locked``."""
    rec = announced(state, matter_id)
    if not any(o.get("job") == job and o.get("pending") for o in rec["offers"]):
        return
    rec["offers"] = [
        {k: v for k, v in o.items() if k not in ("pending", "notice")} if o.get("job") == job else o
        for o in rec["offers"]
    ]
    _write(state, matter_id, rec, today())


def stale(rec: dict[str, Any], job: str, delivered: Any) -> list[dict[str, Any]]:
    """The pending offers another job left that its confirm never delivered (``delivered(job)`` false): sent
    again by this one."""
    return [
        o
        for o in rec["offers"]
        if o.get("pending") and o.get("job") != job and isinstance(o.get("notice"), dict) and not delivered(o["job"])
    ]


def pending_matters(state: Path) -> list[str]:
    """The matters whose record keeps a pending offer: the next confirm visits each, in the plan or not."""
    d = state / state_mod.ANNOUNCED
    out = []
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            got = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(got, dict) and any(isinstance(o, dict) and o.get("pending") for o in got.get("offers") or []):
            mid = got.get("matter_id")
            if isinstance(mid, str):
                out.append(mid)
    return out


__all__ = [
    "JOINT",
    "KEEP_DAYS",
    "SAME_OFFER_DAYS",
    "Unreadable",
    "announced",
    "basis_of",
    "cents_of",
    "cls_of",
    "LOCK_WAIT_SECONDS",
    "digest",
    "locked",
    "mark_told",
    "offer_key",
    "path",
    "pending_matters",
    "readable",
    "record",
    "same_offer",
    "stale",
    "tab_offers",
    "today",
]
