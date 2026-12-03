"""The order's own check (``dag.validate_dag``) and ``dag.stages_from``, split
out of ``dag.py`` so it stays under the size ceiling; ``dag._validate`` is this
module's ``validate``, and ``dag.stages_from`` is re-exported from here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .dag import Stage


def validate(seq: tuple[Stage, ...]) -> list[str]:
    """Every `requires` and `invalidates` names a real stage that comes,
    respectively, before and after it."""
    problems: list[str] = []
    order = [s.name for s in seq]
    pos = {n: i for i, n in enumerate(order)}
    for s in seq:
        for r in s.requires:
            if r not in pos:
                problems.append(f"{s.name}: requires unknown stage {r!r}")
            elif pos[r] >= pos[s.name]:
                problems.append(f"{s.name}: requires {r!r} which comes later")
        for inv in s.invalidates:
            if inv not in pos:
                problems.append(f"{s.name}: invalidates unknown stage {inv!r}")
            elif pos[inv] <= pos[s.name]:
                problems.append(f"{s.name}: invalidates {inv!r} which comes earlier")
    for s in seq:
        if s.paid and s.external:
            problems.append(f"{s.name}: paid and external (a rehearsal must know which it is)")
    if len(set(order)) != len(order):
        problems.append("duplicate stage names")
    return problems


def stages_from(start: str | None, update: bool = False) -> list[Stage]:
    """The run's order (or an update's, ``dag.stages``) from `start` on."""
    from .dag import stages

    seq = stages(update)
    order = [s.name for s in seq]
    if start is None:
        return list(seq)
    if start not in order:
        raise KeyError(f"unknown stage {start!r}; known: {order}")
    return list(seq[order.index(start) :])
