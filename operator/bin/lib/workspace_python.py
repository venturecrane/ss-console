"""The shell line that runs one of the Document Deliverables System's programs in a workspace's own checkout, for a
reader on smd-ops (work-health.py --machines).

smd-ops follows main by itself and a workspace pulls only when idle, so the checkout asked is on either side of a move.
The line looks at what is there: the package by the name it has, the venv that is made. A checkout from before
2026-12-30 has ``eight`` and ``workrunner_adapters``; one that has just pulled has no ``runners/tasks/.venv`` until its
next tick makes it, and its old one still runs. The older names go in slice F of
docs/plans/product-definition/code-names.md.
"""

from __future__ import annotations

PACKAGE, SUPPORT = "document_deliverables", "support."


def run_in_checkout(module: str, args: str, then: str = "") -> str:
    """``module`` of the package (``record``, ``support.handed``) run with ``args``, its own errors dropped, then
    ``then`` in the same subshell. Runs nothing where there is no venv."""
    was = f"workrunner_adapters.{module.removeprefix(SUPPORT)}" if module.startswith(SUPPORT) else f"eight.{module}"
    file = f"{PACKAGE}/{module.replace('.', '/')}.py"
    return (
        'r="$HOME/dev/ss-console/operator"; py="$r/runners/tasks/.venv/bin/python"; '
        '[ -x "$py" ] || py="$r/runners/jobs/.venv/bin/python"; '
        '[ -x "$py" ] && (cd "$r" && export PYTHONPATH="$r:$r/runners/tasks:$r/runners/jobs" && '
        f'{{ if [ -f {file} ]; then "$py" -m {PACKAGE}.{module} {args}; else "$py" -m {was} {args}; fi; }} '
        f"2>/dev/null{then}); "
    )
