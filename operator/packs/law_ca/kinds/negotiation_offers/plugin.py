"""The negotiation watch's slot: the law pack's negotiation job (packs/law_ca/negotiation/job.py).

The kind writes no words to the firm: what the firm is emailed is composed by the seat's code from the
row it enters (runners/tasks/tasks/negotiation/notice.py); its stops are kind.toml's.
"""

from __future__ import annotations

from packs.law_ca.negotiation import job

run_step = job.run_step
check_step = job.check_step
