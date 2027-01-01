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

An image may also be too NEW for a seat. One that no longer carries the moves from the older names boots on a volume
still in them as if it held nothing. It says which names it can start from (``reads_from``), and a seat whose own image
wrote older ones first takes the image that makes the move (``STEPS``).
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from .d1 import FleetStore
from .r2 import R2
from .runner import ToolingError
from .skills import capabilities_of

SETTLES = "/opt/workspace-broker/workspace_broker/task_tables.py"
#: The newest set of names there is, held equal to ``both_names.IMAGE["undoes"]`` by a test.
NEWEST = 2
#: The release to take first, for each set of names an image can no longer start from the ones before: the last one
#: known to make the move at its boot. An image that raises ``reads_from`` adds its line here.
STEPS = {2: "img-202701010126-62713583"}
#: Where a checkout says it for the image a ``--build`` would make of it.
CHECKOUT = "operator/connectors/_contract/records_contract/both_names.py"


def _said(caps: dict[str, Any], what: str) -> int:
    said = (caps.get("stored_names") or {}).get(what)
    return said if isinstance(said, int) else int(SETTLES in caps.get("paths", ()))


def _reads_from(names: Any) -> int:
    """The oldest stored names an image with these ``stored_names`` can start from. One that says nothing starts from
    any; one that says it in no number could need the newest."""
    said = names.get("reads_from", 0) if isinstance(names, dict) else 0
    return said if isinstance(said, int) and not isinstance(said, bool) else NEWEST


def checkout_reads_from(repo: Path) -> int:
    """:func:`_reads_from` for the image a build of the tree at ``repo`` would make."""
    path = repo / CHECKOUT
    if not path.is_file():
        return 0
    try:
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "IMAGE" for t in node.targets):
                return _reads_from(ast.literal_eval(node.value))
    except (SyntaxError, ValueError) as exc:
        raise ToolingError(f"{CHECKOUT} could not be read ({exc})") from exc
    raise ToolingError(f"{CHECKOUT} does not say which stored names its image uses")


def skips_a_step(store: FleetStore, r2: R2, running: str, reads_from: int, what: str) -> str:
    """Why a seat that runs ``running`` must not go straight to ``what``, which can start only from the stored names
    ``reads_from`` and later ("" when it may)."""
    if reads_from <= 0:
        return ""
    caps, where = capabilities_of(store, r2, running)
    if caps and _said(caps, "writes") >= reads_from:
        return ""
    why = f"the seat's own image ({running}) left older ones" if caps else f"it cannot be told what it holds ({where})"
    step = STEPS.get(reads_from)
    first = f"Release {step} to it first, then this" if step else "Release the last image that moves them to it first"
    return f"{what} no longer moves a seat's older stored names, and {why}. {first}"


def _built(store: FleetStore, image: str) -> str:
    """When the image's release was recorded, or "" when it was not."""
    return str((store.release_for_image(image) or {}).get("created_at") or "")


def refusal(store: FleetStore, r2: R2, seat: str, running: str, image: str) -> str:
    """Why ``seat``, which has booted ``running``, must not be put on ``image`` ("" when it may)."""
    caps, where = capabilities_of(store, r2, image)
    reads_from = _reads_from(caps.get("stored_names")) if caps else NEWEST
    if why := skips_a_step(store, r2, running, reads_from, f"image {image}"):
        return why if caps else f"it cannot be told whether image {image} moves the older stored names ({where})"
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
