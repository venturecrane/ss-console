"""The visit-first rows' hooks (plan chron-visit-first), split out of
``dag.py`` so it stays under the size ceiling.

``visit_cut``: the unit's visits form is decided and recorded here, at the
first start (``form.visits_form``), before the cut reads it; a redo begun in
a form this release no longer runs is refused, $0, to be submitted again
(``form.redo_resubmit``).

``visit_check`` runs for `visit_first` units only: in the `each_writeup` form
it spends nothing and changes nothing. Both stage modules are imported when
they run, not when the order is read: the order is read by the broker, the
rehearsal and the goldens, none of which runs a stage.
"""

from __future__ import annotations

from typing import Any

from . import form as FORM

#: ``visit_cut``'s exit for a redo begun in a form this release does not run
#: (REFUSED, $0; the redo is submitted again).
EXIT_RESUBMIT = 3
#: The dag's outcome words (``dag.REFUSED`` and the rest; ``dag`` imports this
#: module, so they are spelled here; ``test_state_budget_dag`` holds them equal).
REFUSED, HELD, FAILED = "refused", "held", "failed"
#: ``stages/visit_cut``'s exits (EXIT_PARTITION, EXIT_INFRA) and
#: ``stages/visit_check``'s (EXIT_HELD, EXIT_REPEAT, EXIT_INFRA), spelled as
#: numbers so reading the order imports no stage module.
CUT_PARTITION, CUT_INFRA = 4, 75
CHECK_HELD, CHECK_REPEAT, CHECK_INFRA = 2, 3, 75

VISIT_CUT_EXITS: dict[int, tuple[str, str]] = {
    EXIT_RESUBMIT: (
        REFUSED,
        "visit_cut refused: the redo began in a form this release no longer runs (the retired "
        "visit_once, or its windows seeded already written); nothing was spent, submit the redo again",
    ),
    CUT_PARTITION: (
        REFUSED,
        "visit_cut refused: the partition invariant failed (a page line in no kept section, no "
        "set-aside section with a named cover and no residual page); $0, nothing written",
    ),
    CUT_INFRA: (
        FAILED,
        "visit_cut incomplete: a page-labelling request was refused or cut off after its retries; every "
        "saved answer is kept and a rerun resumes it",
    ),
}
VISIT_CHECK_EXITS: dict[int, tuple[str, str]] = {
    CHECK_HELD: (
        HELD,
        "visit_check held: a number, drug or negation is not on a page its entry cites, or the entries "
        "leave out more of their kept pages than the threshold, after the repair; the firm is told nothing",
    ),
    CHECK_REPEAT: (
        HELD,
        "visit_check held: a visit has more than one entry after the re-cut (no repeats are shipped); "
        "the firm is told nothing",
    ),
    CHECK_INFRA: (
        FAILED,
        "visit_check incomplete: a repair request was refused or cut off after its retries; every saved "
        "answer is kept and a rerun resumes it",
    ),
}


def visit_cut(sr: Any) -> int:
    from ..stages import visit_cut as stage

    why = FORM.redo_resubmit(sr.slug_dir, sr.unit.unit, getattr(sr, "job", None))
    if why is not None:
        sr.log(f"VISIT_CUT REFUSED {sr.unit.unit}: {why}; nothing was spent, submit the redo again")
        return EXIT_RESUBMIT
    sr.log(f"visit_cut {sr.unit.unit}: visits form {FORM.visits_form(sr)}")
    return int(stage.run(sr))


def visit_first(sr: Any) -> bool:
    """The unit's recorded visits form is `visit_first`."""
    from .visits import record as R

    return R.is_visit_first(sr.slug_dir, sr.unit.unit)


def visit_check(sr: Any) -> int:
    if not visit_first(sr):
        sr.log(f"visit_check {sr.unit.unit}: the unit was written a window at a time; nothing to check")
        return 0
    from ..stages import visit_check as stage

    return int(stage.run(sr))


def visit_check_unpaid(sr: Any) -> bool:
    """True in the `each_writeup` form: the stage spends nothing."""
    return not visit_first(sr)
