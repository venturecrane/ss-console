"""The jobs runner on the path, as the workspace runs the seat driver (bin/ops-workrunner-run's PYTHONPATH):
the driver names a delivery's folder by the drafting lane's own code (jobs/drafting/folder.py)."""

from __future__ import annotations

import sys
from pathlib import Path

_JOBS = str(Path(__file__).resolve().parents[2] / "runners" / "jobs")
if _JOBS not in sys.path:
    sys.path.insert(0, _JOBS)
