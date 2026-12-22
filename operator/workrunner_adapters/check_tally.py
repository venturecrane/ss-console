"""What the checking agent (check_agent.py) makes of its answers once they are in: the findings of split sentences
(:func:`cleared`) and the planted copies' catch-rate record (:func:`rate`)."""

from __future__ import annotations

from typing import Any

from workrunner_adapters import facts_plants
from workrunner_adapters.check_questions import Unit

Answered = tuple[list[dict[str, Any]], Unit] | None


def cleared(real: list[Unit], answered: dict[str, Answered]) -> dict[str, list[dict[str, Any]]]:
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


def rate(run: Any, real: list[Unit], plants: list[Unit], answered: dict[str, Answered]) -> dict[str, Any] | None:
    """The catch-rate record of the planted copies read this run (facts_plants ``record``); when none could be read
    for want of room, or when no unit read this run could be planted, a record of planted 0 with the reason
    (``no_room``, ``none_plantable``) and how many units went unplanted."""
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
    home, name = run.ctx.home, run.q.name
    if not read and (starved := [p for p in plants if p.key in run.starved]):  # no room left: "no measure" recorded
        return facts_plants.record(home, name, 0, 0, 0, 0, True, reason="no_room", unplanted=len(starved))
    if not plants and (done := [u for u in real if answered.get(u.key) is not None and u.key not in run.hits]):
        return facts_plants.record(home, name, 0, 0, 0, 0, True, reason="none_plantable", unplanted=len(done))
    return facts_plants.record(run.ctx.home, run.q.name, caught, planted, false, sentences, read)


__all__ = ["cleared", "rate"]
