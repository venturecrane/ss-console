"""Responses to served discovery: the law pack's document job (documents/job.py) with this kind's Spec.

What responses need that an example alone does not give: the served papers, answered request by request
with each request's text as served, and the exhibits a production response points at. So its documents
list numbered requests (the check gives each a verdict) and may name exhibits (a document that names one
never made is held). Its briefs are discovery/briefs.py.
"""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.discovery import briefs
from packs.law_ca.discovery import exhibits as draft_exhibits
from packs.law_ca.documents import job

SPEC = job.Spec(
    draft_brief=briefs.draft,
    check_brief=briefs.check,
    checker_codes=briefs.CHECKER_CODES,
    need_codes=briefs.NEED_CODES,
    numbered=True,
    exhibits=True,
    code_codes=draft_exhibits.CODES,  # what code notes about the exhibits it cut (discovery/exhibits.py)
    keeps_format=True,  # each paragraph spaced and each heading underlined as the firm's are (format_check.py)
)
JOB = job.Job(SPEC, Path(__file__).parent)
run_step = JOB.run_step
check_step = JOB.check_step
