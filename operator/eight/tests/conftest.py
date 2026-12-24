"""The jobs runner on the path, as bin/ops-monitor's PYTHONPATH has it."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "runners" / "jobs"))
