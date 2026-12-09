"""Documents from one matter's file: the law pack's matter_documents job (packs/law_ca/matter_documents/job.py).

The kind writes no words to the firm: every reply is written by the seat's code from the staged record
(records_contract.replies); its stops are kind.toml's.
"""

from __future__ import annotations

from packs.law_ca.matter_documents import job

run_step = job.run_step
check_step = job.check_step
