"""A name a seat says two ways, heard as one, for the programs that read seats from outside.

The Product Definition renames what a seat writes. A seat says the new name once its image is released, and other
seats and past entries keep the old one, so a reader has to hear both. Here the new name is turned into the one the
readers already know, and nothing past this file sees two.
"""

from __future__ import annotations

import re
from typing import Any

#: The reason code of a task that waits on the seat for the Document Deliverables System: today's word, and the one
#: a renamed seat writes. It leads the reason, or follows one of the prefixes a reason may carry.
WAITING, WAITING_NEW = "lane_unproven", "task_for_workspace"
_WAITING_NEW = re.compile(rf"\A((?:refused: |proof run: )*){WAITING_NEW}(?![a-z0-9_])")

#: The seat's open-items page: the key its delivered tasks come under, today's and the renamed one.
OWED_TASKS, OWED_TASKS_NEW = "owed_jobs", "owed_tasks"


def heard_reason(reason: Any) -> str:
    """A reason with its code as the readers know it: ``task_for_workspace: <key>`` is
    ``lane_unproven: <key>``. Any other reason comes back as it is, and one that is not text as ""."""
    return _WAITING_NEW.sub(rf"\g<1>{WAITING}", reason) if isinstance(reason, str) else ""


def owed_tasks(page: dict[str, Any]) -> list[Any]:
    """The open-items page's delivered tasks, under whichever key the seat serves them."""
    return page.get(OWED_TASKS_NEW, page.get(OWED_TASKS)) or []
