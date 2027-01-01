"""The negotiation watch's state on the volume, and how a matter leaves it.

    <state>/arrivals/negotiation/manifest/<matter_id>.json
                          the matter's file cursor (``arrivals``)
    <state>/attempts.json {file id: failed reads}: a document that could not be read, up to three tries,
                          ``look:<file id>``, the looks at an email that gave no answer, and
                          ``wait:<matter id>:<file id>`` (``wait_key``), the runs in a row that left a new email unasked
    <state>/seed-quiet.json {matter id: [file ids whose offers enter quietly]}
    <state>/held.json     what was not entered and why, for SMD (``offer_check.remember``)
    <state>/retrying.json {matter id: {number, title, files: {file id: [keys]}}}
                          documents kept new (they could not be read, were read under other
                          instructions, or were past the most a run reads), so a matter that leaves Open is still planned
    <state>/not-read.json {matter id: [file ids]} new files that were not read: named
                          for no offer, and, of the emails, looked at and moving no money, or never opened
    <state>/moves.json    {matter id: [emails a look said move money, read by name from then on]}
                          (``look``), and under ``since`` the day of the first look. The release before
                          the looks back takes each for one the firm heard of
    <state>/asked-back.json {matter id: {file id: {"yes", "read", "heard"}}}: the earlier emails asked about once
                          (``scan.Matter.back``), whether each moves money, whether a run of this release has read it as
                          new, and the figures of the rows planned from papers that cite it, each once it was written or
                          the firm was told that it was not (``enter_apply``). Being in ``moves.json`` is no proof of a reading: a
                          look puts an email there. The first release to ask kept a list of them, and a yes in
                          ``moves.json`` at once (``asked``)
    <state>/look-spend.json {the seat's day: {task id: micros}}: what the looks cost, the last ``SPEND_DAYS`` days.
                          It names no matter, so a matter's purge leaves it
    <state>/taken-back.json {matter id: [what each row SMD took back, or summary it rebuilt, held]}
                          (``take_back``)

LEFT BY EARLIER RELEASES, read past and still purged: ``handled.json`` and ``read-kept.json`` (offers and reads
of a document kept for a retry), the ``held:...`` counters in ``attempts.json``, and the notice keys in
``retrying.json``, which still keep the firm from hearing twice of an offer it was emailed about.

Client data: matter ids, file ids and offer amounts. This directory is a
runtime layer of the seat's volume, removed with the seat ("gone means gone");
one matter is purged with ``python -m tasks.negotiation.state purge --matter
<id>`` and ``probe --matter <id>`` exits nonzero while anything still names it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .. import arrivals

WORK_KIND = "negotiation"
STATE_ENV = "TASKS_NEGOTIATION_STATE_DIR"
ATTEMPTS = "attempts.json"
#: Its counters of the looks at an email that gave no answer: this, then the file id.
LOOK = "look:"
_WAIT = "wait:"
QUIET = "seed-quiet.json"
HELD = "held.json"
HANDLED = "handled.json"
RETRYING = "retrying.json"
NOT_READ = "not-read.json"
READ_KEPT = "read-kept.json"
TAKEN_BACK = "taken-back.json"
MOVES, SINCE = "moves.json", "since"
ASKED_BACK = "asked-back.json"
LOOK_SPEND, SPEND_DAYS = "look-spend.json", 7
_HELD = "held:"


def held_file(key: Any) -> str | None:
    """The file an earlier release's ``held:...`` counter is of; None for any other counter."""
    return str(key).rpartition(":")[2] if str(key).startswith(_HELD) else None


def held_files(hold: dict[str, Any]) -> list[str]:
    """The files one hold of ``held.json`` is about: one, or every document that shows it."""
    return [str(f) for f in hold.get("files") or [hold.get("file_id")] if f]


def state_dir(override: str | Path | None = None) -> Path:
    """The kind's persistent state: an explicit directory, the kind's env, or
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


def moves(state: Path) -> dict[str, Any]:
    """``MOVES`` as it stands; empty before the first look."""
    got = load(state / MOVES, {})
    return got if isinstance(got, dict) else {}


def wait_key(matter_id: str, file_id: str) -> str:
    """The counter of the runs in a row that left a new email unasked. It names the matter: nothing else of the state
    ties an email never asked about to one, so a purge could not find it."""
    return f"{_WAIT}{matter_id}:{file_id}"


def asked(state: Path, matter_id: str) -> dict[str, dict[str, Any]]:
    """What ``ASKED_BACK`` keeps of the matter, in today's form: of a list, a yes is one in ``MOVES``."""
    got = load(state / ASKED_BACK, {})
    kept = got.get(matter_id) if isinstance(got, dict) else None
    yes = set(wrongly_moved(state, matter_id))
    rows: dict[str, Any] = kept if isinstance(kept, dict) else {f: {"yes": str(f) in yes} for f in kept or []}
    return {
        str(f): {"yes": bool(r.get("yes")), "read": bool(r.get("read")), "heard": r.get("heard") or []}
        for f, r in rows.items()
    }


def asked_back(state: Path, matter_id: str) -> set[str]:
    """The matter's earlier emails already asked about, never asked about again."""
    return set(asked(state, matter_id))


def wrongly_moved(state: Path, matter_id: str) -> list[str]:
    """The earlier emails the first release to ask put in ``MOVES`` though no run had read them as new. Whether one did
    since, it did not keep: each is taken for one none did."""
    got = load(state / ASKED_BACK, {})
    kept = got.get(matter_id) if isinstance(got, dict) else None
    return sorted({str(f) for f in kept} & set(moves(state).get(matter_id) or [])) if isinstance(kept, list) else []


def moved(state: Path, matter_id: str) -> set[str]:
    """The matter's emails that move money, read as new or not: its papers from then on."""
    return {*(moves(state).get(matter_id) or []), *(f for f, r in asked(state, matter_id).items() if r["yes"])}


def never_read(state: Path, matter_id: str) -> set[str]:
    """Those asked about that no run is known to have read as new: nothing they show is heard of by that. A reading by a
    release that keeps no ``read`` is not known, so it counts as none."""
    return {f for f, r in asked(state, matter_id).items() if not r["read"]}


def _spend(state: Path) -> dict[str, dict[str, Any]]:
    got = load(state / LOOK_SPEND, {})
    return {str(d): t for d, t in got.items() if isinstance(t, dict)} if isinstance(got, dict) else {}


def look_spent(state: Path, day: str) -> int:
    """What the looks of the runs delivered on ``day`` (ISO, the seat's own) cost, in micros."""
    return sum(max(0, int(m)) for m in _spend(state).get(day, {}).values())


def add_look_spend(state: Path, day: str, task_id: str, micros: int) -> None:
    """One run's looks recorded, once however often it is said, and the days past ``SPEND_DAYS`` dropped."""
    got = _spend(state)
    got[day] = {**got.get(day, {}), task_id: int(micros)}
    dump(state / LOOK_SPEND, {d: got[d] for d in sorted(got)[-SPEND_DAYS:]})


def dump(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    tmp.replace(path)


# ---- one matter out ---------------------------------------------------------------


def _matter_files(state: Path, matter_id: str) -> set[str]:
    """The file ids the kind's state ties to the matter: its cursor and what the state keeps of it."""
    try:
        cur = arrivals.cursor(WORK_KIND, matter_id, data=state) or {}
    except arrivals.ArrivalsError:
        cur = {}
    handled = load(state / HANDLED, {})
    own = handled.get(matter_id) if isinstance(handled, dict) else None
    retry = load(state / RETRYING, {})
    kept = (retry.get(matter_id) or {}).get("files") if isinstance(retry, dict) else None
    return set(cur) | set(own or {}) | set(kept or {})


def purge_matter(state: Path, matter_id: str, dry_run: bool = False) -> dict[str, int]:
    """Remove one matter from the kind's state ("gone means gone"): its cursor,
    its quiet-seed list, its kept documents, the rows taken back, the emails that moved money or were asked about since,
    its documents' counters
    and the holds kept for SMD. Counts what was (or, with ``dry_run``, would
    be) removed; all zero means nothing names the matter."""
    fids = _matter_files(state, matter_id)
    out = {
        "cursor": 0, "quiet": 0, "handled": 0, "retrying": 0, "not_read": 0, "read_kept": 0, "taken_back": 0, "moves": 0, "asked_back": 0, "attempts": 0, "held": 0
    }  # fmt: skip
    cur = arrivals.work_kind_dir(WORK_KIND, state) / "manifest" / f"{matter_id}.json"
    if cur.is_file():
        out["cursor"] = 1
        if not dry_run:
            cur.unlink()
    for name, key in ((QUIET, "quiet"), (HANDLED, "handled"), (RETRYING, "retrying"), (NOT_READ, "not_read"),
                      (READ_KEPT, "read_kept"), (TAKEN_BACK, "taken_back"), (MOVES, "moves"), (ASKED_BACK, "asked_back")):  # fmt: skip
        got = load(state / name, {})
        if isinstance(got, dict) and matter_id in got:
            out[key] = 1
            if not dry_run:
                dump(state / name, {k: v for k, v in got.items() if k != matter_id})
    attempts = load(state / ATTEMPTS, {})
    if isinstance(attempts, dict):
        drop = {k for k in attempts if k.removeprefix(LOOK) in fids or held_file(k) in fids}
        drop |= {k for k in attempts if k.startswith(wait_key(matter_id, ""))}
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
    """``python -m tasks.negotiation.state purge|probe --matter <id> [--state-dir D] [--dry-run]``.
    ``probe`` removes nothing and exits 1 while anything still names the matter."""
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="tasks.negotiation.state")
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
    "ASKED_BACK",
    "HANDLED",
    "LOOK",
    "LOOK_SPEND",
    "MOVES",
    "NOT_READ",
    "QUIET",
    "READ_KEPT",
    "RETRYING",
    "SINCE",
    "STATE_ENV",
    "TAKEN_BACK",
    "add_look_spend",
    "asked",
    "asked_back",
    "held_file",
    "held_files",
    "look_spent",
    "main",
    "purge_matter",
    "state_dir",
    "wait_key",
]
