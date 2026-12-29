"""Never put a seat on an image that cannot undo what a later image did to its stored names.

An image that carries ``task_tables.py`` settles the task tables, and its boot the task folder, to the names it
uses, whichever way that is. So a seat may go between two such images freely, and never from one back to an image
without it: that image would open its tables and folder under names that are no longer there and run on nothing.

What an image carries is read from the file list its own build recorded (image-capabilities.json ``paths``).
"""

from __future__ import annotations

from .d1 import FleetStore
from .r2 import R2
from .skills import capabilities_of

SETTLES = "/opt/workspace-broker/workspace_broker/task_tables.py"


def refusal(store: FleetStore, r2: R2, running: str, image: str) -> str:
    """Why a seat that has booted ``running`` must not be put on ``image`` ("" when it may)."""
    ran, _ = capabilities_of(store, r2, running)
    if SETTLES not in (ran or {}).get("paths", ()):  # every image that carries it recorded its files
        return ""
    caps, where = capabilities_of(store, r2, image)
    if caps is None:
        return f"it cannot be told whether image {image} settles the seat's stored names ({where})"
    if SETTLES in caps.get("paths", ()):
        return ""
    return f"image {image} does not settle the seat's stored names, and what the seat has run may have changed them"
