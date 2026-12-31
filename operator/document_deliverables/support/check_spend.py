"""What the checking agent (check_agent.py) may spend and how it is spread: the check's limit (:func:`limit_of`),
each unit's first call (:func:`first_costs`) and most (:func:`projected`), how many sections the limit covers
(:func:`choose`), and what first calls leave for second rounds and confirming reads (:func:`round2_reserve`).

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from document_deliverables.support import check_call, check_questions, prepare_reads, verify_reader
from document_deliverables.support.check_cache import key
from document_deliverables.support.check_questions import Material, Unit

#: The confirming reads a unit is projected at, and the size of a page an ask may add.
CONFIRMS_EACH, ASKED_PAGE = 2, 3000
#: The share of the check's limit held back from seeds for second rounds (a page opened or searched for) and
#: confirming reads, so a long document's asks still have room; the planted copies spend what is left after.
ROUND2_SHARE = 0.15


def limit_of(home: Path, want: float = math.inf) -> float:
    """What the check may spend: its projection, never past the row's side ceiling or the workspace's authored
    ``monitor.check_max_usd``. With no ``want``, the most any check of the row may spend (what seeds are figured
    against, facts_seeds ``allowed``)."""
    top = check_questions.check_max()
    return min(want, prepare_reads.side_ceiling(home), *([top] if top is not None else []))


def first_costs(run: Any, units: list[Unit]) -> list[float]:
    """Each unit's first call at its most; nothing when cached. Sections are chosen on this alone."""
    return [0.0 if run.cache.get(key(run.q, run.model, run.prefix, u)) is not None
            else check_call.project(u, run.q, run.model, run.prefix) for u in units]  # fmt: skip


def projected(run: Any, units: list[Unit]) -> list[float]:
    """Each unit's most, for the reservation: nothing when cached; else its first round asked twice, its further
    rounds (a planted copy's too) with as many asked pages as a section may add (each a picture, the dearer), each asked twice, and its
    confirming reads where the question confirms (``CONFIRMS_EACH`` single-page picture reads by the other model).
    Each call is still held against the purse on its own (check_agent ``Run.guarded``)."""
    from packs.law_ca.documents import models as model_table
    from document_deliverables.support import facts_question as fq

    confirm = verify_reader.project("x" * ASKED_PAGE, ["x" * 300], model_table.of(fq.CONFIRM_KEY), picture=True)
    out = []
    for u, first in zip(units, first_costs(run, units), strict=True):
        if not first:
            out.append(0.0)
            continue
        extra = [Material("picture", f"asked {i}", "x", layer="x" * ASKED_PAGE) for i in range(fq.EXTRA_PAGES)]
        wider = Unit(u.key, u.text, [*u.material, *extra], u.context)
        cost = 2 * first + 2 * (run.q.rounds - 1) * check_call.project(wider, run.q, run.model, run.prefix)
        if "planted" not in u.context and run.q.confirm is not None:  # a planted copy has the same rounds, no confirm
            cost += CONFIRMS_EACH * confirm
        out.append(cost)
    return out


def choose(costs: list[float], ceiling: float) -> int:
    """How many units, in order, the ceiling covers."""
    total, n = 0.0, 0
    for c in costs:
        if total + c > ceiling + 1e-9:
            break
        total, n = total + c, n + 1
    return n


def round2_reserve(ceiling: float, first: float = 0.0) -> float:
    """What first calls costing ``first`` leave for second rounds and confirming reads, at most :data:`ROUND2_SHARE`
    of the limit; seeds never take it, plants run only from what those leave."""
    return max(0.0, min(ROUND2_SHARE * max(0.0, ceiling), ceiling - first))


def billed(exc: BaseException) -> bool:
    """Whether a call that failed may still have been billed: anything but a refusal before any answer (verify_reader
    ``Unavailable`` marked ``permanent``: no key, or a request the model refuses), so a call cut short after it
    streamed (a deadline, a stall) stays charged in the check's purse."""
    return not (isinstance(exc, verify_reader.Unavailable) and exc.permanent)


__all__ = ["ASKED_PAGE", "CONFIRMS_EACH", "ROUND2_SHARE", "billed", "choose", "first_costs", "limit_of", "projected",
           "round2_reserve"]  # fmt: skip
