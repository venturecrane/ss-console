"""THE CHECKING AGENT (2026-12-22): every document the Operator files read, section by section, by a checker that did
not write it, against the matter file. Switched on by ``monitor.verify: "agent"`` (check_questions ``mode``);
``true`` keeps today's two readers (result_verify.py) exactly as they were. verify_gate.py dispatches.

WHAT IS ASKED. Each declared question (check_questions.py; the first is the facts question, facts_question.py) cuts
each filed Word file into units, and each unit is one fresh call (check_call.py: the key wrapper refuses tools, so
the loop is code's). An answer may ask to see more; code fulfils it for free and the unit is read once more with it.
A question's ``notes`` (each file's, needing no call) join the check's notes.
Before any of it, result_verify ``unsourced`` runs as it does for the readers: those findings go back first.
A question of the whole result (``Question.whole``: the reply, reply_question.py) is asked first, whether or not a
file is filed and with no page to read against; its refusals are never bounded (``Question.bounded``).

WHAT HOLDS A FILING. Only a refusal the question's own second read backs (facts: the other model answers
``differs`` on the same page). The same refusal goes back at most check_questions ``REFUSALS`` times ("sent back n
of 2" in its ``say``), counted only when the staged file changed since it was last counted, then stands as the
question's note (``fact_stands_after_review``), whose ``say`` tells the lead its reply must name the statement in one
plain line; the lead's words are its own (check_bound.py, ``<home>/check-seen.json``). A file's one round of
unsupported sentences (facts) is spent only when the whole check returns (check_bound ``commit``). A refusal's page words are in
``<home>/facts-check.txt`` (one line each, named by number in its ``say``), never in check.json; that file is
rewritten or removed on every way a check returns.

PLANTED ERRORS (facts_plants.py): copies of up to six of the sections read, two swapped dates or amounts each, read
after the real ones and given as many rounds; caught, planted, false flags and sentences to
``worker-runs/check-rate.jsonl`` and the note ``checker_catch_rate``. Never a finding, never on disk beyond which
numbers were caught. Real reads are never cut for a plant: a copy with no room left is unread, said in the note
(``unread``), never a refusal or a hold. A section whose plant was missed is read once more with another seed; missed again, the check is
``facts_not_verified`` when no real refusal stands; a refusal is said alone, and the check after the lead's fix holds
(check_tally ``proven``, decided on cached answers too).

THE CACHE (``<home>/checked.json``): each unit's final findings by sha256 of (question version, brief, model, shared
prefix, unit text, material). An unchanged section with unchanged material is not read again; a revision reads only
its changed paragraphs' sections; an interrupted check resumes.

SPEND AND TIME. Reserved before the first call as kind ``verify`` (prepare_reads ``reserve``), settled from the
readers' ledger, at most the row's side ceiling and the workspace's authored ``monitor.check_max_usd``
(:func:`limit_of`). Sections are taken in the document's order while their first calls fit the whole limit; every
first call is made before any second round, then second rounds and confirming reads, then the planted copies from
what is left; seeds never take :data:`ROUND2_SHARE` of the limit (:func:`round2_reserve`); every call (a retry, a
second round, a confirming read) holds its own projection against the purse while it runs and is not made when it
does not fit, which leaves its section unread (``checker_partial``, ``at: [read, total]``) or its refusal a note.
One call goes first, so the shared prefix is written to the cache once. One check of a row at a time
(check_bound ``row_lock``). A malformed answer is asked once more after every first call has been made, then its unit
counts in ``checker_partial``. A call cut short after it may have been billed stays charged at its projection. Four
calls at once (verify_pool.py), the 480-second wall, and the 40-minute wait (verify_wait.py) are the readers': an
unreachable model is ``facts_not_verified`` until the wait passes, then ``verify_unreached`` and the document files;
an unreachable seat is ``verify_unreached`` at once. A matter with no page to read against is ``checker_partial`` at
``[0, total]``, nothing paid. A sentence of a file no line asks is ``checker_unasked`` (facts_sections ``unasked``,
``at: [asked, sentences]``). A fault of this code is ``verify_crashed``.

    python -m document_deliverables.support.check_agent dry <row home> [--result <result.json>] [--key <key file>]

counts only, no model call (check_dry.py).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from document_deliverables.support import check_bound, check_call, check_tally, prepare_reads
from document_deliverables.support import check_exits, facts_sections, lead_says, still_ours
from document_deliverables.support import verify_pool, verify_reader, verify_wait
from document_deliverables.support.check_bound import QUOTES, SEEN, bound
from document_deliverables.support.check_cache import CACHE, Cache, _dedupe, _material, key
from document_deliverables.support.check_questions import Answer, Ctx, NoRoom, Question, Unit, questions
from document_deliverables.support.check_spend import ROUND2_SHARE, billed, choose, first_costs, limit_of, projected
from document_deliverables.support.check_spend import round2_reserve

WALL_S = 480.0
PARTIAL, UNREACHED, CRASHED = "checker_partial", "verify_unreached", "verify_crashed"
NOT_VERIFIED = "facts_not_verified"
NOT_VERIFIED_SAY = lead_says.SAYS[NOT_VERIFIED]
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
    #: The units a call of which had no room this run.
    starved: set[str] = field(default_factory=set)
    #: Whether a section's planted errors were missed on two copies (check_tally ``proven``).
    missed: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock)
    #: The ledgers' priced spend already set against a call of this run (``_release``): growth one call claimed is
    #: never taken again by a call that ran beside it.
    _claimed: float = 0.0
    _base: float | None = None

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
            now = self._priced()
            self._base = now if self._base is None else self._base
            return now

    def _priced(self) -> float:
        """What the ledgers priced, without the projections charged for calls no row priced (``charged``)."""
        return float(self.purse.spent) - float(self.purse.charged)

    def _release(self, cost: float, before: float | None, landed: bool) -> None:
        """Settle a held call: one that landed or may have been billed (check_spend ``billed``) and that no ledger row
        priced since it was held, unclaimed by a call beside it, is counted at its projection, so later calls never
        see room a cut-short call already spent. Only the ledgers' own pricing counts as a row: a projection charged
        for a call beside this one is not this call's price (calls overlap: the read runs four at a time)."""
        if self.purse is None or before is None:
            return
        with self._lock:
            self.purse.committed = max(0.0, self.purse.committed - cost)
            now = self._priced()
            grown = min(now - before, now - float(self._base or 0.0) - self._claimed)  # since held, and unclaimed
            if not landed:
                return
            if grown > 1e-12:
                self._claimed += grown
            else:
                self.purse.charge(cost)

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
            except BaseException as exc:
                landed = billed(exc)
                raise
            finally:
                self._release(_cost, before, landed)
        finally:
            self.pool.done()

    def _render(self, token: str) -> str | None:
        got = self.ctx.memo.get("render")
        shown = got(token) if callable(got) else None
        return shown if isinstance(shown, str) else None

    def _try(self, unit: Unit) -> tuple[bool, Answer | None]:
        """(whether the answer was malformed, the parsed answer or None when it was or the call had no room)."""
        cost = check_call.project(unit, self.q, self.model, self.prefix)
        try:
            text = self.guarded(self.call, unit, self.q, model=self.model, home=self.ctx.home, prefix=self.prefix,
                                render=self._render, _cost=cost)  # fmt: skip
        except NoRoom:
            self.starved.add(unit.key)
            return False, None
        try:
            return False, self.q.parse(str(text), unit)
        except (ValueError, TypeError, KeyError, AttributeError):
            return True, None  # the answer's words are never kept

    def answer(self, unit: Unit, tries: int = 2) -> Answer | None:
        """The parsed answer, asked once more when malformed; None when it is malformed ``tries`` times or a call
        has no room."""
        for _attempt in range(tries):
            bad, got = self._try(unit)
            if not bad:
                return got
        return None

    def one(self, unit: Unit) -> Answered:
        """(the unit's final findings, the unit as last read), from the cache where it is there; None when an answer
        was malformed twice or its first call had no room (a later round with no room leaves the earlier answer, not
        cached). Each further round's answer replaces the earlier one for every sentence it covers (asked about or
        found). A planted copy gets the same rounds, and only the numbers it flagged are kept; one whose later round
        had no room is unread (None, its key starved), never a miss."""
        return self.rest(unit, self.first(unit))

    def first(self, unit: Unit) -> Any:
        """A unit's first round: ``("done", answered)`` from the cache, ``("retry", None)`` when its one answer was
        malformed (asked again in :meth:`rest`, after every other unit's first call), or ``("first", answer or
        None)``."""
        k = key(self.q, self.model, self.prefix, unit)
        if (got := self.cache.get(k)) is not None:
            self.hits.add(unit.key)
            added = [m for x in got.get("added", []) if (m := _material(x)) is not None]
            return "done", (got["findings"], Unit(unit.key, unit.text, [*unit.material, *added], unit.context))
        bad, got = self._try(unit)
        return ("retry", None) if bad else ("first", got)

    def rest(self, unit: Unit, state: Any) -> Answered:
        """A unit's further rounds after its first (:meth:`first`), and its answer cached."""
        planted = "planted" in unit.context
        k = key(self.q, self.model, self.prefix, unit)
        kind, first = state
        if kind == "done":
            return first
        if kind == "retry":
            first = self.answer(unit, tries=1)
        if first is None:
            return None
        findings, last, asks = first.findings, unit, first.asks
        for r in range(1, self.q.rounds):
            more = self.q.fulfil(self.ctx, last, asks) if asks else None
            if not more:
                break
            note = "\n\nTHIS IS YOUR LAST ROUND: make no asks." if r + 1 == self.q.rounds else ""
            last = Unit(f"{unit.key}:r{r + 1}", unit.text + note, [*last.material, *more], unit.context)
            got2 = self.answer(last)
            if got2 is None and last.key in self.starved and planted:  # a plant not read whole is unread
                self.starved.add(unit.key)
                return None
            if got2 is None and last.key in self.starved:  # no room for another round: round one's answer stands
                return _dedupe(findings), last
            if got2 is None:
                return None
            covered = ({a.get("n") for a in asks} - set(got2.dropped)) | {f["n"] for f in got2.findings}
            findings = [f for f in findings if f["n"] not in covered] + got2.findings
            asks = got2.asks
        findings = _dedupe(findings)
        kept = [{"n": f["n"]} for f in findings] if planted else findings  # a plant's words are never kept
        added = [] if planted else [[m.kind, m.label, m.text, m.layer] for m in last.material[len(unit.material) :]]
        self.cache.put(k, {"findings": kept, "added": added})
        return kept, last


def _clean(f: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in f.items() if k != "key" and not k.startswith("_")}


def _one(refusal: dict[str, Any]) -> tuple[Any, ...]:
    """One refusal of one sentence: its bound key and where the sentence is, so a sentence split across calls is
    refused once and two sentences sharing a dispute are each sent back."""
    said = (refusal.get("_quote") or {}).get("sentence", "")
    return refusal["key"], refusal.get("file"), refusal.get("part"), refusal.get("paragraph"), said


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


def _unread(q: Question, units: list[Unit]) -> list[dict[str, Any]]:
    """The question's own note of each unit left unread (``Question.unread``), when it has one."""
    return [q.unread(u) for u in units] if q.unread is not None else []


_plants = check_tally.plants


def ask_question(run: Run, units: list[Unit], ceiling: float | None
                 ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:  # fmt: skip
    """(refusals after confirming, notes, whether every unit was read) of one question. The units are read in the
    document's order while their first calls fit the whole limit; one call goes first so the shared prefix is written
    to the cache once; every first call is made before any second round; the confirming reads come next, and the
    planted copies spend only what is left after them, then a second copy of each section whose plant was missed
    (check_tally ``again``; missed twice sets ``run.missed``). No room is held back from the real reads for them."""
    take = len(units) if ceiling is None else choose(first_costs(run, units), ceiling)
    real = units[:take]
    fresh = [u for u in real if run.cache.get(key(run.q, run.model, run.prefix, u)) is None][:1]
    firsts: dict[str, Any] = {}
    for group in (fresh, [u for u in real if u not in fresh]):  # every first call drains before any second round
        firsts |= dict(zip([u.key for u in group], run.pool.each(run.first, group), strict=True))
    rests = run.pool.each(lambda u: run.rest(u, firsts[u.key]), real)
    answered: dict[str, Answered] = {u.key: a for u, a in zip(real, rests, strict=True)}
    findings = check_tally.cleared(real, answered)
    refusals: list[tuple[Unit, dict[str, Any]]] = []
    notes: list[dict[str, Any]] = []
    keys: set[Any] = set()
    for u in real:
        if (a := answered.get(u.key)) is None:
            continue
        r, n = run.q.posture(run.ctx, a[1], findings[u.key])
        refusals += [(a[1], x) for x in r if (at := _one(x)) not in keys and not keys.add(at)]  # a split one once
        notes += n
    if run.q.confirm is not None:
        confirm = run.q.confirm

        def check_one(item: tuple[Unit, dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
            return confirm(run.ctx, item[0], item[1], run.guarded)

        backed = run.pool.each(check_one, refusals)
        refusals = [(u, r) for (u, _x), (r, _n) in zip(refusals, backed, strict=True) if r is not None]
        notes += [n for _r, n in backed if n is not None]
    seeds = [u for u in real if answered.get(u.key) is not None]
    plants = _plants(run, seeds)  # after the confirms: what is left
    answered |= dict(zip([u.key for u in plants], run.pool.each(run.one, plants), strict=True))
    second = check_tally.again(run, seeds, plants, answered)
    answered |= dict(zip([u.key for u in second], run.pool.each(run.one, second), strict=True))
    if run.q.plants is not None and (rated := check_tally.rate(run, real, [*plants, *second], answered)):
        notes.append(rated)
    run.missed = not check_tally.proven(real, second, answered)
    read = sum(1 for u in real if answered.get(u.key) is not None)
    if read < len(units):
        notes += [
            {"code": PARTIAL, "at": [read, len(units)]},
            *_unread(run.q, [u for u in units if u.key not in answered]),
        ]
    return [r for _u, r in refusals], notes, read == len(units)


def check(home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Any], saved: Any,
          good: dict[str, list[Any]], bases: dict[str, bytes], *, replay: bool, call: Call = check_call.ask,
          wall_s: float = WALL_S, clock: Callable[[], float] = time.monotonic, asked: list[int] | None = None,
          ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    """(findings, notes, skipped), as result_verify ``check`` gives them (module doc). The quote file is rewritten
    or removed on every way out. ``asked`` is given how many units were answered, cached or new, once every unit was
    (check_refuse ``not_read``: the evidence that an empty answer is a read)."""
    lines: list[str] = []
    keep: list[bool] = []  # set when another check holds the row: its quote file is not this check's to touch
    if replay:
        return [], [], []  # a replay of a past result files nothing (result_replay.py): no check of a filing
    ctx = Ctx(home, row, result, files, saved, good, bases or {})
    try:
        return _check(ctx, call=call, wall_s=wall_s, clock=clock, lines=lines, keep=keep)
    except still_ours.RowHeld:
        return check_exits.unread(ctx, check_exits.HELD)  # nothing more is paid, and the filing is told so
    except still_ours.RowClosed:
        return check_exits.unread(ctx, check_exits.CLOSED)
    except prepare_reads.Unreachable:
        return [], [{"code": UNREACHED}], ["verify"]  # the seat did not answer: noted, never a silent pass
    except Exception:  # noqa: BLE001 - a fault of this code never blocks the filing: noted, the check goes on as before
        return [], [{"code": CRASHED}], ["verify"]
    finally:
        if asked is not None:
            asked.append(int(ctx.memo.get("asked", 0)))
        if not keep:
            with contextlib.suppress(OSError):
                check_bound.quotes(home, lines)


def _unsourced(home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Any], saved: Any,
               good: dict[str, list[Any]], bases: dict[str, bytes]) -> list[dict[str, Any]]:  # fmt: skip
    from document_deliverables.support import result_verify

    pl = result_verify.plan(home, row, files, saved, good, bases)
    try:
        return result_verify.unsourced(home, row, result, files, saved, good, bases, pl)
    finally:
        pl.docs_open.close()


def _check(ctx: Ctx, *, call: Call, wall_s: float, clock: Callable[[], float], lines: list[str], keep: list[bool]
           ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    from document_deliverables.support.row_recipe import refused

    home = ctx.home
    if refused(home):
        return check_exits.unread(ctx, check_exits.REHEARSAL)
    gate = still_ours.Gate(None, home.name, still_ours.ops_home(home))
    gate()  # a person holds the row: no call at all
    if found := _unsourced(home, ctx.row, ctx.result, ctx.files, ctx.saved, ctx.good, ctx.bases):
        return found, [], []  # back to the lead before anything is paid to read it
    try:
        with check_bound.row_lock(home) as alone:
            if not alone:  # another check of this row is running: this one pays nothing, and waits as the readers do
                keep.append(True)
                if verify_wait.over(home, False):
                    return [], [{"code": UNREACHED}], ["verify"]
                return _not_verified(ctx), [], []
            return _ask_all(ctx, call, wall_s, clock, gate, lines)
    finally:
        from document_deliverables.support import facts_question

        facts_question.close(ctx)


def _not_verified(ctx: Ctx) -> list[dict[str, Any]]:
    from document_deliverables.support.result_drafts import word

    return [{"code": NOT_VERIFIED, "file": f.name, "fixable": False, "say": NOT_VERIFIED_SAY}
            for f in ctx.files if word(f.name)]  # fmt: skip


def _readable(ctx: Ctx, runs: list[tuple[Run, list[Unit]]], per_file: list[dict[str, Any]], total: int
              ) -> tuple[list[tuple[Run, list[Unit]]], list[dict[str, Any]], Any]:  # fmt: skip
    """(the runs to ask, the notes of the documents' questions left unasked, None), or ([], [], the check's answer)
    when nothing is asked. A question of the whole result (``Question.whole``, the reply) is asked whatever the documents give:
    with no document unit, the documents' own way out (check_exits ``NO_UNITS``) is said beside it; with no page
    to read against, they are ``checker_partial`` and it is still asked."""
    from document_deliverables.support import facts_question

    reading = [(r, us) for r, us in runs if r.q.whole is None]
    if not reading:
        found, said, skipped = check_exits.unread(ctx, check_exits.NO_UNITS)  # quiet only when nothing to ask
        if not runs:
            return [], [], (found, _merge(said + per_file) if said else said, skipped)  # beside it, a file's notes
        return runs, said, None
    pages = facts_question.plan(ctx)["pages"]
    handed = any(m.kind in ("text", "picture") for _r, us in reading for u in us for m in u.material)
    if handed or any(t.strip() and not facts_question.lead_read(t) for ts in pages.values() for t in ts):
        return runs, [], None
    if len(reading) == len(runs):
        return [], [], ([], [{"code": PARTIAL, "at": [0, total]}], ["verify"])
    rest = [x for x in runs if x not in reading]
    return rest, [{"code": PARTIAL, "at": [0, sum(len(us) for _r, us in reading)]}], None


def _ask_all(ctx: Ctx, call: Call, wall_s: float, clock: Callable[[], float], gate: Callable[[], None],
             lines: list[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    from packs.law_ca.documents import models as model_table
    from document_deliverables.support import facts_question

    home, cache = ctx.home, Cache(ctx.home)
    ctx.memo["cache"] = cache
    ctx.memo["render"] = lambda token: facts_question.render(ctx, token)
    started = clock()
    runs, per_file = [], [n for q in questions() if q.notes for f in ctx.files for n in q.notes(ctx, f)]
    for q in questions():
        units = [u for f in ctx.files for u in q.units(ctx, f)] + (q.whole(ctx) if q.whole else [])
        if units:
            runs.append((Run(ctx, q, model_table.of(q.model_key), q.prefix(ctx) if q.prefix else "", cache, call,
                             started + wall_s, clock, gate), units))  # fmt: skip
    total = sum(len(u) for _r, u in runs)
    runs, aside, ended = _readable(ctx, runs, per_file, total)
    if ended is not None:
        return ended
    want = sum(sum(projected(r, [*u, *(p := _plants(r, u)), *(p if r.q.proof else [])])) for r, u in runs)
    findings, notes, whole, once = [], [], True, {}
    ending = hashlib.sha256(json.dumps(ctx.result, sort_keys=True, default=str).encode()).hexdigest()
    held = purse = None
    if want > 0:
        limit = limit_of(home, want)
        if limit <= 0:
            unread = [n for r, us in runs for n in _unread(r.q, us)]
            return [], _merge([{"code": PARTIAL, "at": [0, total]}, *unread, *per_file]), ["verify"]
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
                unsettled = {str(n[k]) for n in noted for k in ("_key", "_page_key") if n.get(k)}
                sent, stands, said, counted = (
                    bound(home, run.q, refusals, done, len(lines), ending, unsettled) if run.q.bounded
                    else check_bound.unbounded(run.q, refusals, len(lines)))  # fmt: skip
                once |= counted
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
    if any(r.missed for r, _u in runs) and not findings:  # with refusals, the lead fixes those; the next check holds
        late = verify_wait.over(home, False)
        findings += [] if late else _not_verified(ctx)
        notes += [{"code": UNREACHED}] if late else []
    elif not findings:
        verify_wait.clear(home)
    ctx.memo["asked"] = total if whole else 0
    notes = _merge(notes + per_file + aside) + facts_sections.unasked(
        ctx
    )  # a sentence no line asks: said, never silent
    skipped = (
        ["verify"] if any(n["code"] in (PARTIAL, UNREACHED) or n.get("dropped") for n in notes) else []
    )  # fewer than all
    found, said = [_clean(f) for f in findings], [_clean(n) for n in notes]
    check_bound.commit(home, once)  # last: a check cut short or crashed before here spends no file's round
    return found, said, skipped


def dry(home: Path, result: dict[str, Any], key_text: str = "") -> list[str]:
    """What :func:`check` would read, as counts (check_dry.py)."""
    from document_deliverables.support import check_dry

    return check_dry.dry(home, result, key_text)


def main(argv: Sequence[str] | None = None) -> int:
    from document_deliverables.support import check_dry

    return check_dry.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "ROUND2_SHARE",
    "round2_reserve",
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
