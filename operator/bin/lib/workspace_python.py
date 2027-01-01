"""The shell line that runs one of the Document Deliverables System's programs in a workspace's own checkout, for a
reader on smd-ops (work-health.py --machines).

The venv that is there is asked, whole or not: an install takes its stamp away first (ops-machine/run ``tasks_venv``), so
one that failed leaves a venv with no stamp that requests still run on. A program that cannot run prints no last word (``EIGHTLISTED`` and the like), and each reader says such an answer
was not read, never that it lists nothing.
"""

from __future__ import annotations


def run_in_checkout(module: str, args: str, then: str = "") -> str:
    """``module`` of the package (``record``, ``support.handed``) run with ``args``, its own errors dropped, then
    ``then`` in the same subshell. Runs nothing where there is no venv."""
    return (
        'r="$HOME/dev/ss-console/operator"; py="$r/runners/tasks/.venv/bin/python"; '
        '[ -x "$py" ] && '
        '(cd "$r" && export PYTHONPATH="$r:$r/runners/tasks" && '
        f'"$py" -m document_deliverables.{module} {args} 2>/dev/null{then}); '
    )
