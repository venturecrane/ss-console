"""THE CHECKING AGENT (2026-12-22): every document the Operator files read, section by section, by a checker that did
not write it, against the matter file. Switched on by ``monitor.verify: "agent"`` (check_questions ``mode``);
``true`` keeps today's two readers (result_verify.py) exactly as they were. verify_gate.py dispatches.

WHAT IS ASKED. Each declared question (check_questions.py; the first is the facts question, facts_question.py) cuts
each filed Word file into units, and each unit is one fresh call (check_call.py: the key wrapper refuses tools, so
the loop is code's). An answer may ask to see more; code fulfils it for free and the unit is read once more with it.
Before any of it, result_verify ``unsourced`` runs as it does for the readers: those findings go back first.

WHAT HOLDS A FILING. Only a refusal the question's own second read backs (facts: the other model answers
``differs`` on the same page). The same refusal goes back at most check_questions ``REFUSALS`` times ("sent back n
of 2" in its ``say``), counted only when the staged file changed since it was last counted, then stands as the
question's note (``fact_stands_after_review``), whose ``say`` tells the lead its reply must name the statement in one
plain line; the lead's words are its own (check_bound.py, ``<home>/check-seen.json``). A refusal's page words are in
``<home>/facts-check.txt`` (one line each, named by number in its ``say``), never in check.json; that file is
rewritten or removed on every way a check returns.

PLANTED ERRORS (facts_plants.py): copies of up to six of the sections read, two swapped dates or amounts each, read
after the real ones; caught, planted, false flags and sentences to ``worker-runs/check-rate.jsonl`` and the note
``checker_catch_rate``. Never a finding, never on disk beyond which numbers were caught.

THE CACHE (``<home>/checked.json``): each unit's final findings by sha256 of (question version, brief, model, shared
prefix, unit text, material). An unchanged section with unchanged material is not read again; a revision reads only
its changed paragraphs' sections; an interrupted check resumes.

SPEND AND TIME. Reserved before the first call as kind ``verify`` (prepare_reads ``reserve``), settled from the
readers' ledger, at most the row's side ceiling and the workspace's authored ``monitor.check_max_usd``
(:func:`limit_of`). Sections are taken in the document's order while their first calls fit; every call (a retry, a
second round, a confirming read) holds its own projection against the purse while it runs and is not made when it
does not fit, which leaves its section unread (``checker_partial``, ``at: [read, total]``) or its refusal a note.
One call goes first, so the shared prefix is written to the cache once. One check of a row at a time
(check_bound ``row_lock``). A malformed answer is asked once more, then its unit counts in ``checker_partial``. Four
calls at once (verify_pool.py), the 480-second wall, and the 40-minute wait (verify_wait.py) are the readers': an
unreachable model is ``facts_not_verified`` until the wait passes, then ``verify_unreached`` and the document files;
an unreachable seat is ``verify_unreached`` at once. A matter with no page to read against is ``checker_partial`` at
``[0, total]``, nothing paid. A fault of this code is ``verify_crashed``.

    python -m workrunner_adapters.check_agent dry <row home> --result <result.json> [--key <key file>]

counts only, no model call (check_dry.py).
"""

from __future__ import annotations

import contextlib
import hashlib
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from workrunner_adapters import check_bound, check_call, check_questions, facts_plants, prepare_reads, still_ours
from workrunner_adapters import verify_pool, verify_reader, verify_wait
from workrunner_adapters.check_bound import QUOTES, SEEN, bound
from workrunner_adapters.check_cache import CACHE, Cache, _dedupe, _material, key
from workrunner_adapters.check_questions import Answer, Ctx, Material, NoRoom, Question, Unit, questions

WALL_S = 480.0
PARTIAL, UNREACHED, CRASHED = "checker_partial", "verify_unreached", "verify_crashed"
NOT_VERIFIED = "facts_not_verified"
NOT_VERIFIED_SAY = "The document's facts could not be read against their pages now; nothing to change."
#: The confirming reads a unit is projected at, and the size of a page an ask may add.
CONFIRMS_EACH, ASKED_PAGE = 2, 3000
Call = Callable[..., str]
Answered = tuple[list[dict[str, Any]], Unit] | None


class _Late(Exception):
    """The wall bound passed before the work was done."""


@dataclass
class Run:
    ctx: Ctx
    q: Question
    model: str
    prefix: str
    cache: Cache
    call: Call
    deadline: float
    clock: Callable[[], float]
    gate: Callable[[], None] = lambda: None
    pool: verify_pool.Pool = field(default_factory=verify_pool.Pool)
    #: The check's purse (prepare_reads ``Purse``): each call's own projection is held against it while it runs.
    purse: Any = None
    #: The units answered from the cache this run.
    hits: set[str] = field(default_factory=set)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _may_start(self) -> None:
        if self.clock() > self.deadline:
            raise _Late
        self.gate()

    def _hold(self, cost: float) -> float | None:
        if self.purse is None:
            return None
        with self._lock:
            if not self.purse.fits(cost):
                raise NoRoom
            self.purse.committed += cost
            return float(self.purse.spent)

    def _release(self, cost: float, before: float | None, landed: bool) -> None:
        if self.purse is None or before is None:
            return
        with self._lock:
            self.purse.committed = max(0.0, self.purse.committed - cost)
            if landed and self.purse.spent <= before + 1e-12:
                self.purse.charge(cost)  # an answer no ledger row priced: counted at its projection

    def guarded(self, fn: Callable[..., Any], *args: Any, _cost: float = 0.0, **kw: Any) -> Any:
        """``fn`` as one of the run's paid calls: none starts after a failure, the wall or a refusing gate, and none
        whose own projection (``_cost``) does not fit what is left (:class:`NoRoom`); held while it runs, then
        settled to what the ledger priced."""
        self.pool.start(self._may_start)
        try:
            before = self._hold(_cost)
            landed = False
            try:
                got = fn(*args, **kw)
                landed = True
                return got
            finally:
                self._release(_cost, before, landed)
        finally:
            self.pool.done()

    def _render(self, token: str) -> str | None:
        got = self.ctx.memo.get("render")
        shown = got(token) if callable(got) else None
        return shown if isinstance(shown, str) else None

    def answer(self, unit: Unit) -> Answer | None:
        """The parsed answer, asked once more when malformed; None when it is malformed twice or a call has no
        room."""
        cost = check_call.project(unit, self.q, self.model, self.prefix)
        for _attempt in range(2):
            try:
                text = self.guarded(self.call, unit, self.q, model=self.model, home=self.ctx.home, prefix=self.prefix,
                                    render=self._render, _cost=cost)  # fmt: skip
            except NoRoom:
                return None
            try:
                return self.q.parse(str(text), unit)
            except (ValueError, TypeError, KeyError, AttributeError):
                continue  # the answer's words are never kept
        return None

    def one(self, unit: Unit) -> Answered:
        """(the unit's final findings, the unit as last read), from the cache where it is there; None when an answer
        was malformed twice or had no room. Each further round's answer replaces the earlier one for every sentence it
        covers (asked about or found). A planted copy is read once, and only the numbers it flagged are kept."""
        planted = "planted" in unit.context
        k = key(self.q, self.model, self.prefix, unit)
        if (got := self.cache.get(k)) is not None:
            self.hits.add(unit.key)
            added = [m for x in got.get("added", []) if (m := _material(x)) is not None]
            return got["findings"], Unit(unit.key, unit.text, [*unit.material, *added], unit.context)
        first = self.answer(unit)
        if first is None:
            return None
        findings, last, asks = first.findings, unit, first.asks
        for r in range(1, 1 if planted else self.q.rounds):
            more = self.q.fulfil(self.ctx, last, asks) if asks else None
            if not more:
                break
            note = "\n\nTHIS IS YOUR LAST ROUND: make no asks." if r + 1 == self.q.rounds else ""
            last = Unit(f"{unit.key}:r{r + 1}", unit.text + note, [*last.material, *more], unit.context)
            got2 = self.answer(last)
            if got2 is None:
                return None
            covered = {a.get("n") for a in asks} | {f["n"] for f in got2.findings}
            findings = [f for f in findings if f["n"] not in covered] + got2.findings
            asks = got2.asks
        findings = _dedupe(findings)
        kept = [{"n": f["n"]} for f in findings] if planted else findings  # a plant's words are never kept
        added = [] if planted else [[m.kind, m.label, m.text, m.layer] for m in last.material[len(unit.material) :]]
        self.cache.put(k, {"findings": kept, "added": added})
        return kept, last


def _clean(f: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in f.items() if k != "key" and not k.startswith("_")}


def _merge(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Notes once each; a note with a list of paragraphs merged per (code, file)."""
    out: list[dict[str, Any]] = []
    lists: dict[tuple[Any, Any], dict[str, Any]] = {}
    for n in notes:
        if isinstance(n.get("paragraph"), list):
            if (at := (n["code"], n.get("file"))) in lists:
                have = lists[at]["paragraph"]
                have += [p for p in n["paragraph"] if p not in have]
                continue
            n = {**n, "paragraph": list(n["paragraph"])}
            lists[at] = n
        out += [] if n in out else [n]
    return out


def first_costs(run: Run, units: list[Unit]) -> list[float]:
    """Each unit's first call at its most; nothing when cached. Sections are chosen on this alone."""
    return [0.0 if run.cache.get(key(run.q, run.model, run.prefix, u)) is not None
            else check_call.project(u, run.q, run.model, run.prefix) for u in units]  # fmt: skip


def projected(run: Run, units: list[Unit]) -> list[float]:
    """Each unit's most, for the reservation: nothing when cached; else its first round asked twice, its further
    rounds with as many asked pages as a section may add (each a picture, the dearer), each asked twice, and its
    confirming reads (``CONFIRMS_EACH`` single-page picture reads by the other model). Each call is still held
    against the purse on its own (``Run.guarded``)."""
    from packs.law_ca.documents import models as model_table
    from workrunner_adapters import facts_question as fq

    confirm = verify_reader.project("x" * ASKED_PAGE, ["x" * 300], model_table.of(fq.CONFIRM_KEY), picture=True)
    out = []
    for u, first in zip(units, first_costs(run, units), strict=True):
        if not first:
            out.append(0.0)
            continue
        cost = 2 * first
        if "planted" not in u.context:
            extra = [Material("picture", f"asked {i}", "x", layer="x" * ASKED_PAGE) for i in range(fq.EXTRA_PAGES)]
            wider = Unit(u.key, u.text, [*u.material, *extra], u.context)
            cost += 2 * (run.q.rounds - 1) * check_call.project(wider, run.q, run.model, run.prefix)
            cost += CONFIRMS_EACH * confirm
        out.append(cost)
    return out


def choose(costs: list[float], ceiling: float) -> int:
    """How many units, in order, the ceiling covers."""
    total, n = 0.0, 0
    for c in costs:
        if total + c > ceiling + 1e-9:
            break
        total, n = total + c, n + 1
    return n


def _plants(run: Run, units: list[Unit]) -> list[Unit]:
    """Planted copies of the units read, in order, up to facts_plants ``SECTIONS``."""
    out: list[Unit] = []
    seed = hashlib.sha256("".join(u.digest() for u in units).encode()).hexdigest()
    for u in units:
        if len(out) >= facts_plants.SECTIONS or run.q.plants is None:
            break
        out += run.q.plants(run.ctx, u, seed) or []
    return out


def _cleared(real: list[Unit], answered: dict[str, Answered]) -> dict[str, list[dict[str, Any]]]:
    """Each answered unit's findings on the sentences it owns; on a split sentence, a finding is marked ``_cleared``
    when another call that held some of its leads answered without one."""
    out: dict[str, list[dict[str, Any]]] = {}
    holders: dict[tuple[Any, Any, int], list[str]] = {}
    for u in real:
        if (a := answered.get(u.key)) is None:
            continue
        owns = u.context.get("owns")
        out[u.key] = [f for f in a[0] if not isinstance(owns, dict) or f.get("n") in owns]
        for n, how in owns.items() if isinstance(owns, dict) else []:
            if how == "split":
                holders.setdefault((u.context.get("file"), u.context.get("section"), n), []).append(u.key)
    for (_f, _s, n), keys in holders.items():
        if any(all(f.get("n") != n for f in out[k]) for k in keys):
            for k in keys:
                out[k] = [{**f, "_cleared": True} if f.get("n") == n else f for f in out[k]]
    return out


def _rate(run: Run, real: list[Unit], plants: list[Unit], answered: dict[str, Answered]) -> dict[str, Any] | None:
    """The catch-rate record of the planted copies read this run (facts_plants ``record``)."""
    caught = planted = false = sentences = 0
    read = False
    for p in plants:
        if (a := answered.get(p.key)) is None or p.key in run.hits:
            continue
        read = True
        base = next((answered.get(u.key) for u in real if f"{u.key}:plant" == p.key), None)
        flagged = {f["n"] for f in (base[0] if base else [])}
        owns = p.context.get("owns")
        owned = {n for n, how in owns.items() if how == "whole"} if isinstance(owns, dict) else set()
        mine = [n for n in p.context["planted"] if n not in flagged]
        planted += len(mine)
        caught += len(facts_plants.caught(mine, a[0]))
        false += len({f["n"] for f in a[0]} & owned - set(p.context["planted"]) - flagged)
        sentences += len(owned)
    return facts_plants.record(run.ctx.home, run.q.name, caught, planted, false, sentences, read)


def ask_question(run: Run, units: list[Unit], ceiling: float | None
                 ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:  # fmt: skip
    """(refusals after confirming, notes, whether every unit was read) of one question. The units are read in the
    document's order while their first calls fit; one call goes first so the shared prefix is written to the cache
    once; the planted copies are read after the real ones."""
    take = len(units) if ceiling is None else choose(first_costs(run, units), ceiling)
    real = units[:take]
    fresh = [u for u in real if run.cache.get(key(run.q, run.model, run.prefix, u)) is None][:1]
    answered: dict[str, Answered] = {}
    for group in (fresh, [u for u in real if u not in fresh]):
        answered |= dict(zip([u.key for u in group], run.pool.each(run.one, group), strict=True))
    plants = _plants(run, [u for u in real if answered.get(u.key) is not None])
    answered |= dict(zip([u.key for u in plants], run.pool.each(run.one, plants), strict=True))
    findings = _cleared(real, answered)
    refusals: list[tuple[Unit, dict[str, Any]]] = []
    notes: list[dict[str, Any]] = []
    keys: set[Any] = set()
    for u in real:
        if (a := answered.get(u.key)) is None:
            continue
        r, n = run.q.posture(run.ctx, a[1], findings[u.key])
        refusals += [(a[1], x) for x in r if x["key"] not in keys and not keys.add(x["key"])]
        notes += n
    if run.q.confirm is not None:
        confirm = run.q.confirm

        def check_one(item: tuple[Unit, dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
            return confirm(run.ctx, item[0], item[1], run.guarded)

        backed = run.pool.each(check_one, refusals)
        refusals = [(u, r) for (u, _x), (r, _n) in zip(refusals, backed, strict=True) if r is not None]
        notes += [n for _r, n in backed if n is not None]
    if rated := _rate(run, real, plants, answered):
        notes.append(rated)
    read = sum(1 for u in real if answered.get(u.key) is not None)
    if read < len(units):
        notes.append({"code": PARTIAL, "at": [read, len(units)]})
    return [r for _u, r in refusals], notes, read == len(units)


def check(home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Any], saved: Any,
          good: dict[str, list[Any]], bases: dict[str, bytes], *, replay: bool, call: Call = check_call.ask,
          wall_s: float = WALL_S, clock: Callable[[], float] = time.monotonic,
          ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    """(findings, notes, skipped), as result_verify ``check`` gives them (module doc). The quote file is rewritten
    or removed on every way out."""
    lines: list[str] = []
    try:
        return _check(home, row, result, files, saved, good, bases or {}, replay=replay, call=call, wall_s=wall_s,
                      clock=clock, lines=lines)  # fmt: skip
    except (still_ours.RowHeld, still_ours.RowClosed):
        return [], [], []  # a person holds the row, or it is no longer the workspace's: nothing more is paid
    except prepare_reads.Unreachable:
        return [], [{"code": UNREACHED}], ["verify"]  # the seat did not answer: noted, never a silent pass
    except Exception:  # noqa: BLE001 - a fault of this code never blocks the filing: noted, the check goes on as before
        return [], [{"code": CRASHED}], ["verify"]
    finally:
        with contextlib.suppress(OSError):
            check_bound.quotes(home, lines)


def _unsourced(home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Any], saved: Any,
               good: dict[str, list[Any]], bases: dict[str, bytes]) -> list[dict[str, Any]]:  # fmt: skip
    from workrunner_adapters import result_verify

    pl = result_verify.plan(home, row, files, saved, good, bases)
    try:
        return result_verify.unsourced(home, row, result, files, saved, good, bases, pl)
    finally:
        pl.docs_open.close()


def _check(home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Any], saved: Any,
           good: dict[str, list[Any]], bases: dict[str, bytes], *, replay: bool, call: Call, wall_s: float,
           clock: Callable[[], float], lines: list[str]
           ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    from workrunner_adapters.row_recipe import refused

    if replay or refused(home):
        return [], [], []
    gate = still_ours.Gate(None, home.name, still_ours.ops_home(home))
    gate()  # a person holds the row: no call at all
    if found := _unsourced(home, row, result, files, saved, good, bases):
        return found, [], []  # back to the lead before anything is paid to read it
    ctx = Ctx(home, row, result, files, saved, good, bases)
    try:
        with check_bound.row_lock(home) as alone:
            if not alone:  # another check of this row is running: this one pays nothing
                return _not_verified(ctx), [], []
            return _ask_all(ctx, call, wall_s, clock, gate, lines)
    finally:
        from workrunner_adapters import facts_question

        facts_question.close(ctx)


def _not_verified(ctx: Ctx) -> list[dict[str, Any]]:
    from workrunner_adapters.result_drafts import word

    return [{"code": NOT_VERIFIED, "file": f.name, "fixable": False, "say": NOT_VERIFIED_SAY}
            for f in ctx.files if word(f.name)]  # fmt: skip


def limit_of(home: Path, want: float) -> float:
    """What the check may spend: its projection, never past the row's side ceiling or the workspace's authored
    ``monitor.check_max_usd``."""
    top = check_questions.check_max()
    return min(want, prepare_reads.side_ceiling(home), *([top] if top is not None else []))


def _ask_all(ctx: Ctx, call: Call, wall_s: float, clock: Callable[[], float], gate: Callable[[], None],
             lines: list[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    from packs.law_ca.documents import models as model_table
    from workrunner_adapters import facts_question

    home, cache = ctx.home, Cache(ctx.home)
    ctx.memo["cache"] = cache
    ctx.memo["render"] = lambda token: facts_question.render(ctx, token)
    started = clock()
    runs = []
    for q in questions():
        units = [u for f in ctx.files for u in q.units(ctx, f)]
        if units:
            runs.append((Run(ctx, q, model_table.of(q.model_key), q.prefix(ctx) if q.prefix else "", cache, call,
                             started + wall_s, clock, gate), units))  # fmt: skip
    total = sum(len(u) for _r, u in runs)
    if not runs:
        return [], [], []
    pages = facts_question.plan(ctx)["pages"]
    if not any(t.strip() for texts in pages.values() for t in texts):  # nothing to read against: nothing is paid
        return [], [{"code": PARTIAL, "at": [0, total]}], ["verify"]
    want = sum(sum(projected(r, [*u, *_plants(r, u)])) for r, u in runs)
    findings, notes, whole = [], [], True
    held = purse = None
    if want > 0:
        limit = limit_of(home, want)
        if limit <= 0:
            return [], [{"code": PARTIAL, "at": [0, total]}], ["verify"]
        purse = prepare_reads.Purse(limit, gate)
        held = prepare_reads.reserve(home, "verify", limit)
        purse.watch(verify_reader.ledger_path(home))
    try:
        with verify_wait.cut_short(_Late):
            for run, units in runs:
                run.gate = purse.still_ours if purse is not None else gate
                run.purse = purse
                left = None if purse is None else max(0.0, purse.left - purse.spent)
                refusals, noted, done = ask_question(run, units, left)
                sent, stands, said = bound(home, run.q, refusals, done, len(lines))
                findings += sent
                notes += [*stands, *noted]
                lines += said
                whole = whole and done
    except (verify_reader.Unavailable, _Late, verify_pool.Stopped) as exc:
        lines.clear()
        if verify_wait.over(home, getattr(exc, "permanent", False)):
            return [], [{"code": UNREACHED}], ["verify"]
        return _not_verified(ctx), [], []
    finally:
        if held is not None and purse is not None:
            prepare_reads.settle(held, purse.spent)
    verify_wait.clear(home)
    notes = _merge(notes)
    skipped = ["verify"] if any(n["code"] == PARTIAL for n in notes) else []
    return [_clean(f) for f in findings], [_clean(n) for n in notes], skipped


def dry(home: Path, result: dict[str, Any], key_text: str = "") -> list[str]:
    """What :func:`check` would read, as counts (check_dry.py)."""
    from workrunner_adapters import check_dry

    return check_dry.dry(home, result, key_text)


def main(argv: Sequence[str] | None = None) -> int:
    from workrunner_adapters import check_dry

    return check_dry.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "CACHE",
    "QUOTES",
    "SEEN",
    "Cache",
    "Run",
    "bound",
    "check",
    "choose",
    "dry",
    "first_costs",
    "key",
    "limit_of",
    "main",
    "projected",
]
