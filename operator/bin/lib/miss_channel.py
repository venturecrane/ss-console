"""The hourly half of the miss collector: new misses into one report per
signature, the workspace queue, and closing a report by code
(``operator/bin/miss-collect.py``).

STATE on smd-ops, codes and ids only:

* ``~/state/miss-seen.json``: the miss keys already counted (task, event and
  code: never the full signature, which a 7-day window can read differently
  once a task's submission row ages out), the replays already asked for
  (``<task>@<fix>``), and each task's kind, stage and request as first read, so a
  later hour that no longer sees the task's submission signs the miss the same
  way (review r30 M1). A repeat read counts nothing twice and asks nothing twice.
  The release each miss was first read on is kept too: the same task stopping
  the same way on a LATER release counts once more, so a resumed task that
  fails on the release carrying the fix marks its report RECURRED (r38 P1).
* ``~/state/miss-queue.jsonl``: work only the client's ops workspace can do:
  ``save`` a missed task as a case (every case is kept, in the workspace), and
  ``replay`` one. ``operator/ops-machine/bin/ops-triage`` hands each line over
  when that workspace's Machine is running; a line it could not hand over stays
  queued and the report names it ``waiting-on-workspace``.
* ``~/state/miss-results.jsonl``: ``{"job", "exit", "release"}`` per replay the
  workspace ran.

NEW OR KNOWN. A report whose signature the registry does not know (its code is
listed for no kind of work, ``miss_signature.Registry.known``) is ``new`` and stays NEW
CAUSE until the registry names the code or a fix names the signature: it is
never folded into a known report. A known signature's first report is ``open``.
The counts say ``opened`` (a report file begun this run) and ``new_cause``.

REPLAYS are asked only for the cases of a signature whose fix has entered the
seat's release, once per (task, fix): never every saved case on every release.

CLOSING BY CODE. A report closes (its file is deleted) only when its fix (the
newest main commit carrying ``Miss-fixed: <slug>``) is running on every seat
the misses came from, AND either a saved case replayed exit 0 on a release that
contains the fix with none replaying 1 there, or a real task of the same kind of work
and kind was delivered on such a release with nobody stepping in. Exit 2 (the
replay needed a model call or an input it lacked) never counts as clean.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from bin.lib import miss_fixes as mf
from bin.lib import miss_signature as ms
from bin.lib.seat_names import kept_code
from bin.lib.miss_derive import Pass


@dataclass
class State:
    seen: set[str] = field(default_factory=set)
    asked: set[str] = field(default_factory=set)
    #: task id -> {"kind", "request", "at", "stage:<event>|<code>", "release:<event>|<code>"}:
    #: codes and ids only.
    tasks: dict[str, dict[str, str]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "State":
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        raw = doc.get("jobs") if isinstance(doc.get("jobs"), dict) else {}
        tasks = {str(j): {k: str(v) for k, v in e.items() if k in TASK_FIELDS or str(k).startswith((STAGE_OF, RELEASE_OF))}
                for j, e in raw.items() if isinstance(e, dict)}  # fmt: skip
        return cls(set(doc.get("seen") or []), set(doc.get("asked") or []), tasks)

    def save(self, path: Path) -> None:
        tmp = path.with_suffix(".tmp")
        doc = {"seen": sorted(self.seen), "asked": sorted(self.asked), "jobs": self.tasks}
        tmp.write_text(json.dumps(doc, sort_keys=True), encoding="utf-8")
        tmp.replace(path)

    def remember(self, m: ms.Miss, now: datetime) -> ms.Miss:
        """The miss signed as the first hour that read it signed it. The task's
        kind and request, and this miss's stage (per event and code: one task can
        stop at two stages), are kept from that first read: a later window only
        loses rows (the SUBMITTED that names the kind, the PROGRESS that names
        the stage), never gains them. Entries older than :data:`JOB_KEEP_DAYS`
        are dropped."""
        if not m.task:
            return m
        was = self.tasks.get(m.task, {})
        at = f"{STAGE_OF}{m.event}|{kept_code(m.code)}"
        kind = was.get("kind") or m.kind
        request = was.get("request") or m.request
        stage = was.get(at) or m.stage
        rel_at = f"{RELEASE_OF}{m.event}|{kept_code(m.code)}"
        first = was.get(rel_at) or (m.release if m.release != ms.UNKNOWN_RELEASE else "")
        entry = {**was, "kind": kind, "request": request, at: stage, rel_at: first, "at": now.strftime("%Y-%m-%d")}
        self.tasks[m.task] = {k: v for k, v in entry.items() if v}
        return replace(m, kind=kind, stage=stage, request=request)

    def prune(self, now: datetime) -> None:
        cut = (now - timedelta(days=TASK_KEEP_DAYS)).strftime("%Y-%m-%d")
        self.tasks = {j: e for j, e in self.tasks.items() if e.get("at", "") >= cut}

    def count(self, m: ms.Miss) -> bool:
        """True once per (task, event, code), and once more per later release it
        is read on: the release the miss was first read on counts nothing again,
        and an unknown release never counts twice."""
        key = miss_key(m)
        if key not in self.seen:
            self.seen.add(key)
            return True
        first = self.tasks.get(m.task, {}).get(f"{RELEASE_OF}{m.event}|{kept_code(m.code)}", "")
        if m.release in (ms.UNKNOWN_RELEASE, first):
            return False
        again = f"{key}|{m.release}"
        if again in self.seen:
            return False
        self.seen.add(again)
        return True


TASK_FIELDS = ("kind", "request", "at")
STAGE_OF = "stage:"
RELEASE_OF = "release:"
#: Longer than any window the collector reads (7 days), so a task's first
#: reading outlives every hour that can still see the task.
TASK_KEEP_DAYS = 30


@dataclass
class Seat:
    """What one seat's rows showed this hour."""

    misses: list[ms.Miss]
    passes: list[Pass]
    release: str = ms.UNKNOWN_RELEASE


def miss_key(m: ms.Miss) -> str:
    """Counted once per task, event and code (review r30 M1): kind, stage and sub
    are read from rows a sliding window can lose, so they are not in the key."""
    return f"{m.task or m.request or m.at}|{m.event}|{kept_code(m.code)}"


def _queue(queue: list[dict[str, Any]], op: str, seat: str, m: ms.Miss) -> None:
    item = {"op": op, "seat": seat, "lane": m.work_kind, "job": m.task}
    if op == "save":
        item.update({"kind": m.kind, "event": m.event, "stage": m.stage, "code": m.code, "sub": m.sub,
                     "release": m.release})  # fmt: skip
    if m.task and item not in queue:
        queue.append(item)


class Run:
    """One hour over every seat."""

    def __init__(self, reg: ms.Registry, git: ms.Git, state: State, queue: list[dict[str, Any]]) -> None:
        self.reg, self.git, self.state, self.queue = reg, git, state, queue
        self.out: dict[str, int] = {}
        self._fix: dict[str, Optional[str]] = {}

    def fix(self, slug: str) -> Optional[str]:
        if slug not in self._fix:
            self._fix[slug] = self.git.fix_commit(slug)
        return self._fix[slug]

    def _bump(self, what: str) -> None:
        self.out[what] = self.out.get(what, 0) + 1

    def take(self, seat: str, m: ms.Miss, reports: dict[str, mf.Report]) -> None:
        """One new miss onto its signature's report."""
        rep = reports.get(m.slug)
        if rep is None:
            rep = reports[m.slug] = mf.Report.of(m)
            rep.status = "open" if self.reg.known(m.work_kind, m.code, m.sub) else "new"
            self._bump("opened")
            if rep.status == "new":
                self._bump("new_cause")
        else:
            self._bump("added")
        rep.count += 1
        if seat not in rep.seats:
            rep.seats.append(seat)
        if m.task and m.task not in rep.tasks:
            rep.tasks.append(m.task)
        rep.release = m.release if mf.LINE["release"].match(m.release) else ms.UNKNOWN_RELEASE
        fix = self.fix(m.slug)
        if fix and ms.contains(self.git, fix, m.release) is True:
            rep.status = "recurred"
            rep.fixed_in = fix
            self._bump("recurred")
        if m.task:
            _queue(self.queue, "save", seat, m)
            rep.replay = f"ops-case-replay {m.work_kind} {m.task}" if self.reg.replay_for(m) else "none"

    def known(self, rep: mf.Report) -> bool:
        sig = {k: ("" if v == ms.EMPTY else v) for k, v in rep.sig.items()}
        return self.reg.known(sig.get("work_kind", ""), sig.get("code", ""), sig.get("sub", ""))

    def settle(self, rep: mf.Report) -> None:
        """Status from the fix, for a report this run did not mark recurred."""
        fix = self.fix(rep.slug) or ""
        if rep.status == "recurred" and fix == rep.fixed_in:
            return
        if fix:
            rep.status = "fix_pending"
        else:
            rep.status = "open" if self.known(rep) else "new"
        rep.fixed_in = fix

    def ask_replays(self, rep: mf.Report, seats: dict[str, Seat]) -> None:
        """Replay the report's cases once its fix is in a seat's release."""
        if not rep.fixed_in or rep.replay == "none":
            return
        work_kind = rep.sig["work_kind"]
        for seat in rep.seats:
            s = seats.get(seat)
            if s is None or ms.contains(self.git, rep.fixed_in, s.release) is not True:
                continue
            for task in rep.tasks:
                key = f"{task}@{rep.fixed_in}"
                if key not in self.state.asked:
                    self.state.asked.add(key)
                    self.queue.append({"op": "replay", "seat": seat, "lane": work_kind, "job": task})

    def closable(self, rep: mf.Report, seats: dict[str, Seat]) -> bool:
        fix = rep.fixed_in
        if not fix or rep.status == "recurred" or not rep.seats:
            return False
        for seat in rep.seats:
            s = seats.get(seat)
            if s is None or ms.contains(self.git, fix, s.release) is not True:
                return False
        on_fix = []
        for got in rep.replayed.values():
            code, _, rel = got.partition("@")
            if ms.contains(self.git, fix, rel) is True:
                on_fix.append(code)
        replay_ok = "0" in on_fix and "1" not in on_fix
        real_ok = any(
            p.work_kind == rep.sig["work_kind"]
            and p.kind == rep.sig["kind"]
            and ms.contains(self.git, fix, p.release) is True
            for seat in rep.seats
            for p in seats[seat].passes
        )
        return replay_ok or real_ok


def fold_results(reports: dict[str, mf.Report], results: list[dict[str, Any]]) -> None:
    """Each replay the workspace ran, onto every report that carries its task."""
    for r in results:
        task, code, rel = str(r.get("job") or ""), r.get("exit"), str(r.get("release") or "unknown")
        if not task or not isinstance(code, int) or not mf.LINE["release"].match(rel):
            continue
        for rep in reports.values():
            if task in rep.tasks:
                rep.replayed[task] = f"{code}@{rel}"


def run_once(
    seats: dict[str, Seat],
    reg: ms.Registry,
    git: ms.Git,
    fixes: Path,
    state: State,
    queue: list[dict[str, Any]],
    results: list[dict[str, Any]],
    now: datetime,
) -> dict[str, int]:
    """One hour: take every new miss, settle each report against its fix, ask
    replays, fold results, close what code can close, write the rest."""
    reports, bad = mf.read_all(fixes)
    run = Run(reg, git, state, queue)
    for seat, s in seats.items():
        for raw in s.misses:
            m = state.remember(raw, now)
            if state.count(m):
                run.take(seat, m, reports)
    state.prune(now)
    fold_results(reports, results)
    for slug, rep in reports.items():
        run.settle(rep)
        run.ask_replays(rep, seats)
        rep.queued = [f"{q['op']}:{q['job']}(waiting-on-workspace)" for q in queue
                      if q.get("job") in rep.tasks and q.get("op") in ("save", "replay")]  # fmt: skip
    for slug, rep in list(reports.items()):
        if run.closable(rep, seats):
            mf.remove(fixes, rep)
            del reports[slug]
            run._bump("closed")
        else:
            try:
                mf.write(fixes, rep, now)
            except (OSError, ValueError):  # one report that cannot be written never stops the run (r30 L2)
                run._bump("unwritable")
    if bad:
        run.out["badfile"] = len(bad)
    return run.out


__all__ = ["Run", "Seat", "State", "fold_results", "miss_key", "run_once"]
