"""Documents from one matter: the law pack's records job (packs/law_ca/records/job.py), with this kind's words
and the rules records_contract holds every selection to (records/rules.py)."""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.records import job, rules

JOB = job.Records(Path(__file__).parent, rules.from_contract())
run_step = JOB.run_step
check_step = JOB.check_step
