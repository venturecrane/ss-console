"""A deposition outline: the law pack's document job (documents/job.py) with this kind's one note.

``KIND.needs`` is what this kind needs that a finished example alone does not give; the rest of the task is
the general one (documents/briefs.py). Its documents carry no numbered requests and no exhibits, so the
check's findings are the document's own.
"""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.documents import briefs, job

KIND = briefs.Kind(
    words="deposition outline",
    needs=(
        "the witness, named in the request, and the pleadings: the topics the pleadings put at issue that "
        "this witness can speak to, and for each the documents in the file to show the witness."
    ),
    questions={
        "witness_needed": "the request does not name the witness",
    },
)
JOB = job.Job(job.general(KIND), Path(__file__).parent)
run_step = JOB.run_step
check_step = JOB.check_step
