"""The firm's litigation status list: the law pack's litigation job (packs/law_ca/litigation/job.py).

The kind writes no words to the firm and decides no date: the seat's code admits every date from the staged
namings (runners/jobs/jobs/litigation/decide.py) and builds the list; its stops are kind.toml's.
"""

from __future__ import annotations

from packs.law_ca.litigation import job

run_step = job.run_step
check_step = job.check_step
