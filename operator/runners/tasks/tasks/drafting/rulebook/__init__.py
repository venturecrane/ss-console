"""The firm's phrase book section of ``drafting-firm.yaml`` (``book``), checked
when the firm's settings load."""

from __future__ import annotations

# Submodules are imported by name where used (``from .rulebook import stage``), never here:
# ``firm.py`` imports ``book`` to validate the firm file, and the fleet CLI runs that
# validator in a bare interpreter with only pyyaml (bin/lib/fleet/work_kind_validate.py).
