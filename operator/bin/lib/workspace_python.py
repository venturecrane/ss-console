"""The shell line that runs one of the Document Deliverables System's programs in a workspace's own checkout, for a
reader on smd-ops (work-health.py --machines).

smd-ops follows main by itself and a workspace pulls only when idle, so the checkout asked is on either side of a move.
The line looks at what is there: the package by the name it has, the venv that is whole. A checkout from before
2026-12-30 has ``eight`` and ``workrunner_adapters``; one that has just pulled has no ``runners/tasks/.venv`` until its
next tick makes it, and its old one still runs. The older names go in slice F of
docs/plans/product-definition/code-names.md.

A venv is whole by the stamp the last step of its making writes (ops-machine/run ``tasks_venv``), the sha256 of the pins
it holds: one whose making failed has a python and none of our packages (2026-12-30). The one at the checkout's pins is
taken first, the newer place before the older; then one made whole from other pins. A program that cannot run prints no
last word (``EIGHTLISTED`` and the like), and each reader says such an answer was not read, never that it lists nothing.
"""

from __future__ import annotations

PACKAGE, SUPPORT = "document_deliverables", "support."


def run_in_checkout(module: str, args: str, then: str = "") -> str:
    """``module`` of the package (``record``, ``support.handed``) run with ``args``, its own errors dropped, then
    ``then`` in the same subshell. Runs nothing where no venv is whole."""
    was = f"workrunner_adapters.{module.removeprefix(SUPPORT)}" if module.startswith(SUPPORT) else f"eight.{module}"
    file = f"{PACKAGE}/{module.replace('.', '/')}.py"
    return (
        'r="$HOME/dev/ss-console/operator"; py=; '
        'pins="$({ sha256sum || shasum -a 256; } < "$r/requirements/jobs.txt" 2>/dev/null | cut -c1-64)"; '
        'for want in "$pins" "?*"; do for v in tasks jobs; do v="$r/runners/$v/.venv"; '
        'case "$(cat "$v/.jobs-pins.sha256" 2>/dev/null)" in '
        '$want) [ -n "$want" ] && [ -z "$py" ] && [ -x "$v/bin/python" ] && py="$v/bin/python";; esac; done; done; '
        '[ -n "$py" ] && (cd "$r" && export PYTHONPATH="$r:$r/runners/tasks:$r/runners/jobs" && '
        f'{{ if [ -f {file} ]; then "$py" -m {PACKAGE}.{module} {args}; else "$py" -m {was} {args}; fi; }} '
        f"2>/dev/null{then}); "
    )
