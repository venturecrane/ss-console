"""A policy-limits demand and its records gap audit: the law pack's demand job (packs/law_ca/demand/job.py).

Everything the old lane decided in code stays code: the lay-out before the job (jobs/demand/workspace_layout.py)
decides the premise, the variant, who signs and the amount; code admits the bills two reads agree on, writes
the record's fields into the letter, writes the gap audit and the coverage report, and holds a letter its own
checks refuse. The runs only transcribe, read bills, take notes on a large file, draft and check.
"""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.demand import job

JOB = job.DemandJob(job.spec(), Path(__file__).parent)
run_step = JOB.run_step
check_step = JOB.check_step
