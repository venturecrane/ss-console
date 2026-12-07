"""A set of written discovery our client propounds: the law pack's document job (documents/job.py) with this kind's one note.

``KIND.needs`` is what this kind needs that a finished example alone does not give; the rest of the task is
the general one (documents/briefs.py). A propounded set's requests are numbered, but there is no served
paper to hold each one against, so the check reads the set whole and confirms the numbering and the
addressee (``check_also``), and code holds the count the firm asked for (``counted``,
documents/code_checks.py). It names no exhibits.
"""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.documents import briefs, job

KIND = briefs.Kind(
    words="set of written discovery requests",
    needs=(
        "who each set goes to (the party the request names, as the pleadings name them) and what the "
        "pleadings put at issue. Ask only about what is at issue, one document for each kind of set the "
        "request names, every request numbered in order and the definitions in the firm's own form. When "
        "the request names more than one party and does not say which one the set goes to, do not choose: "
        'stop with "set_unclear". Write as many requests as the request asks for, and in result.json give '
        'each set "count_asked" (the number the request asks for, the low end of a range, null when it '
        'names none) and "count_written" (the number you wrote).'
    ),
    questions={
        "set_unclear": (
            "the request does not say which kind of set to make, or names more than one party without "
            "saying which one the set goes to"
        ),
    },
    check_also=(
        "Confirm the requests are numbered in order from 1 with no gap or repeat, and that the set goes to "
        "the party the request names."
    ),
    counted=True,
)
JOB = job.Job(job.general(KIND), Path(__file__).parent)
run_step = JOB.run_step
check_step = JOB.check_step
