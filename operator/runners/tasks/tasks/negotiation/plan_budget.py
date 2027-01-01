"""A negotiation plan read that is seen, kept and bounded: its progress printed, its reads kept for the task's
next try, and each try stopped cleanly before the workspace's wait runs out.

WHY (2026-12-14). The plan read (``plan_by_workspace <task>``) lists every open matter's files, reads the tabs
of each matter with new files and fetches up to ``scan.MAX_DOCS`` documents, one Smokeball call after another, each of which
may sleep out a rate limit. Its work grows with the firm, and it ran past the seat call's 870 s bound three
tries in a row: each try started again from nothing, was killed mid-call, and printed nothing anyone could
read, so nobody could say which part was slow.

THREE PARTS:

* ``Pace``: the read's clock. ``check`` before each step raises ``BudgetSpent`` once the try's budget is
  spent (a ``Transient``: exit 3, ``retry``, with ``resume`` and the count of kept reads, which the workspace
  asks again at once while it grows); ``line`` prints one progress line on stderr. A line carries a phase,
  counts and seconds only, never a name, a title or a word of a document: the workspace logs only lines of
  exactly that shape (seat_calls ``progress_lines``). While the read runs, the connector's own deadline is set
  a reserve past the budget (draft_budget ``set_deadline``), so a rate limit is never slept out past it.
* ``Checkpoint``: what a try read, kept under the task's own dir on the seat (``<job dir>/plan-checkpoint``):
  the open matters, each matter's file listing and tabs, each document as the seat read it, each matter's
  parties. The next try of the same task reads them back instead of asking Smokeball again, so every try
  advances. It holds nothing the task dir does not hold during a read today (the fetched files and their
  text), it is root's own (0700/0600), it is discarded when older than ``MAX_AGE_S`` (a task given back and
  taken hours later reads fresh), and it is removed when the task ends (``forget``: the workspace's end, a
  release, a delivered confirm).
* ``spent``: whether a failure is the budget's (ours, or the connector's ``OutOfTime``), anywhere in its
  chain, so one matter's read that ran into the deadline is never taken for a matter that cannot be read.

The seat writer (``enter_plan``) reads the same checkpoint for the open matters, the listings and the tabs of
matters it does not plan, and reads FRESH what its "same run" check rests on: the planned documents' bytes and
their matters' tabs. So the check still catches a document or a tab that changed after the workspace read it.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from records_contract import progress_lines as progress_vocab

from .. import retention
from ..workspace_write import Transient

#: The checkpoint's folder in the task's dir (a release's ``keep_only`` removes it with the rest), and its age
#: past which it is read fresh and the kind's hourly wipe removes it whatever the task's state: one home,
#: ``retention``.
CHECKPOINT = retention.PLAN_CHECKPOINT
MAX_AGE_S = retention.PLAN_CHECKPOINT_MAX_AGE_S
#: The environment variable the workspace sets on the plan read: the try's budget in seconds
#: (seat_negotiation ``plan_argv``). A seat older than this ignores it and reads as before.
BUDGET_ENV = "SMD_PLAN_BUDGET_S"
#: The connector's deadline is set this share of the budget past it (at most ``RESERVE_MAX_S``): a call in
#: flight when the budget is spent finishes or stops by then, well inside the seat's own bound.
RESERVE_SHARE = 0.4
RESERVE_MAX_S = 240.0
#: The read's clock (a test drives it).
CLOCK: Callable[[], float] = time.monotonic
#: The stamp of when the checkpoint was begun.
_STARTED = retention.PLAN_CHECKPOINT_STARTED


class BudgetSpent(Transient):
    """The try's budget is spent: nothing is wrong, the next try of the same task resumes from the checkpoint."""

    def __init__(self, phase: str, kept: int) -> None:
        super().__init__(f"the plan read's budget was spent while {phase}; {kept} reads kept for the next try")
        self.phase = phase
        #: What the read prints with its retry line (workspace_plan ``run``): the workspace asks again at once
        #: while ``kept`` grows.
        self.answer = {"resume": True, "kept": kept, "phase": phase}


def spent(exc: BaseException | None) -> bool:
    """Whether ``exc`` (or anything in its chain) is the budget running out: ours, or the connector's
    ``OutOfTime`` (matched by name: the task runner never needs the connector to load this)."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, BudgetSpent) or type(exc).__name__ == "OutOfTime":
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def _counts() -> dict[str, float]:
    """The connector's rate-limit counts (``client.RATE_LIMITED``); none on a connector without them."""
    try:
        from smokeball_connector import client as sb_client
    except Exception:  # noqa: BLE001 - a count is a help, never a reason to stop a read
        return {}
    got = getattr(sb_client, "RATE_LIMITED", None)
    return got if isinstance(got, dict) else {}


def _rate_limited() -> tuple[int, float]:
    """The 429s this process slept out and their seconds."""
    got = _counts()
    return int(got.get("sleeps") or 0), float(got.get("seconds") or 0.0)


def _cuts() -> int:
    """The calls the connector stopped because a rate limit would outlast the deadline."""
    return int(_counts().get("cut") or 0)


def _stderr(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


class Pace:
    """One try's clock and its progress lines. ``budget_s`` None: no budget (a read as before), lines only."""

    def __init__(
        self,
        budget_s: float | None,
        kept: Callable[[], int] = lambda: 0,
        clock: Callable[[], float] | None = None,
        emit: Callable[[str], None] | None = None,
    ) -> None:
        self.clock = clock or (lambda: CLOCK())
        self.emit = emit or _stderr
        self.kept = kept
        self.start = self.clock()
        self.budget_s = budget_s if budget_s and budget_s > 0 else None
        self.until = None if self.budget_s is None else self.start + self.budget_s

    @property
    def hard(self) -> float | None:
        """The connector's deadline: a reserve past the budget."""
        if self.budget_s is None or self.until is None:
            return None
        return self.until + min(RESERVE_MAX_S, self.budget_s * RESERVE_SHARE)

    def check(self, phase: str) -> None:
        """Before a step that asks Smokeball: raise ``BudgetSpent`` once the budget is spent."""
        if self.until is not None and self.clock() >= self.until:
            self.line("spent", at=_PHASES.get(phase, 0))
            raise BudgetSpent(phase, self.kept())

    def step(self, phase: str, read: Callable[[], Any]) -> Any:
        """``read()`` as one step: refused before it once the budget is spent, and its answer refused after it
        when a call in it was stopped at the deadline (``_cuts``), even one its caller swallowed (a step that
        knows nobody because its read was cut must never be kept as knowing nobody)."""
        self.check(phase)
        mark = _cuts()
        value = read()
        if _cuts() > mark:
            self.line("spent", at=_PHASES.get(phase, 0))
            raise BudgetSpent(phase, self.kept())
        return value

    def line(self, phase: str, **counts: float) -> None:
        """``progress <phase> k=v ...`` in the one vocabulary the workspace logs by
        (records_contract/progress_lines.py): listed phases and fields, numbers only."""
        sleeps, slept = _rate_limited()
        fields = {**counts, "kept": self.kept(), "rl_sleeps": sleeps, "rl_s": round(slept, 1)}
        fields["s"] = round(self.clock() - self.start, 1)
        self.emit(progress_vocab.line(phase, **fields))

    @contextlib.contextmanager
    def bounding(self) -> Iterator[None]:
        """The connector's deadline set to ``hard`` while the read runs (none without a budget)."""
        hard = self.hard
        try:
            from smokeball_connector import draft_budget
        except Exception:  # noqa: BLE001 - an older connector: the budget alone bounds the steps
            draft_budget = None
        setter = getattr(draft_budget, "set_deadline", None) if draft_budget is not None else None
        if hard is None or setter is None or draft_budget is None:
            yield
            return
        token = setter(hard)
        try:
            yield
        finally:
            draft_budget.reset_deadline(token)


#: The phases, numbered for the ``spent`` line (a number, never a word the workspace has to vet).
_PHASES = {"open": 1, "listing": 2, "tabs": 3, "docs": 4, "other": 5}


class Checkpoint:
    """What one task's plan reads kept on the seat. ``root`` None: nothing kept or read back (a dry read, a task
    not taken yet). ``write`` False: read back only (the seat writer)."""

    def __init__(self, root: Path | None, write: bool = True, clock: Callable[[], float] = time.time) -> None:
        self.root, self.write = root, write
        self._count = 0
        if root is None:
            return
        stamp = root / _STARTED
        try:
            old = stamp.is_file() and clock() - float(stamp.read_text(encoding="utf-8")) > MAX_AGE_S
        except (OSError, ValueError):
            old = True
        if old and write:
            shutil.rmtree(root, ignore_errors=True)
        if write and not stamp.is_file():
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            _write(stamp, str(clock()))
        if not write and (old or not stamp.is_file()):
            self.root = None  # a stale or absent checkpoint is never read back
        self._count = self._entries()

    def _entries(self) -> int:
        if self.root is None or not self.root.is_dir():
            return 0
        return sum(1 for _ in self.root.glob("*/*.json"))

    def count(self) -> int:
        """The reads kept so far: the workspace asks again while it grows."""
        return self._count

    def _path(self, kind: str, key: str) -> Path | None:
        if self.root is None:
            return None
        return self.root / kind / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")

    def get(self, kind: str, key: str) -> Any:
        """The kept read, or None."""
        p = self._path(kind, key)
        if p is None or not p.is_file():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))["v"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def put(self, kind: str, key: str, value: Any) -> None:
        p = self._path(kind, key)
        if p is None or not self.write:
            return
        p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fresh = not p.is_file()
        _write(p, json.dumps({"v": value}, sort_keys=True, default=str))
        self._count += int(fresh)

    def memo(self, kind: str, key: str, read: Callable[[], Any]) -> Any:
        """The kept read, else ``read()`` kept."""
        got = self.get(kind, key)
        if got is not None:
            return got
        value = read()
        self.put(kind, key, value)
        return value


def _write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def root_of(work_kind: Any, task_id: str) -> Path | None:
    """The task's checkpoint folder, when the task has a dir on the seat (it is taken); else None."""
    task_dir = getattr(work_kind, "task_dir", None)
    if task_dir is None:
        return None
    jd = Path(task_dir(task_id))
    return jd / CHECKPOINT if jd.is_dir() else None


def forget(work_kind: Any, task_id: str) -> None:
    """The task's checkpoint removed: the task ended, or was delivered."""
    task_dir = getattr(work_kind, "task_dir", None)
    if task_dir is not None:
        shutil.rmtree(Path(task_dir(task_id)) / CHECKPOINT, ignore_errors=True)


def budget_from_env() -> float | None:
    raw = os.environ.get(BUDGET_ENV, "").strip()
    try:
        value = float(raw) if raw else None
    except ValueError:
        return None
    return value if value and value > 0 else None


__all__ = [
    "BUDGET_ENV",
    "CHECKPOINT",
    "MAX_AGE_S",
    "BudgetSpent",
    "Checkpoint",
    "Pace",
    "budget_from_env",
    "forget",
    "root_of",
    "spent",
]
