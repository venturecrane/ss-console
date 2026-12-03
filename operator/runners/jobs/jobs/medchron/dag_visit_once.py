"""The ``visit_once`` row's three hooks (2026-12-02), split out of ``dag.py``
so it stays under the size ceiling.

``visit_once`` is imported when it runs, not when the order is read: the
order is read by the broker, the rehearsal and the goldens, none of which
runs the stage.
"""

from __future__ import annotations

from typing import Any


def run(sr: Any) -> int:
    from ..stages import visit_once

    return int(visit_once.run(sr))


def unpaid(sr: Any) -> bool:
    from ..stages import visit_once

    return bool(visit_once.unpaid(sr))


def rehearse(sr: object) -> list[str]:
    from ..stages import visit_once

    fn = getattr(visit_once, "rehearse", None)
    return list(fn(sr)) if fn is not None else ["visit_once: no $0 report"]
