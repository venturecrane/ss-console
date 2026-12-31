"""Shared library modules for operator/bin/ scripts.

Modules:

* :mod:`decommission` — per-customer decommission sequence (issue #820).

The broker's modules read here import ``records_contract``, a package of its own. A program run from a checkout
finds the copy beside it: smd-ops pulls the checkout every few minutes and installs its Python packages only when
it is set up, so on 2026-12-31 a new import of that package stopped its hourly checks.
"""

import sys
from pathlib import Path

_CONTRACT = str(Path(__file__).resolve().parents[2] / "connectors" / "_contract")
if _CONTRACT not in sys.path:
    sys.path.append(_CONTRACT)  # appended: an installed copy still wins
