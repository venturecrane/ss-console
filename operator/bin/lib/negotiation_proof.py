"""The bar the negotiation watch must clear before it is switched on in a firm's workspace, scored by code.

A hold-and-check run reads the documents the old watch held (the seat's own held set) and prints, per
decided event, what the seat WOULD do: enter a row, find it already present, or surface it. The proof is
three such runs scored against the two-reader answer key kept in the firm's workspace. It passes only when
EVERY run

1. enters or surfaces every real missing item of the key (an item whose event this run entered from
   another file of the same event, and found present on this one, counts as entered);
2. enters no wrong row: every entered row is on a file the key holds a real missing item for, and agrees
   with that item's side, amount and date wherever the key states them; and
3. the entered set (file, side, kind, amount, date, row) is the same in all three runs.

Fewer than three runs is not a proof. Nothing here reads a document, a seat or a model: the runs and the
key are files, and a key in a shape this does not expect stops the scoring (``KeyShapeError``) rather
than being guessed at.

THE KEY'S SHAPE (``load_key``) is not yet confirmed against the files in the workspace (2026-12-08): the
loader is the one place it is written, kept apart so the session that runs the proof confirms or corrects
it there, and every key file must be a JSON list of items (or ``{"items": [...]}``), each item an object
with exactly the keys below, no others.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: The key's verdict for one held item: an event on no tab the firm was never told of, one already on
#: the tab, or no negotiation event at all.
REAL, ON_TAB, NOT_EVENT = "REAL_MISSING", "ALREADY_ON_TAB", "NOT_EVENT"
VERDICTS = frozenset({REAL, ON_TAB, NOT_EVENT})
#: The keys a key item may carry: ``file_id`` and ``verdict`` always; the rest may be null.
ITEM_KEYS = frozenset({"file_id", "verdict", "side", "amount", "date", "event"})
REQUIRED = frozenset({"file_id", "verdict"})
SIDES = frozenset({"ours", "theirs"})
STATUSES = frozenset({"enter", "already_present", "surfaced"})
#: The outcome fields a run's ``outcomes.json`` must carry (place.Outcome).
OUTCOME_KEYS = frozenset({"file_id", "status", "side", "kind", "cents", "date", "row"})
RUNS_NEEDED = 3
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class KeyShapeError(ValueError):
    """A key or run file this scorer does not read: nothing is scored on a guess."""


@dataclass(frozen=True)
class KeyItem:
    file_id: str
    verdict: str
    side: str | None = None
    cents: int | None = None
    date: str | None = None
    #: The key's own name for the event, when it groups items of one event across files.
    event: str | None = None


@dataclass
class RunScore:
    name: str
    missed: list[str] = field(default_factory=list)
    wrong: list[str] = field(default_factory=list)
    entered: frozenset[tuple[Any, ...]] = frozenset()


@dataclass
class Report:
    runs: list[RunScore]
    same_entered: bool
    problems: list[str]

    @property
    def passed(self) -> bool:
        return not self.problems

    def lines(self) -> list[str]:
        out = [f"PROOF {'PASSED' if self.passed else 'FAILED'}: {len(self.runs)} runs"]
        for r in self.runs:
            out.append(f"run {r.name}: {len(r.entered)} entered, {len(r.missed)} missed, {len(r.wrong)} wrong")
        out += [f"- {p}" for p in self.problems]
        return out


# -- the key ----------------------------------------------------------------------------------------


def _item(raw: Any, where: str) -> KeyItem:
    if not isinstance(raw, dict):
        raise KeyShapeError(f"{where}: an item is not an object")
    keys = set(raw)
    if not REQUIRED <= keys or not keys <= ITEM_KEYS:
        raise KeyShapeError(
            f"{where}: an item's keys are {sorted(keys)}; expected {sorted(REQUIRED)} and only {sorted(ITEM_KEYS)}"
        )
    verdict, side, amount, date = raw["verdict"], raw.get("side"), raw.get("amount"), raw.get("date")
    if verdict not in VERDICTS:
        raise KeyShapeError(f"{where}: verdict {verdict!r} is not one of {sorted(VERDICTS)}")
    if not isinstance(raw["file_id"], str) or not raw["file_id"]:
        raise KeyShapeError(f"{where}: file_id must be a non-empty string")
    if side is not None and side not in SIDES:
        raise KeyShapeError(f"{where}: side {side!r} is not one of {sorted(SIDES)}")
    if amount is not None and (isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0):
        raise KeyShapeError(f"{where}: amount must be a positive number of dollars or null")
    if date is not None and (not isinstance(date, str) or not _DATE.match(date)):
        raise KeyShapeError(f"{where}: date must be YYYY-MM-DD or null")
    event = raw.get("event")
    if event is not None and not isinstance(event, str):
        raise KeyShapeError(f"{where}: event must be a string or null")
    cents = None if amount is None else round(float(amount) * 100)
    return KeyItem(raw["file_id"], verdict, side, cents, date, event)


def load_key(folder: Path) -> list[KeyItem]:
    """Every ``*.json`` under the key's folder (the second full pass's verdicts), read strictly."""
    files = sorted(Path(folder).glob("*.json"))
    if not files:
        raise KeyShapeError(f"{folder}: no key files (*.json)")
    items: list[KeyItem] = []
    for f in files:
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise KeyShapeError(f"{f.name}: not readable JSON ({type(exc).__name__})") from exc
        if isinstance(doc, dict) and set(doc) == {"items"}:
            doc = doc["items"]
        if not isinstance(doc, list):
            raise KeyShapeError(f"{f.name}: expected a list of items or {{'items': [...]}}")
        items += [_item(raw, f"{f.name}[{i}]") for i, raw in enumerate(doc)]
    return items


# -- the runs ---------------------------------------------------------------------------------------


def load_slots(folder: Path) -> list[str]:
    """A run's slots (``slots.json``: each slot's file ids and the ending it reached): one problem line per
    slot that did not reach ``delivered`` (a stopped slot read some documents and decided nothing on them)."""
    path = Path(folder) / "slots.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KeyShapeError(f"{path}: not readable JSON ({type(exc).__name__})") from exc
    if not isinstance(doc, list) or not doc:
        raise KeyShapeError(f"{path}: expected a non-empty list of slots")
    out = []
    for i, s in enumerate(doc):
        if not isinstance(s, dict) or not isinstance(s.get("files"), list) or not isinstance(s.get("ending"), str):
            raise KeyShapeError(f"{path}[{i}]: a slot needs its files (a list) and its ending (a string)")
        if not s["ending"].startswith("delivered"):
            out.append(f"slot {i + 1} ({len(s['files'])} documents) ended {s['ending']}, not delivered")
    return out


def load_run(folder: Path) -> list[dict[str, Any]]:
    """One hold-and-check run's ``outcomes.json``: the seat's decided events, as printed."""
    path = Path(folder) / "outcomes.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KeyShapeError(f"{path}: not readable JSON ({type(exc).__name__})") from exc
    if not isinstance(doc, list):
        raise KeyShapeError(f"{path}: expected a list of outcomes")
    for i, o in enumerate(doc):
        if not isinstance(o, dict) or not OUTCOME_KEYS <= set(o) or o["status"] not in STATUSES:
            raise KeyShapeError(f"{path}[{i}]: an outcome lacks {sorted(OUTCOME_KEYS)} or has an unknown status")
    return doc


def _agrees(o: dict[str, Any], k: KeyItem) -> bool:
    """An outcome's event is the key item's, on every field the key states."""
    return (
        (k.side is None or o.get("side") == k.side)
        and (k.cents is None or o.get("cents") == k.cents)
        and (k.date is None or o.get("date") == k.date)
    )


def _may_be(o: dict[str, Any], k: KeyItem) -> bool:
    """A surfaced outcome may be the key item's: no field both state differs (a surfaced event often has
    no amount or date code could admit)."""
    pairs = ((o.get("side"), k.side), (o.get("cents"), k.cents), (o.get("date"), k.date))
    return all(a is None or b is None or a == b for a, b in pairs)


def _event(o: dict[str, Any]) -> tuple[Any, ...]:
    return (o.get("side"), o.get("kind"), o.get("cents"), o.get("date"))


def score_run(name: str, key: Sequence[KeyItem], outcomes: Iterable[dict[str, Any]]) -> RunScore:
    out = RunScore(name)
    outcomes = list(outcomes)
    by_file: dict[str, list[dict[str, Any]]] = {}
    for o in outcomes:
        by_file.setdefault(str(o["file_id"]), []).append(o)
    real = [k for k in key if k.verdict == REAL]
    entered = [o for o in outcomes if o["status"] == "enter"]
    events_entered = {_event(o) for o in entered}
    for k in real:
        mine = by_file.get(k.file_id, [])
        hit = any(
            (o["status"] == "surfaced" and _may_be(o, k))
            or (o["status"] == "enter" and _agrees(o, k))
            or (o["status"] == "already_present" and _agrees(o, k) and _event(o) in events_entered)
            for o in mine
        )
        if not hit:
            out.missed.append(
                f"real item on file {k.file_id} ({k.event or 'unnamed event'}) was neither entered nor surfaced"
            )
    real_by_file: dict[str, list[KeyItem]] = {}
    for k in real:
        real_by_file.setdefault(k.file_id, []).append(k)
    for o in entered:
        fid = str(o["file_id"])
        if fid not in real_by_file:
            verdicts = sorted({k.verdict for k in key if k.file_id == fid}) or ["not in the key"]
            out.wrong.append(f"a row entered from file {fid}, which the key holds as {', '.join(verdicts)}")
        elif not any(_agrees(o, k) for k in real_by_file[fid]):
            out.wrong.append(f"a row entered from file {fid} disagrees with the key's side, amount or date")
    out.entered = frozenset((str(o["file_id"]), *_event(o), o.get("row")) for o in entered)
    return out


def score(
    key: Sequence[KeyItem],
    runs: Sequence[tuple[str, Sequence[dict[str, Any]]]],
    stopped: dict[str, list[str]] | None = None,
) -> Report:
    """The proof's verdict. ``stopped``: per run, its slots that did not reach delivered (``load_slots``)."""
    scored = [score_run(name, key, outcomes) for name, outcomes in runs]
    problems: list[str] = [f"run {name}: {s}" for name, lines in (stopped or {}).items() for s in lines]
    if len(scored) < RUNS_NEEDED:
        problems.append(f"{len(scored)} runs scored; the proof is {RUNS_NEEDED}")
    if not any(k.verdict == REAL for k in key):
        problems.append("the key holds no real missing item: nothing to prove")
    for r in scored:
        problems += [f"run {r.name}: {m}" for m in r.missed]
        problems += [f"run {r.name}: {w}" for w in r.wrong]
    same = len({r.entered for r in scored}) <= 1
    if not same:
        problems.append("the runs did not enter the same rows")
    return Report(scored, same, problems)


__all__ = [
    "KeyItem",
    "KeyShapeError",
    "Report",
    "RunScore",
    "load_key",
    "load_run",
    "load_slots",
    "score",
    "score_run",
]
