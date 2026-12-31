"""The independent read's calls side by side (result_verify.py): one document's page chunks read at most
:data:`AT_ONCE` at a time, in place of one after another.

WHY (2026-12-22). Each chunk was read in a line, reader A over every chunk then reader B, and a check stops starting
calls after its wall bound (result_verify ``WALL_S``); a long chronology (hundreds of pages) could not be read inside
the forty minutes a filing waits (verify_wait.py), so it filed unread (``verify_unreached``).

WHAT STAYS THE SAME. The calls made, their order within a chunk, the cache keys and the verdicts: only the chunks'
order in time changes. What stops the reading (the wall bound, the row's gate, an unreachable reader) stops it here
too: no call starts after the first of them, a call already running is let finish and its verdicts cached, then the
first failure is raised to the caller as it was before. A stop request to the process (verify_wait ``cut_short``,
raised in the main thread, which only waits here) is the same: new calls stop, the running ones finish, it is raised.

THE BOUND. Each call is a model request through the workspace's root wrapper (wrapper_api ``WrapperClient``: two
short-lived processes that wait on the network, ``--api-ready`` and ``--api``), so the cost of a call held open is a
waiting process, not CPU. Four is the width the workspace already runs through the same wrapper on the same key (the
litigation read passes' default ``read_workers``, tasks/litigation/firm.py; the exhibit reads' ``CONCURRENCY``,
tasks/drafting/exhibit_reads.py), so a check beside them does not open a new kind of load on the key's rate limit.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import TypeVar

#: The most calls of one check in flight at once (module doc, THE BOUND).
AT_ONCE = 4
#: How long the waiting thread sleeps between looks, so a stop request is seen promptly.
LOOK_S = 1.0

T = TypeVar("T")
R = TypeVar("R")
V = TypeVar("V")


class Stopped(Exception):
    """A call of this read failed earlier: no new call starts (the first failure is what the caller sees)."""


class Pool:
    """The read's calls at most ``at_once`` at a time, and the first failure among them."""

    def __init__(self, at_once: int = AT_ONCE) -> None:
        self.at_once = max(1, int(at_once))
        self._lock = threading.Lock()
        self.failed: BaseException | None = None
        #: The most calls that were in flight together (for the tests and the dry run's report).
        self.peak = 0
        self._live = 0

    def start(self, check: Callable[[], None]) -> None:
        """Before a call: raises :class:`Stopped` once a call has failed, else runs ``check`` (the wall bound and
        the row's gate), one thread at a time; a failure of ``check`` stops every later call."""
        with self._lock:
            if self.failed is not None:
                raise Stopped
            try:
                check()
            except BaseException as exc:
                self.failed = exc
                raise
            self._live += 1
            self.peak = max(self.peak, self._live)

    def done(self) -> None:
        """After a call that :meth:`start` let begin, whatever its ending."""
        with self._lock:
            self._live -= 1

    def fail(self, exc: BaseException) -> None:
        with self._lock:
            if self.failed is None and not isinstance(exc, Stopped):
                self.failed = exc

    def each(self, fn: Callable[[T], R], items: Sequence[T]) -> list[R]:
        """``fn`` of every item, at most :attr:`at_once` at a time, the answers in the items' order. The first
        failure stops new calls; the calls running are let finish; then that failure is raised."""
        if self.failed is not None:
            raise self.failed
        if not items:
            return []

        def one(item: T) -> R:
            try:
                return fn(item)
            except BaseException as exc:
                self.fail(exc)
                raise

        pool = ThreadPoolExecutor(max_workers=min(self.at_once, len(items)), thread_name_prefix="verify")
        futures: list[Future[R]] = []
        try:
            for item in items:
                futures.append(pool.submit(one, item))
            _wait_all(futures, self)
        except BaseException as exc:  # noqa: BLE001 - a stop request raised in the waiting thread: kept as a failure, raised below once the running calls finish
            self.fail(exc)
        finally:
            self._settle(pool, futures)
        if self.failed is not None:
            raise self.failed
        return [f.result() for f in futures]

    def _settle(self, pool: ThreadPoolExecutor, futures: list[Future[R]]) -> None:
        """Every call not yet begun never begins, and every running one finishes, however many stop requests arrive
        meanwhile (each kept as a failure, the first raised): nothing returns or raises with a call in flight, so its
        verdicts are cached and its spend is in the ledger before the caller settles."""
        while True:
            try:
                if self.failed is not None:
                    for f in futures:
                        f.cancel()
                pool.shutdown(wait=True, cancel_futures=self.failed is not None)
                return
            except BaseException as again:  # noqa: BLE001 - a repeated stop request: kept, and the wait goes on
                self.fail(again)


#: One chunk to read: its page's text, its (statement, sentence before) entries, and the control planted beside it.
Chunk = tuple[str, list[tuple[str, str]], "tuple[str, ...] | None"]


def once_each(pool: Pool, ask: Callable[[str, list[tuple[str, str]], "tuple[str, ...] | None"], "list[V] | None"],
              known: Callable[[str, str], V], chunks: Sequence[Chunk]) -> list[list[V] | None]:  # fmt: skip
    """``ask(page, entries, planted)`` of every chunk side by side, each chunk's verdicts in its entries' order (None
    where ``ask`` gave None). A statement on a page that an earlier chunk of these also carries is sent with that
    chunk only and read back from the cache (``known(statement, page)``) afterwards: the calls one chunk after
    another would make, where a later chunk finds it cached."""
    seen: set[tuple[str, str]] = set()
    mine: list[list[int]] = []
    for page, entries, _c in chunks:
        mine.append([k for k, (s, _b) in enumerate(entries) if (s, page) not in seen])
        seen |= {(s, page) for s, _b in entries}

    def one(n: int) -> list[V] | None:
        page, entries, planted = chunks[n]
        own = [entries[k] for k in mine[n]]
        return ask(page, own, planted) if own or planted else []

    got = pool.each(one, range(len(chunks)))
    out: list[list[V] | None] = []
    for n, (page, entries, _c) in enumerate(chunks):
        said = got[n]
        by = dict(zip(mine[n], said, strict=True)) if said is not None else {}
        out.append(None if said is None else [by[k] if k in by else known(e[0], page) for k, e in enumerate(entries)])
    return out


def _wait_all(futures: list[Future[R]], pool: Pool) -> None:
    left = set(futures)
    while left:
        _done, pending = wait(left, timeout=LOOK_S, return_when=FIRST_COMPLETED)
        left = set(pending)
        if pool.failed is not None:
            for f in left:
                f.cancel()


__all__ = ["AT_ONCE", "Chunk", "Pool", "Stopped", "once_each"]
