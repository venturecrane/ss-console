"""The independent read's chunks side by side (verify_pool.py, result_verify ``_read_all``), with a fake reader that
takes time: no network, no model. Every statement, page and file name here is invented.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import result_verify as rv
from document_deliverables.support import still_ours, verify_pool, verify_reader
from document_deliverables.support import verify_statements as vs
from document_deliverables.support.verify_reader import Verdict

MODELS = ("model-one", "model-two")
SRC = "records-x.pdf"


class Slow:
    """A fake reader: every call waits ``delay`` and is recorded; the most calls in flight together is kept.
    ``careless`` answers the planted control ``states``; ``down_at`` raises Unavailable on that call (from 1), and
    every call begun after it waits until ``pool`` has the failure: how many begin does not depend on the machine's
    speed (2026-12-23, eight began on a loaded CI runner while call four slept)."""

    pool: verify_pool.Pool | None = None

    def __init__(self, delay: float = 0.02, *, careless: bool = False, down_at: int = 0, permanent: bool = False):
        self.delay, self.careless, self.down_at, self.permanent = delay, careless, down_at, permanent
        self.calls: list[tuple[str, str, tuple[str, ...]]] = []
        self.live = self.peak = 0
        self._lock = threading.Lock()

    def verdict(self, model: str, s: str) -> Verdict:
        if s.startswith("planted"):
            return Verdict("states" if self.careless else "differs", "amount")
        if "wrong" in s:
            return Verdict("differs", "amount")
        if "unsure" in s:  # reader A is silent, reader B states it
            return Verdict("silent" if model == MODELS[0] else "states", "other")
        return Verdict("states", "other")

    def __call__(self, page: str, statements: list[str], before: list[str], *, model: str, home: Path,
                 client: Any = None) -> list[Verdict]:  # fmt: skip
        with self._lock:
            self.calls.append((model, page, tuple(statements)))
            n = len(self.calls)
            self.live += 1
            self.peak = max(self.peak, self.live)
        try:
            if self.down_at and n == self.down_at:
                raise verify_reader.Unavailable("unreachable", permanent=self.permanent)
            until = time.monotonic() + 10
            while self.down_at and n > self.down_at and self.pool.failed is None and time.monotonic() < until:
                time.sleep(0.001)
            time.sleep(self.delay)
            return [self.verdict(model, s) for s in statements]
        finally:
            with self._lock:
                self.live -= 1


def _plan(pages: int = 9, each: int = 3, docs: int = 1, crowded: int = 0) -> rv.Plan:
    """``docs`` documents over ``pages`` pages, ``each`` statements a page, every third one wrong and every fifth one
    unsure; page 2 also carries ``crowded`` more (past one chunk); one statement rests on two pages."""
    texts = {SRC: [f"Invented page {n} of the record." for n in range(1, pages + 1)]}
    out = rv.Plan([], texts)
    for d in range(docs):
        items = []
        for n in range(1, pages + 1):
            for k in range((each + crowded) if n == 2 else each):
                kind = "wrong" if k % 3 == 2 else "unsure" if k % 5 == 4 else "fine"
                st = vs.Statement(f"doc{d}.docx", "body", n, k + 1, f"Statement {d}-{n}-{k} is {kind}.", "", True)
                place = vs.Place(SRC, n, "claimed")
                items.append(rv.Item(st, [place], {(SRC, n): frozenset({"amount"})}))
        two = vs.Statement(f"doc{d}.docx", "body", 99, 1, f"Statement {d} on two pages is unsure.", "", True)
        items.append(rv.Item(two, [vs.Place(SRC, 3, "claimed"), vs.Place(SRC, 4, "claimed")]))
        doc = rv.Doc(f"doc{d}.docx", items)
        doc.control = (vs.Place(SRC, 1, "claimed"), ("planted one", "planted two"))
        out.docs.append(doc)
    return out


def _run(tmp_path: Path, reader: Slow, at_once: int, *, gate: Any = None, clock: Any = None,
         deadline: float = 1e9) -> rv.Run:  # fmt: skip
    home = tmp_path / f"home-{at_once}"
    home.mkdir(exist_ok=True)
    reader.pool = verify_pool.Pool(at_once)
    return rv.Run(home, reader, rv.Cache(home), MODELS, deadline, clock or time.monotonic, gate or (lambda: None),
                  pool=reader.pool)  # fmt: skip


def test_chunks_overlap_within_the_bound_and_read_what_one_at_a_time_reads(tmp_path: Path) -> None:
    pl = _plan(pages=10, crowded=14)  # page 2 spans two chunks
    one, many = Slow(), Slow()
    first = rv._read_all(_run(tmp_path, one, 1), pl)
    run = _run(tmp_path, many, verify_pool.AT_ONCE)
    assert rv._read_all(run, pl) == first
    assert first[0] and {f["code"] for f in first[0]} == {"fact_differs_from_page"}
    assert one.peak == 1 and 1 < many.peak <= verify_pool.AT_ONCE and run.pool.peak == many.peak
    assert Counter(one.calls) == Counter(many.calls)  # the same calls, each statement order kept within its call
    b_calls = [ss for m, _p, ss in many.calls if m == MODELS[1]]
    numbers = [[int(s.split()[1].split("-")[2]) for s in ss if s.count("-") == 2] for ss in b_calls]
    assert b_calls and all(n == sorted(n, reverse=True) for n in numbers)  # reader B: reverse order in a chunk
    assert not any("fine" in s for ss in b_calls for s in ss)  # B never reads what A found stated
    assert sum("two pages" in s for ss in b_calls for s in ss) == 2  # A silent on both pages: B reads both
    assert json.loads((run.home / rv.VERIFIED).read_text())["calls"] == len(many.calls)


def test_the_control_is_read_first_and_alone_and_twice_states_sets_the_document_aside(tmp_path: Path) -> None:
    reader = Slow(careless=True)
    found, missed, permanent = rv._read_all(_run(tmp_path, reader, verify_pool.AT_ONCE), _plan(pages=12))
    assert (found, missed, permanent) == ([], True, False)
    assert len(reader.calls) == 2 and all(m == MODELS[0] and "Invented page 1 " in p for m, p, _s in reader.calls)
    assert [ss[-1] for _m, _p, ss in reader.calls] == ["planted one", "planted two"]


def test_a_gate_that_refuses_mid_way_stops_every_new_call_and_is_raised(tmp_path: Path) -> None:
    asked = []
    lock = threading.Lock()

    def gate() -> None:
        with lock:
            asked.append(1)
            if len(asked) > 5:
                raise still_ours.RowHeld("owed-x")

    reader = Slow(delay=0.03)
    run = _run(tmp_path, reader, verify_pool.AT_ONCE, gate=gate)
    with pytest.raises(still_ours.RowHeld):
        rv._read_all(run, _plan(pages=20))
    assert len(reader.calls) == 5  # five passed the gate and finished; none began after the refusal
    kept = json.loads((run.home / rv.VERIFIED).read_text())["verdicts"]
    assert len(kept) == sum(len(ss) for _m, _p, ss in reader.calls)  # every call's verdicts cached


@pytest.mark.parametrize("permanent", [False, True])
def test_an_unreachable_reader_mid_way_is_not_verified_for_it_and_later_documents(tmp_path: Path, permanent) -> None:
    reader = Slow(delay=0.03, down_at=4, permanent=permanent)
    run = _run(tmp_path, reader, verify_pool.AT_ONCE)
    found, missed, gone = rv._read_all(run, _plan(pages=20, docs=2))
    assert [(f["code"], f["file"]) for f in found] == [("facts_not_verified", "doc0.docx"),
                                                       ("facts_not_verified", "doc1.docx")]  # fmt: skip
    assert missed is False and gone is permanent
    assert len(reader.calls) <= 4 + verify_pool.AT_ONCE - 1  # nothing new after the failure; the running finished
    kept = json.loads((run.home / rv.VERIFIED).read_text())["verdicts"]
    good = [ss for n, (_m, _p, ss) in enumerate(reader.calls, 1) if n != 4]
    assert len(kept) == len({s for ss in good for s in ss})


def test_past_the_wall_no_new_call_starts_and_what_was_read_is_kept(tmp_path: Path) -> None:
    ticks = iter(range(10_000))
    reader = Slow(delay=0.01)
    run = _run(tmp_path, reader, verify_pool.AT_ONCE, clock=lambda: next(ticks), deadline=6)
    found, _missed, _gone = rv._read_all(run, _plan(pages=20))
    assert [f["code"] for f in found] == ["facts_not_verified"]
    assert len(reader.calls) == 7  # the clock read before each call: 0..6 are inside the bound, 7 is not
    assert json.loads((run.home / rv.VERIFIED).read_text())["verdicts"]


def test_puts_from_many_threads_leave_one_whole_file_with_every_verdict(tmp_path: Path) -> None:
    cache = rv.Cache(tmp_path)

    def put(n: int) -> None:
        cache.put(MODELS[0], [(f"invented statement {n}-{k}", f"invented page {n}", Verdict("states", "date"))
                              for k in range(5)])  # fmt: skip
        cache.count()

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(put, range(64)))
    doc = json.loads((tmp_path / rv.VERIFIED).read_text())
    assert len(doc["verdicts"]) == 64 * 5 and cache.calls == 64
    assert not list(tmp_path.glob(".*.tmp"))
    again = rv.Cache(tmp_path)
    assert again.get(MODELS[0], "invented statement 9-3", "invented page 9") == Verdict("states", "date")


def test_projected_covers_what_the_read_spends_with_the_control_asked_twice(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(verify_reader, "project", lambda page, statements, model: 0.01 * len(statements))
    pl = _plan(pages=6, crowded=13)
    (tmp_path / "fresh").mkdir()
    limit = rv.projected(rv.Cache(tmp_path / "fresh"), MODELS, pl)

    class Second(Slow):
        """The first planting answered ``states``, the second not: the control's chunk is asked twice."""

        spent = 0.0

        def verdict(self, model: str, s: str) -> Verdict:
            return Verdict("states", "amount") if s == "planted one" else super().verdict(model, s)

        def __call__(self, page: str, statements: list[str], *a: Any, **k: Any) -> list[Verdict]:
            Second.spent += 0.01 * len(statements)
            return super().__call__(page, statements, *a, **k)

    reader = Second()
    rv._read_all(_run(tmp_path, reader, verify_pool.AT_ONCE), pl)
    assert [ss[-1] for _m, _p, ss in reader.calls[:2]] == ["planted one", "planted two"]
    assert 0 < Second.spent <= limit + 1e-9


def test_two_stop_requests_while_calls_run_raise_only_once_none_is_in_flight(tmp_path: Path) -> None:
    """FALSIFIER: let the second stop end the wait and ``each`` raises with a call still live, before its ledger row."""
    import os
    import signal

    from document_deliverables.support import verify_wait

    reader = Slow(delay=0.8)
    run = _run(tmp_path, reader, verify_pool.AT_ONCE)

    def stop_twice() -> None:
        for _ in range(2):
            time.sleep(0.3)
            os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=stop_twice, daemon=True).start()
    with pytest.raises(rv._Late), verify_wait.cut_short(rv._Late):
        run.pool.each(lambda n: reader("page", [f"invented {n}"], [""], model=MODELS[0], home=run.home), range(8))
    assert reader.live == 0 and len(reader.calls) == verify_pool.AT_ONCE  # all running finished, none started after


def test_two_interruptions_of_the_wait_leave_no_call_in_flight(tmp_path: Path, monkeypatch) -> None:
    reader = Slow(delay=0.3)
    run = _run(tmp_path, reader, verify_pool.AT_ONCE)
    real = verify_pool.ThreadPoolExecutor.shutdown
    hits = {"wait": 0, "shutdown": 0}

    def interrupted_wait(*a: Any, **k: Any) -> Any:
        hits["wait"] += 1
        raise RuntimeError("first interruption")

    def interrupted_shutdown(self: Any, *a: Any, **k: Any) -> None:
        hits["shutdown"] += 1
        if hits["shutdown"] == 1:
            raise KeyError("second interruption")
        real(self, *a, **k)

    monkeypatch.setattr(verify_pool, "wait", interrupted_wait)
    monkeypatch.setattr(verify_pool.ThreadPoolExecutor, "shutdown", interrupted_shutdown)
    with pytest.raises(RuntimeError, match="first interruption"):
        run.pool.each(lambda n: reader("page", [f"invented {n}"], [""], model=MODELS[0], home=run.home), range(8))
    assert reader.live == 0 and hits == {"wait": 1, "shutdown": 2}  # both interruptions seen, the wait went on


def test_one_statement_repeated_on_a_page_across_chunks_is_sent_once_and_read_as_one_at_a_time(tmp_path: Path,
                                                                                            monkeypatch) -> None:  # fmt: skip
    monkeypatch.setattr(verify_reader, "project", lambda page, statements, model: 0.01 * len(statements))
    texts = {SRC: ["Invented page one.", "Invented page two."]}
    pl = rv.Plan([], texts)
    items = [rv.Item(vs.Statement("d.docx", "body", n, 1, "The same invented sentence is unsure.", "", True),
                     [vs.Place(SRC, 2, "claimed")]) for n in range(30)]  # fmt: skip
    pl.docs.append(rv.Doc("d.docx", items))
    assert len(rv.chunks(pl.docs[0], texts)) == 3
    (tmp_path / "fresh").mkdir()
    limit = rv.projected(rv.Cache(tmp_path / "fresh"), MODELS, pl)

    class Priced(Slow):
        spent = 0.0

        def __call__(self, page: str, statements: list[str], *a: Any, **k: Any) -> list[Verdict]:
            type(self).spent += 0.01 * len(statements)
            return super().__call__(page, statements, *a, **k)

    one, many = Priced(), Priced()
    first = rv._read_all(_run(tmp_path, one, 1), pl)
    Priced.spent = 0.0
    assert rv._read_all(_run(tmp_path, many, verify_pool.AT_ONCE), pl) == first
    assert Counter(one.calls) == Counter(many.calls) and len(many.calls) == 2  # one call each reader, not three
    assert Priced.spent <= limit + 1e-9
