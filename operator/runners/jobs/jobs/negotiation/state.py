"""The negotiation watch's state on the volume, and how a matter leaves it.

    <state>/arrivals/negotiation/manifest/<matter_id>.json
                          the matter's file cursor (``arrivals``)
    <state>/attempts.json {file id: failed reads, "held:<instructions>:<file id>": held retries}
    <state>/seed-quiet.json {matter id: [file ids whose offers enter quietly]}
    <state>/held.json     the rows a document's last try still held, for SMD
                          (``offer_check.remember``)
    <state>/handled.json  {matter id: {file id: [offers already handled]}}
    <state>/retrying.json {matter id: {number, title, files: {file id: [notice keys sent]}}}
                          the firm's workspace route: documents kept new for a retry, and the
                          notices each already sent, so a matter that leaves Open is still
                          planned and a retry never emails the firm twice
    <state>/not-read.json {matter id: [file ids]} new files the workspace's run did not read
                          (their names are not offer-related and it did not add them)
    <state>/read-kept.json {matter id: {file id: {sha, events}}} a document's read, kept while
                          the document stays new for a retry: an unchanged document is not
                          read again (``kept_read``); the entry goes when its cursor moves on

HANDLED OFFERS (2026-12-04). A document one of whose rows the pre-write check
held stays NEW and is read again next run, up to three times. Every other offer
in it was already entered or already announced on the first read, so without a
record of them each retry planned them again and emailed the firm "New offer on
matter ..." once per run (an offer not entered: three identical emails), and an
offer first entered with its date only was entered a second time when a re-read
confirmed its amount. ``handled.json`` records, per document, each offer the
run entered or announced (its kind, side, amount, date); a retry plans only the
events that are not in it. The entry goes when the document's cursor moves on.

Client data: matter ids, file ids and offer amounts. This directory is a
runtime layer of the seat's volume, removed with the seat ("gone means gone");
one matter is purged with ``python -m jobs.negotiation.state purge --matter
<id>`` and ``probe --matter <id>`` exits nonzero while anything still names it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .. import arrivals
from . import rows as rows_mod
from .named import ASKS

LANE = "negotiation"
STATE_ENV = "JOBS_NEGOTIATION_STATE_DIR"
ATTEMPTS = "attempts.json"
QUIET = "seed-quiet.json"
HELD = "held.json"
HANDLED = "handled.json"
RETRYING = "retrying.json"
NOT_READ = "not-read.json"
READ_KEPT = "read-kept.json"
_HELD = "held:"


def held_key(fid: str) -> str:
    """A document's held-retry counter in ``attempts.json``. It names the instructions its reads answered
    (``named.ASKS``), so tries counted under older ones are never carried on: the document gets its three
    tries afresh, and the next run is not its last."""
    return f"{_HELD}{ASKS}:{fid}"


def held_file(key: Any) -> str | None:
    """The file a counter is a held-retry counter of, whichever instructions it was counted under (the
    first counters named none: ``held:<file id>``); None for any other counter."""
    return str(key).rpartition(":")[2] if str(key).startswith(_HELD) else None


def held_files(hold: dict[str, Any]) -> list[str]:
    """The files one hold of ``held.json`` is about: one, or every document a matter was given of another's."""
    return [str(f) for f in hold.get("files") or [hold.get("file_id")] if f]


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


# ---- handled offers -----------------------------------------------------------------


def handled_entry(rec: dict[str, Any], ours: bool) -> dict[str, Any]:
    """What is kept of one offer the run entered or announced."""
    e = rec.get("event") or {}
    amt = rows_mod.amount_text(e.get("amount"))
    return {
        "kind": str(e.get("kind") or ""),
        "ours": bool(ours),
        "amount": amt,
        "amount_confirmed": e.get("amount_confirmed") is True,
        "date": rows_mod.real_date(e.get("date")),
        "plaintiff_index": e.get("plaintiff_index") if isinstance(e.get("plaintiff_index"), int) else None,
        "status": str(rec.get("status") or ""),
    }


def same_offer(e: dict[str, Any], ours: bool, seen: dict[str, Any]) -> bool:
    """Whether event ``e``, re-read from the SAME document, is the offer
    ``seen`` records. Same kind and side (and plaintiff, when both name one);
    then the same amount, or, when either read did not confirm the amount
    (an offer entered date-only), the same date. A re-read that moves only the
    date of a confirmed amount is the same offer read again, never a new one."""
    if str(e.get("kind") or "") != seen.get("kind") or bool(ours) != bool(seen.get("ours")):
        return False
    pidx = e.get("plaintiff_index") if isinstance(e.get("plaintiff_index"), int) else None
    if pidx is not None and seen.get("plaintiff_index") is not None and pidx != seen["plaintiff_index"]:
        return False
    amt = rows_mod.amount_text(e.get("amount"))
    confirmed = e.get("amount_confirmed") is True
    if amt and amt == seen.get("amount"):
        return True
    date = rows_mod.real_date(e.get("date"))
    both_confirmed = confirmed and seen.get("amount_confirmed") and amt and seen.get("amount")
    return bool(date and date == seen.get("date") and not both_confirmed)


def unhandled(events: list[dict[str, Any]], seen: list[dict[str, Any]], tokens: set[str]) -> list[dict[str, Any]]:
    """The events a document's retry still has to plan: every event that is
    not an offer this document already had entered or announced. Events that
    never make a row (acceptances, rejections) stay: they still mark an offer
    accepted."""
    if not seen:
        return list(events)
    out = []
    for e in events:
        ours = rows_mod.is_ours(e, tokens)
        if str(e.get("kind")) not in rows_mod.SKIP_KINDS and any(same_offer(e, ours, s) for s in seen):
            continue
        out.append(e)
    return out


# ---- a held document's read, kept ------------------------------------------------
def text_sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def kept_read(state: Path, mid: str, fid: str, text: str) -> list[dict[str, Any]] | None:
    """The events an earlier run read from this document, while its text is
    unchanged (2026-12-11: a held document was read again on every retry, up to
    three paid reads of the same letter); None when it must be read."""
    got = ((load(state / READ_KEPT, {}).get(mid) or {}).get(fid)) or {}
    events = got.get("events")
    return [dict(e) for e in events] if got.get("sha") == text_sha(text) and isinstance(events, list) else None


def keep_reads(state: Path, mid: str, reads: dict[str, dict[str, Any]], retrying: set[str]) -> None:
    """Keep this run's reads of the documents that stay new; drop every other."""
    got = load(state / READ_KEPT, {})
    got = got if isinstance(got, dict) else {}
    mine = {fid: r for fid, r in {**(got.get(mid) or {}), **reads}.items() if fid in retrying}
    if mine:
        got[mid] = mine
    else:
        got.pop(mid, None)
    if got or (state / READ_KEPT).is_file():
        dump(state / READ_KEPT, got)


# ---- one matter out ---------------------------------------------------------------


def _matter_files(state: Path, matter_id: str) -> set[str]:
    """The file ids the lane's state ties to the matter: its cursor and its handled offers."""
    try:
        cur = arrivals.cursor(LANE, matter_id, data=state) or {}
    except arrivals.ArrivalsError:
        cur = {}
    handled = load(state / HANDLED, {})
    own = handled.get(matter_id) if isinstance(handled, dict) else None
    retry = load(state / RETRYING, {})
    kept = (retry.get(matter_id) or {}).get("files") if isinstance(retry, dict) else None
    return set(cur) | set(own or {}) | set(kept or {})


def purge_matter(state: Path, matter_id: str, dry_run: bool = False) -> dict[str, int]:
    """Remove one matter from the lane's state ("gone means gone"): its cursor,
    its quiet-seed list, its handled offers, its documents' attempt counters
    and the holds kept for SMD. Counts what was (or, with ``dry_run``, would
    be) removed; all zero means nothing names the matter."""
    fids = _matter_files(state, matter_id)
    out = {
        "cursor": 0, "quiet": 0, "handled": 0, "retrying": 0, "not_read": 0, "read_kept": 0, "attempts": 0, "held": 0
    }  # fmt: skip
    cur = arrivals.lane_dir(LANE, state) / "manifest" / f"{matter_id}.json"
    if cur.is_file():
        out["cursor"] = 1
        if not dry_run:
            cur.unlink()
    for name, key in ((QUIET, "quiet"), (HANDLED, "handled"), (RETRYING, "retrying"), (NOT_READ, "not_read"),
                      (READ_KEPT, "read_kept")):  # fmt: skip
        got = load(state / name, {})
        if isinstance(got, dict) and matter_id in got:
            out[key] = 1
            if not dry_run:
                dump(state / name, {k: v for k, v in got.items() if k != matter_id})
    attempts = load(state / ATTEMPTS, {})
    if isinstance(attempts, dict):
        drop = {k for k in attempts if k in fids or held_file(k) in fids}
        out["attempts"] = len(drop)
        if drop and not dry_run:
            dump(state / ATTEMPTS, {k: v for k, v in attempts.items() if k not in drop})
    held = load(state / HELD, [])
    if isinstance(held, list):
        keep = [h for h in held if not (h.get("matter_id") == matter_id or fids & set(held_files(h)))]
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
    "HANDLED",
    "NOT_READ",
    "QUIET",
    "READ_KEPT",
    "RETRYING",
    "STATE_ENV",
    "handled_entry",
    "held_file",
    "held_files",
    "held_key",
    "keep_reads",
    "kept_read",
    "main",
    "purge_matter",
    "same_offer",
    "state_dir",
    "unhandled",
]
