"""The shell line that runs one of the Document Deliverables System's programs in a workspace's own checkout, for a
reader on smd-ops (work-health.py --machines).

The venv is whole by the stamp the last step of its making writes (ops-machine/run ``tasks_venv``): one whose making
failed has a python and none of our packages (2026-12-30). One made whole from other pins than the checkout's is still
asked. A program that cannot run prints no last word (``EIGHTLISTED`` and the like), and each reader says such an answer
was not read, never that it lists nothing.
"""

from __future__ import annotations


def run_in_checkout(module: str, args: str, then: str = "") -> str:
    """``module`` of the package (``record``, ``support.handed``) run with ``args``, its own errors dropped, then
    ``then`` in the same subshell. Runs nothing where the venv is not whole."""
    return (
        'r="$HOME/dev/ss-console/operator"; py="$r/runners/tasks/.venv/bin/python"; '
        '[ -s "$r/runners/tasks/.venv/.jobs-pins.sha256" ] && [ -x "$py" ] && '
        '(cd "$r" && export PYTHONPATH="$r:$r/runners/tasks" && '
        f'"$py" -m document_deliverables.{module} {args} 2>/dev/null{then}); '
    )
