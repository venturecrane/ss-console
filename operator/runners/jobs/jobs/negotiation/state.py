"""The negotiation watch's state on the volume, and how a matter leaves it.

    <state>/arrivals/negotiation/manifest/<matter_id>.json
                          the matter's file cursor (``arrivals``)
    <state>/attempts.json {file id: failed reads, "held:<file id>": held retries}
    <state>/seed-quiet.json {matter id: [file ids whose offers enter quietly]}
    <state>/held.json     the rows a document's last try still held, for SMD
                          (``offer_check.remember``)
    <state>/retrying.json {matter id: {number, title, files: {file id: [notice keys sent]}}}
                          the firm's workspace route: documents kept new for a retry, and the
                          notices each already sent, so a matter that leaves Open is still
                          planned and a retry never emails the firm twice
    <state>/not-read.json {matter id: [file ids]} new files the workspace's run did not read
                          (their names are not offer-related and it did not add them)
    <state>/announced.json {matter id: {seeded, offers: [offer], read: [sha256]}} every offer the
                          firm was told of (or that was on the matter when this record began),
                          by the OFFER, and the bytes of every document decided to the end
                          (``announced``)

ONE NOTICE PER OFFER (2026-12-23). The firm was emailed twice about one offer on one
matter, four hours apart, after the offer had been declined: "was this offer already
announced?" was kept per document (a notice key holds the file id and the message
index, kept only while the document waits for a retry), so the same offer in a
second document (the firm's reply quoting it), a re-saved document or a re-read that
moved the message index was a new notice. ``announced.json`` keeps it per matter, by
the offer itself (``offer_key``): no file id, message index or modified stamp.

Older seats may still hold ``handled.json`` and ``read-kept.json`` (the seat's closed
route wrote them; nothing has since #4659). Nothing reads them: the next delivered run
removes them (``drop_legacy``) and the matter purge covers them until then.

Client data: matter ids, file ids and offer amounts. This directory is a
runtime layer of the seat's volume, removed with the seat ("gone means gone");
one matter is purged with ``python -m jobs.negotiation.state purge --matter
<id>`` and ``probe --matter <id>`` exits nonzero while anything still names it.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Any

from .. import arrivals
from . import rows as rows_mod

LANE = "negotiation"
STATE_ENV = "JOBS_NEGOTIATION_STATE_DIR"
ATTEMPTS = "attempts.json"
QUIET = "seed-quiet.json"
HELD = "held.json"
RETRYING = "retrying.json"
NOT_READ = "not-read.json"
ANNOUNCED = "announced.json"
#: Files the closed route wrote, read by nothing now: removed at the next delivered run (``drop_legacy``).
LEGACY = ("handled.json", "read-kept.json")
#: The prefix of a document's held-retry counter in ``attempts.json``.
HELD_KEY = "held:"
#: The prefix of a document's entry-retry counter in ``attempts.json``: a row the tab did not take.
WRITE_KEY = "write:"


def state_dir(override: str | Path | None = None) -> Path:
    """The lane's persistent state: an explicit directory, the lane's env, or
    ``<jobs data>/negotiation/state``."""
    if override:
        return Path(override)
    if os.environ.get(STATE_ENV):
        return Path(os.environ[STATE_ENV])
    return Path(os.environ.get(arrivals.DATA_ENV) or arrivals.DEFAULT_DATA_DIR) / "negotiation" / "state"


def load(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def dump(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    tmp.replace(path)


# ---- the offers the firm was told of, per matter -----------------------------------------
#: Two readings of one offer of the same side, class and amount whose own dates are this many days apart or
#: fewer are the same offer: a letter's printed date and the email that carried it differ by a day or two.
#: One a carrier makes again, for the same amount, more than this many days later is a new offer.
SAME_OFFER_DAYS = 7
_AMOUNT = re.compile(r"(?i)(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|m|mil|million)?\b")


def cls_of(kind: Any) -> str:
    """The offer's class for the record: a carrier's acceptance, a 998 offer, or any other figure (an offer,
    demand, counter or tender: what a re-read calls a first offer or a counter-offer moves with the tab)."""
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


def offer_key(side: str, kind: Any, amount: Any, date: Any) -> dict[str, Any]:
    """One offer as the record keeps it: whose (``theirs`` or ``ours``), its class, its amount in cents and
    its own date as the paper prints it (None when none reads). No file, message or stamp: the same offer in
    any document, any version, at any message index, is this one offer."""
    return {
        "side": "ours" if side == "ours" else "theirs",
        "cls": cls_of(kind),
        "cents": cents_of(amount),
        "date": rows_mod.real_date(str(date or "")[:10]),
    }


def same_offer(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two offer keys are one offer: the same side, class and amount, and their dates no more than
    ``SAME_OFFER_DAYS`` apart. A key with no readable date matches any date: an offer whose date cannot be
    told apart is never a second email."""
    if a.get("side") != b.get("side") or a.get("cls") != b.get("cls") or a.get("cents") != b.get("cents"):
        return False
    da, db = a.get("date"), b.get("date")
    if not da or not db:
        return True
    try:
        gap = abs((date.fromisoformat(da) - date.fromisoformat(db)).days)
    except ValueError:
        return True
    return gap <= SAME_OFFER_DAYS


def tab_offers(tabs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every offer the matter's Negotiation Details already hold, on any plaintiff's tab: each row's
    other-side figure (an acceptance when its note says so, a 998 when its note says so) and its demand."""
    out = []
    for t in tabs or []:
        rows = t.get("rows") or []
        for r in rows.values() if isinstance(rows, dict) else rows:
            if not isinstance(r, dict):
                continue
            note = str(r.get("note") or "").lower()
            if r.get("offer_amount") or r.get("offer_date"):
                kind = "acceptance" if "acceptance" in note else "998" if "998" in note else "offer"
                out.append(offer_key("theirs", kind, r.get("offer_amount"), r.get("offer_date")))
            if r.get("demand_amount"):
                out.append(
                    offer_key(
                        "ours", "998" if "998" in note else "demand", r.get("demand_amount"), r.get("demand_date")
                    )
                )
    return out


def announced(state: Path, matter_id: str) -> dict[str, Any]:
    """The matter's record: ``seeded`` (it has been through one run of this record), ``offers`` (each offer
    key the firm was told of, with the job that told it) and ``read`` (the sha256 of each document decided
    to the end, so its unchanged bytes are never read by a model again)."""
    got = load(state / ANNOUNCED, {})
    own = got.get(matter_id) if isinstance(got, dict) else None
    own = own if isinstance(own, dict) else {}
    offers = [o for o in own.get("offers") or [] if isinstance(o, dict)]
    read = [str(s) for s in own.get("read") or [] if isinstance(s, str)]
    return {"seeded": own.get("seeded") is True, "offers": offers, "read": read}


def record_announced(state: Path, matter_id: str, offers: list[dict[str, Any]], read: list[str], job: str) -> None:
    """Add this run's offers and decided documents to the matter's record, marked seeded. Set-like: an offer
    already kept, or a sha already kept, is not added again, so a repeated confirm writes the same record."""
    got = load(state / ANNOUNCED, {})
    got = got if isinstance(got, dict) else {}
    own = announced(state, matter_id)
    for o in offers:
        if not any(same_offer(o, k) for k in own["offers"]):
            own["offers"].append({**o, "job": job})
    own["read"] = sorted({*own["read"], *read})
    got[matter_id] = {"seeded": True, "offers": own["offers"], "read": own["read"]}
    dump(state / ANNOUNCED, got)


def drop_legacy(state: Path) -> None:
    """Remove the closed route's files, read by nothing (``LEGACY``)."""
    for name in LEGACY:
        (state / name).unlink(missing_ok=True)


# ---- one matter out ---------------------------------------------------------------


def _matter_files(state: Path, matter_id: str) -> set[str]:
    """The file ids the lane's state ties to the matter: its cursor, its legacy handled offers and its retries."""
    try:
        cur = arrivals.cursor(LANE, matter_id, data=state) or {}
    except arrivals.ArrivalsError:
        cur = {}
    handled = load(state / LEGACY[0], {})
    own = handled.get(matter_id) if isinstance(handled, dict) else None
    retry = load(state / RETRYING, {})
    kept = (retry.get(matter_id) or {}).get("files") if isinstance(retry, dict) else None
    return set(cur) | set(own or {}) | set(kept or {})


def purge_matter(state: Path, matter_id: str, dry_run: bool = False) -> dict[str, int]:
    """Remove one matter from the lane's state ("gone means gone"): its cursor,
    its quiet-seed list, its announced offers (and the legacy files' entries), its documents' attempt counters
    and the holds kept for SMD. Counts what was (or, with ``dry_run``, would
    be) removed; all zero means nothing names the matter."""
    fids = _matter_files(state, matter_id)
    out = {
        "cursor": 0, "quiet": 0, "announced": 0, "retrying": 0, "not_read": 0, "legacy": 0, "attempts": 0, "held": 0
    }  # fmt: skip
    cur = arrivals.lane_dir(LANE, state) / "manifest" / f"{matter_id}.json"
    if cur.is_file():
        out["cursor"] = 1
        if not dry_run:
            cur.unlink()
    for name, key in ((QUIET, "quiet"), (ANNOUNCED, "announced"), (RETRYING, "retrying"), (NOT_READ, "not_read"),
                      (LEGACY[0], "legacy"), (LEGACY[1], "legacy")):  # fmt: skip
        got = load(state / name, {})
        if isinstance(got, dict) and matter_id in got:
            out[key] = 1
            if not dry_run:
                dump(state / name, {k: v for k, v in got.items() if k != matter_id})
    attempts = load(state / ATTEMPTS, {})
    if isinstance(attempts, dict):
        drop = {
            k
            for k in attempts
            if k in fids or any(k.startswith(p) and k[len(p) :] in fids for p in (HELD_KEY, WRITE_KEY))
        }
        out["attempts"] = len(drop)
        if drop and not dry_run:
            dump(state / ATTEMPTS, {k: v for k, v in attempts.items() if k not in drop})
    held = load(state / HELD, [])
    if isinstance(held, list):
        keep = [h for h in held if not (h.get("matter_id") == matter_id or str(h.get("file_id")) in fids)]
        out["held"] = len(held) - len(keep)
        if out["held"] and not dry_run:
            dump(state / HELD, keep)
    return out


def main(argv: list[str] | None = None) -> int:
    """``python -m jobs.negotiation.state purge|probe --matter <id> [--state-dir D] [--dry-run]``.
    ``probe`` removes nothing and exits 1 while anything still names the matter."""
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="jobs.negotiation.state")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd, text in (("purge", "remove one matter from the negotiation watch's state"),
                      ("probe", "exit nonzero while the negotiation watch's state names the matter")):  # fmt: skip
        p = sub.add_parser(cmd, help=text)
        p.add_argument("--matter", required=True)
        p.add_argument("--state-dir", default=None)
        if cmd == "purge":
            p.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    probe = args.cmd == "probe"
    got = purge_matter(state_dir(args.state_dir), args.matter, dry_run=probe or args.dry_run)
    print(json.dumps(got), file=sys.stdout)
    return 1 if probe and any(got.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "ANNOUNCED",
    "LEGACY",
    "NOT_READ",
    "QUIET",
    "RETRYING",
    "SAME_OFFER_DAYS",
    "STATE_ENV",
    "WRITE_KEY",
    "announced",
    "cents_of",
    "cls_of",
    "drop_legacy",
    "main",
    "offer_key",
    "purge_matter",
    "record_announced",
    "same_offer",
    "state_dir",
    "tab_offers",
]
