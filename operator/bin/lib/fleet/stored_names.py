"""Never put a seat on an image that cannot undo what a later image did to its stored names.

At its boot an image moves the seat's tables, columns, folders and files to the names it uses, whichever way that is.
So a seat may go between two images freely as long as the one it goes to can move back, and can read, everything an
image the seat has run wrote. Each image's build records which names it writes and which its boot undoes
(image-capabilities.json ``stored_names``, from ``records_contract/both_names.py`` ``IMAGE``). An image built before
that was recorded is known by its file list: with ``task_tables.py`` it writes and undoes the first set, without it none.

What a seat wrote stays in the names it was written in, so every image it was ever on counts, not only the one it
runs: going back twice must not end on an image that cannot read what the first one left. An image whose build cannot
be read may have written the newest names there are, unless it is older than the image the seat would be put on, which
then knows every name it could have written.
"""

from __future__ import annotations

from typing import Any

from .d1 import FleetStore
from .r2 import R2
from .skills import capabilities_of

SETTLES = "/opt/workspace-broker/workspace_broker/task_tables.py"
#: The newest set of names there is, held equal to ``both_names.IMAGE["undoes"]`` by a test.
NEWEST = 2


def _said(caps: dict[str, Any], what: str) -> int:
    said = (caps.get("stored_names") or {}).get(what)
    return said if isinstance(said, int) else int(SETTLES in caps.get("paths", ()))


def _built(store: FleetStore, image: str) -> str:
    """When the image's release was recorded, or "" when it was not."""
    return str((store.release_for_image(image) or {}).get("created_at") or "")


def refusal(store: FleetStore, r2: R2, seat: str, running: str, image: str) -> str:
    """Why ``seat``, which has booted ``running``, must not be put on ``image`` ("" when it may)."""
    caps, where = capabilities_of(store, r2, image)
    undoes = _said(caps, "undoes") if caps else 0
    if undoes >= NEWEST:
        return ""
    built = _built(store, image)
    #: Each image the seat was ever on, with when it was first seen there: an image is no younger than that.
    ran = store.images_put_on(seat)
    ran.setdefault(running, "")
    for one, seen in ran.items():
        had, _ = capabilities_of(store, r2, one)
        if had:
            wrote = _said(had, "writes")
        else:
            older = any(at and at < built for at in (seen, _built(store, one)))
            wrote = 0 if older else NEWEST
        if wrote > undoes:
            break
    else:
        return ""
    if caps is None:
        return f"it cannot be told whether image {image} settles the seat's stored names ({where})"
    return (
        f"image {image} does not settle the seat's stored names, and what the seat has run may have changed them "
        f"(it was on {one})"
    )
