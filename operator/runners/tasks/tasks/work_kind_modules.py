"""The task runner's kinds of work, every one started from one table by ``start_lanes``.

Each kind of work lives in its own module and exposes ``start_lane(d, stop=,
poll_seconds=)``, which builds the kind of work from the seat's shared settings ``d``
(``daemon.build``) and returns its thread, or None when this seat has no queue
for it; one that fails to start is logged and stops nothing else.

The kind modules are imported only inside ``_module``, when a kind of work is started,
never at this module's import: the runner core imports no kind of work
(``tests/test_runner_core_imports_no_work_kind.py`` imports this module and checks).
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable

logger = logging.getLogger("tasks.daemon")

#: The kinds of work, in start order. A name not in ``_module`` is refused. The
#: chronology is last, where it started before it was a kind of work (it ran on the
#: main thread after the others were up).
WORK_KINDS = (
    "demand_work_kind",
    "drafting_work_kind",
    "litigation_work_kind",
    "negotiation_work_kind",
    "medchron",
)

#: Kinds of work started whatever the seat authors, as they were before ADR 0100's
#: predicate existed, so its arrival changed nothing for them: the chronology
#: carries the daemon's own liveness (``tick``, ``heartbeat.json``, which the
#: self-test's daemon-ticking check reads), and the demand kind gates itself on
#: its queue env (``SMD_DEMAND_QUEUE_DIR``, empty unless the seat authors it).
UNGATED = frozenset({"medchron", "demand_work_kind"})


def _module(name: str) -> Any:
    """A kind module by name, from a fixed table (imported only when started)."""
    if name == "medchron":
        from .medchron import work_kind as medchron_work_kind

        return medchron_work_kind
    if name == "demand_work_kind":
        from . import demand_work_kind

        return demand_work_kind
    if name == "drafting_work_kind":
        from . import drafting_work_kind

        return drafting_work_kind
    if name == "litigation_work_kind":
        from . import litigation_work_kind

        return litigation_work_kind
    if name == "negotiation_work_kind":
        from . import negotiation_work_kind

        return negotiation_work_kind
    raise ValueError(f"no kind module {name!r}")


#: The entrypoint's list of the kinds of work this seat authors (ADR 0100). Unset means
#: an entrypoint from before ADR 0100: every kind of work starts, as it did then.
AUTHORED_ENV = "SMD_AUTHORED_KINDS"


def authored(work_kind: str) -> bool:
    """True when the seat authors ``lane`` (``demand_work_kind`` -> ``demand``)."""
    words = os.environ.get(AUTHORED_ENV)
    return words is None or work_kind.removesuffix("_work_kind") in words.replace(",", " ").split()


def _forget(d: Any, name: str) -> None:
    """Remove a kind's beat and tick left by an earlier boot that ran it: the
    files sit on the volume and would claim a kind of work this daemon does not run
    (2026-10-31, pilot-smokeball: four releases waited 3 h on them)."""
    run_dir = getattr(d, "run_dir", None)
    if run_dir is None:
        return
    for leftover in (f"{name}-heartbeat.json", f"{name}-tick"):
        try:
            (run_dir / leftover).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("could not remove %s: %s", leftover, exc)


def start_work_kinds(d: Any, *, stop: Callable[[], bool], poll_seconds: float) -> list[Any]:
    """Start each authored kind of work; returns the threads that started, which the daemon
    joins on a Machine stop so a kind's child drains instead of being cut."""
    threads: list[Any] = []
    for work_kind in WORK_KINDS:
        if work_kind not in UNGATED and not authored(work_kind):
            logger.info("%s not started: this seat does not author it", work_kind)
            _forget(d, work_kind.removesuffix("_work_kind"))
            continue
        try:
            t = _module(work_kind).start_work_kind(d, stop=stop, poll_seconds=poll_seconds)
        except Exception:  # logged with its trace; the other kinds of work keep running
            logger.exception("%s not started", work_kind)
            continue
        if t is not None:
            threads.append(t)
    return threads


__all__ = ["WORK_KINDS", "UNGATED", "start_work_kinds"]
