"""The request planner, dry: the law pack's work_order job (packs/law_ca/work_order/job.py).

The kind writes no words to the firm and declares no effect: its order is kept for the seat job that runs
after it (planner design v2, PR 2); its stops are kind.toml's.
"""

from __future__ import annotations

from packs.law_ca.work_order import job

run_step = job.run_step
check_step = job.check_step
