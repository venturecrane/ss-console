"""Page pictures for a model, rendered one page at a time: the one home every
stage that sends a page's image to a model draws its pictures from.

WHY (2026-12-09). The firm's demand job was killed at 4:39 PM MST by its
3 GB memory cap (the kernel's out-of-memory kill in the demand cgroup) while
it transcribed a pooled scan. ``demand/transcribe`` rendered EVERY queued page
to a base64 PNG before the first page was read and held the whole list until
the last reading came back: up to 4.5 MB a page, so a scan of a thousand pages
needed gigabytes at once. The chronology's ``vision`` stage gathered the same
way (its byte budget split the submissions, it bounded nothing held), and
``billing`` rendered a whole document, and in batch mode the whole billing
set, before the first call. Memory grew with the file, and the cap is shared:
the demand cgroup also holds the drafting, litigation, negotiation, casefile
and records lanes (``lane_memory.LANE_ENVS``).

Three pieces, each bounded by a count or a byte budget, never by a file:

* :class:`Pages` renders one page of one document when it is asked for,
  keeping at most one document open. Rendering is serialized under one lock
  (``billing``: rendering under concurrency once returned None for 166 cited
  pages), so a worker thread may render.
* :func:`stream_pool` runs a function over a lazy source with at most
  ``workers`` items pulled and not finished: a source that renders as it is
  pulled holds at most ``workers`` pictures.
* :func:`byte_groups` cuts a lazy source into groups of at most
  :data:`GROUP_B64_BUDGET` encoded bytes, for a batch submission that has to
  hold its pictures: one group is held at a time.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Generator, Iterable, TypeVar

T = TypeVar("T")

#: Encoded page pictures one batch submission holds. The Batch API takes at
#: most 256 MB a batch, and the SDK copies the body as it serializes it, so a
#: group costs about twice this while it is sent; one group is held at a time.
GROUP_B64_BUDGET = 200_000_000

#: One render at a time, in every thread (see the module note).
RENDER_LOCK = threading.Lock()


class Pages:
    """Renders a page of a document when asked, keeping only the document it
    rendered last open. ``render`` is ``stages.vision.render_page``'s shape:
    ``(page, log, name, pno) -> base64``. Use as a context manager, or call
    :meth:`close`."""

    def __init__(self, log: Callable[[str], None], render: Callable[..., str] | None = None) -> None:
        self.log = log
        self._render = render
        self._path: str | None = None
        self._doc: Any = None

    def _open(self, path: str) -> Any:
        import pymupdf

        if self._path != path:
            self.close()
            self._doc = pymupdf.open(path)
            self._path = path
        return self._doc

    def image(self, path: str, pno: int, name: str) -> str:
        """Page ``pno`` (1-based) of the document at ``path``, base64."""
        render = self._render
        if render is None:
            from .vision import render_page as render
        with RENDER_LOCK:
            doc = self._open(str(path))
            return render(doc[pno - 1], self.log, name, pno)

    def close(self) -> None:
        if self._doc is not None:
            self._doc.close()
        self._doc, self._path = None, None

    def __enter__(self) -> Pages:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def stream_pool(jobs: Iterable[T], fn: Callable[[T], None], workers: int) -> None:
    """``fn`` over ``jobs``, ``workers`` at once, pulling the next job only when
    a worker is free: a source that renders a page as it is pulled holds at
    most ``workers`` pages. The first exception any ``fn`` raises stops the
    pulling (a job pulled before it was seen returns without running), lets
    the running ones finish, and is raised here."""
    workers = max(1, int(workers))
    free = threading.BoundedSemaphore(workers)
    halt = threading.Event()
    errors: list[BaseException] = []
    lock = threading.Lock()

    def run(job: T) -> None:
        try:
            if not halt.is_set():
                fn(job)
        except BaseException as exc:  # noqa: BLE001 - raised to the caller below
            with lock:
                errors.append(exc)
            halt.set()
        finally:
            free.release()

    source = iter(jobs)
    try:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            while not halt.is_set():
                free.acquire()
                if halt.is_set():
                    free.release()
                    break
                try:
                    job = next(source)
                except StopIteration:
                    free.release()
                    break
                ex.submit(run, job)
    finally:
        close = getattr(source, "close", None)
        if close is not None:
            close()
    if errors:
        raise errors[0]


def byte_groups(
    items: Iterable[T], size: Callable[[T], int], budget: int | None = None
) -> Generator[list[T], None, None]:
    """``items`` in order, cut into groups whose ``size`` sums to at most
    ``budget`` (default :data:`GROUP_B64_BUDGET`; a single item over it is a
    group of its own). Lazy: the next group is pulled only when the caller
    asks for it, and a group handed out is EMPTIED then, so the caller's name
    for it does not hold its pictures while the next group is rendered. A
    caller that keeps a group past its loop body copies it."""
    budget = GROUP_B64_BUDGET if budget is None else budget
    group: list[T] = []
    total = 0
    for it in items:
        n = size(it)
        if group and total + n > budget:
            yield group
            group.clear()
            total = 0
        group.append(it)
        total += n
    if group:
        yield group
        group.clear()
