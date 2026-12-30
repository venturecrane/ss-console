"""What a tool or a broker verb was called before 2026-12-30, when "job" became "task" and "handover" "handed".

A seat takes its image first and its skills after, and the firm's workspace changes on its own, so for a while each says
the older names to an image that uses today's. The image therefore answers to both: every renamed tool is offered under
its older name too (``shared.tool_registration``), the name a hook is given is turned into today's before any gate
reads it (``shared.mcp_tool_names``), and the broker takes an older verb as today's (``workspace_broker/verbs.py``).
All of them, and what the image says it provides (``templates/gen-image-capabilities.py``), take the pairs from here.
No list is typed: the older name follows from today's.

Step F of docs/plans/product-definition/code-names.md takes this file and its readers out.

Standard library only: the workspace broker's own venv imports this file (templates/Dockerfile copies it there).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

#: "task" as the name's first word, or right after the kind of work it opens with. Deeper in, it is another system's
#: word (``practice_management_create_task_draft`` was never called anything else).
_TASK = re.compile(r"^((?:[a-z]+_)?)task_")
_HANDED = re.compile(r"^handed_")
#: In an argument, "tasks" as the last word: the list it asks for.
_TASKS = re.compile(r"_tasks$")


def older_name(name: str) -> str:
    """What ``name`` was called before, or ``name`` itself when it was never renamed."""
    return _TASK.sub(r"\1job_", _HANDED.sub("handover_", name))


def by_older_name(names: Iterable[str]) -> dict[str, str]:
    """``{older name: today's}`` for each of ``names`` that was renamed. An older name still in use is not one."""
    today = set(names)
    return {older: name for name in today if (older := older_name(name)) not in today}


def by_older_argument(arguments: Iterable[str]) -> dict[str, str]:
    """``{older name: today's}`` for each of a tool's ``arguments`` that was renamed."""
    today = set(arguments)
    return {older: name for name in today if (older := _TASKS.sub("_jobs", name)) not in today}


__all__ = ["by_older_argument", "by_older_name", "older_name"]
