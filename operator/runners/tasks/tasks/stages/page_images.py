"""Page pictures for a model, held a bounded group at a time.

WHY (2026-12-09). A demand task was killed by its 3 GB memory cap: it rendered
every queued page to a base64 PNG before the first was read, so memory grew with
the file. :func:`byte_groups` cuts a lazy source into groups of at most
:data:`GROUP_B64_BUDGET` encoded bytes, for a batch submission that has to hold
its pictures: one group is held at a time. :data:`RENDER_LOCK` serializes
rendering (under concurrency it once returned None for 166 cited pages).
"""

from __future__ import annotations

import threading
from typing import Callable, Generator, Iterable, TypeVar

T = TypeVar("T")

#: Encoded page pictures one batch submission holds. The Batch API takes at
#: most 256 MB a batch, and the SDK copies the body as it serializes it, so a
#: group costs about twice this while it is sent; one group is held at a time.
GROUP_B64_BUDGET = 200_000_000

#: One render at a time, in every thread (see the module note).
RENDER_LOCK = threading.Lock()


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
