"""The commands ``jobs`` registers on this build (``tasks/__main__._tree``), named without importing the CLI.

``work_kind_proof.runs_on_seat`` reads this so a kind never starts a child for a command that is gone. It is
a plain list, not an import of ``tasks.__main__``: that would put every command's modules in every kind's
import closure (``bin/lib/work_kind_fingerprints.py``), and a fix to one kind would pause the others' tasks on a
release. ``tests/test_work_kind_runs_on_seat.py`` holds it equal to the CLI's own tree.
"""

from __future__ import annotations

VERBS: frozenset[str] = frozenset(
    {
        "firmbase",
        "lane-proof",
        "library-list",
        "library-setup",
        "library-stock",
        "litigate",
        "litigate-d12-seed",
        "rewake",
        "validate-config",
    }
)

__all__ = ["VERBS"]
