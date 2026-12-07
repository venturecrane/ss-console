"""A mediation brief: the law pack's document job (documents/job.py) with this kind's one note.

``KIND.needs`` is what this kind needs that a finished example alone does not give; the rest of the task is
the general one (documents/briefs.py). Its documents carry no numbered requests and no exhibits, so the
check's findings are the document's own.
"""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.documents import briefs, job

KIND = briefs.Kind(
    words="mediation brief",
    needs=(
        "the medical records and bills, and the facts on liability. Take every date, provider and amount "
        "from the record or bill it appears in, and every total from those amounts; take the liability "
        "facts from the file (the police report, the pleadings, discovery and correspondence)."
    ),
    questions={},
)
JOB = job.Job(job.general(KIND), Path(__file__).parent)
run_step = JOB.run_step
check_step = JOB.check_step
