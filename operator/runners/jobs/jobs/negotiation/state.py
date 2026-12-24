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
    <state>/announced/<matter>.json  every offer the firm was told of (or that was on the
                          matter when this record began), by the OFFER, and the bytes of every
                          document decided to the end (``told``), with its lock file

ONE NOTICE PER OFFER (2026-12-23). The firm was emailed twice about one offer on one
matter, four hours apart, after the offer had been declined: "was this offer already
announced?" was kept per document (a notice key holds the file id and the message
index, kept only while the document waits for a retry), so the same offer in a
second document (the firm's reply quoting it), a re-saved document or a re-read that
moved the message index was a new notice. ``announced/<matter>.json`` keeps it per
matter, by the offer itself (``told.offer_key``): no file id, message index or stamp.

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
from pathlib import Path
from typing import Any

from .. import arrivals

LANE = "negotiation"
STATE_ENV = "JOBS_NEGOTIATION_STATE_DIR"
ATTEMPTS = "attempts.json"
QUIET = "seed-quiet.json"
HELD = "held.json"
RETRYING = "retrying.json"
NOT_READ = "not-read.json"
ANNOUNCED = "announced"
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


def record_path(state: Path, matter_id: str) -> Path:
    """A matter's record of what the firm was told (``told``): one file per matter."""
    return state / ANNOUNCED / f"{re.sub(r'[^A-Za-z0-9_-]', '_', matter_id)}.json"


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
    rec = record_path(state, matter_id)
    if rec.exists():
        out["announced"] = 1
        if not dry_run:
            rec.unlink()
            rec.with_name(f".{rec.name}.lock").unlink(missing_ok=True)
    for name, key in ((QUIET, "quiet"), (RETRYING, "retrying"), (NOT_READ, "not_read"),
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
    "STATE_ENV",
    "WRITE_KEY",
    "drop_legacy",
    "main",
    "purge_matter",
    "record_path",
    "state_dir",
]
