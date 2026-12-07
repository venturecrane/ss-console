"""A set of written discovery our client propounds: the law pack's document job (documents/job.py) with this kind's one note.

``KIND.needs`` is what this kind needs that a finished example alone does not give; the rest of the task is
the general one (documents/briefs.py). Its documents carry no numbered requests and no exhibits, so the
check's findings are the document's own.
"""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.documents import briefs, job

KIND = briefs.Kind(
    words="set of written discovery requests",
    needs=(
        "who each set goes to (the party the request names, as the pleadings name them) and what the "
        "pleadings put at issue. Ask only about what is at issue, one document for each kind of set the "
        "request names, every request numbered in order and the definitions in the firm's own form."
    ),
    questions={
        "set_unclear": "the request does not say which kind of set to make or which party it goes to",
    },
)
JOB = job.Job(job.general(KIND), Path(__file__).parent)
run_step = JOB.run_step
check_step = JOB.check_step
