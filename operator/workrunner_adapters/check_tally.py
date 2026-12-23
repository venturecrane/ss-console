"""What the checking agent (check_agent.py) makes of its answers once they are in: the findings of split sentences
(:func:`cleared`), the planted copies (:func:`plants`), the second copy of a section whose plant was missed
(:func:`again`), whether every section read was proven (:func:`proven`), and the catch-rate record (:func:`rate`).

PROOF. A planted copy read whole that caught fewer of its plants than were planted (a plant on a sentence the real
read flagged is not counted) is a missed plant. Its section is read once more, as one more planted copy with another
seed. Caught there, the section is proven; missed again, the check adds ``facts_not_verified`` (or, once the wait
has passed, ``verify_unreached``) beside every real refusal, which stands as it would (check_agent ``_ask_all``).
Room for one planted copy is held back from the real reads (:func:`reserve`). A copy with no
room for its reading is unread: not proven, never a miss, and counted in the note's ``unread``. Proof is decided from the cached answers as well as fresh ones, so a rerun on unchanged files reaches the same
verdict at no cost; the rate counts only fresh reads. Only a question that declares ``proof`` holds on a miss.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import hashlib
from typing import Any

from workrunner_adapters import facts_plants
from workrunner_adapters.check_questions import Unit

Answered = tuple[list[dict[str, Any]], Unit] | None
PLANT, AGAIN = ":plant", ":again"


def cleared(real: list[Unit], answered: dict[str, Answered]) -> dict[str, list[dict[str, Any]]]:
    """Each answered unit's findings on the sentences it owns. On a split sentence, one call's silence is not a
    reading: another call's ``wrong`` stands to the confirming read, which reads every other lead page of the
    sentence (facts_question ``confirm``)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for u in real:
        if (a := answered.get(u.key)) is None:
            continue
        owns = u.context.get("owns")
        out[u.key] = [f for f in a[0] if not isinstance(owns, dict) or f.get("n") in owns]
    return out


def _seed(units: list[Unit]) -> str:
    return hashlib.sha256("".join(u.digest() for u in units).encode()).hexdigest()


def plants(run: Any, units: list[Unit]) -> list[Unit]:
    """Planted copies of the units read, in order, up to facts_plants ``SECTIONS``."""
    out: list[Unit] = []
    seed = _seed(units)
    for u in units:
        if len(out) >= facts_plants.SECTIONS or run.q.plants is None:
            break
        out += run.q.plants(run.ctx, u, seed) or []
    return out


def _base(p: Unit) -> str:
    return p.key.removesuffix(PLANT).removesuffix(AGAIN)


def _count(p: Unit, a: Answered, real: list[Unit], answered: dict[str, Answered]) -> tuple[int, int, int, int]:
    """(caught, planted, false flags, sentences) of one planted copy read whole; a plant on a sentence the real
    read flagged is not counted."""
    if a is None:
        return 0, 0, 0, 0
    base = next((answered.get(u.key) for u in real if u.key == _base(p)), None)
    flagged = {f["n"] for f in (base[0] if base else [])}
    owns = p.context.get("owns")
    owned = {n for n, how in owns.items() if how == "whole"} if isinstance(owns, dict) else set()
    mine = [n for n in p.context["planted"] if n not in flagged]
    false = len({f["n"] for f in a[0]} & owned - set(p.context["planted"]) - flagged)
    return len(facts_plants.caught(mine, a[0])), len(mine), false, len(owned)


def _missed(p: Unit, real: list[Unit], answered: dict[str, Answered]) -> bool:
    caught, planted, _f, _s = _count(p, a := answered.get(p.key), real, answered)
    return a is not None and caught < planted


def again(run: Any, units: list[Unit], first: list[Unit], answered: dict[str, Answered]) -> list[Unit]:
    """One more planted copy, with another seed, of each section whose first copy (fresh or cached) missed a plant;
    nothing when the question does not declare ``proof``. ``units`` are the units the first copies were made from."""
    if not run.q.proof or run.q.plants is None:
        return []
    seed, out = f"{_seed(units)}{AGAIN}", []
    for p in first:
        if _missed(p, units, answered) and (u := next((x for x in units if x.key == _base(p)), None)) is not None:
            out += [
                Unit(f"{u.key}{AGAIN}", c.text, c.material, c.context) for c in run.q.plants(run.ctx, u, seed) or []
            ]
    return out


def proven(real: list[Unit], second: list[Unit], answered: dict[str, Answered]) -> bool:
    """False when a section's second copy, read whole, missed a plant too."""
    return not any(_missed(p, real, answered) for p in second)


def reserve(run: Any, units: list[Unit], ceiling: float | None) -> float:
    """The room held back from the real reads for the first planted copy the units make, at its projection
    (check_spend ``projected``); nothing when there is no limit, no plant, or when it and the first section's first
    call do not both fit. A second copy is read from what is left after."""
    from workrunner_adapters import check_spend

    if ceiling is None or not (first := plants(run, units)[:1]):
        return 0.0
    cost = sum(check_spend.projected(run, first))
    lead = check_spend.first_costs(run, units[:1])
    return cost if cost + sum(lead) <= ceiling + 1e-9 else 0.0


def rate(run: Any, real: list[Unit], plants: list[Unit], answered: dict[str, Answered]) -> dict[str, Any] | None:
    """The catch-rate record of the planted copies read this run (facts_plants ``record``), second copies among
    them; when none could be read for want of room, or when no unit read this run could be planted, a record of
    planted 0 with the reason (``no_room``, ``none_plantable``) and how many units went unplanted. Proof
    (:func:`proven`) is decided apart from it, on cached answers too."""
    caught = planted = false = sentences = 0
    read = False
    for p in plants:
        if (a := answered.get(p.key)) is None or p.key in run.hits:
            continue
        read = True
        got = _count(p, a, real, answered)
        caught, planted, false, sentences = caught + got[0], planted + got[1], false + got[2], sentences + got[3]
    home, name = run.ctx.home, run.q.name
    unread = len([p for p in plants if p.key in run.starved])  # a copy no room was left for: said, never silent
    if not read and (starved := [p for p in plants if p.key in run.starved]):  # no room left: "no measure" recorded
        return facts_plants.record(
            home, name, 0, 0, 0, 0, True, reason="no_room", unplanted=len(starved), unread=unread
        )
    if not plants and (done := [u for u in real if answered.get(u.key) is not None and u.key not in run.hits]):
        return facts_plants.record(home, name, 0, 0, 0, 0, True, reason="none_plantable", unplanted=len(done))
    return facts_plants.record(run.ctx.home, run.q.name, caught, planted, false, sentences, read, unread=unread)


__all__ = ["AGAIN", "PLANT", "again", "cleared", "plants", "proven", "rate", "reserve"]
