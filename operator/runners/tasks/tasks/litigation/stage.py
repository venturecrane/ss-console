"""`stage`: which matters the status list covers, by the firm's own Smokeball
stage. $0, read-only.

WHY (2026-12-03). The list chose its matters by guessing from file names (any
file that read as a court paper). That listed 218 matters, pre-suit cases among
them. The firm marks a case as in litigation with its matter STAGE, so the
list now reads that stage and nothing else decides. ``litigation_stages`` in
the firm file names the stages that count; the default is the eight names the
firm's two litigation stage sets use (``DEFAULT_STAGES``, read from the seat's
``GET /stages`` 2026-12-03; ``/stagesets`` is not granted, so no order among
them is read or inferred). A name matches exactly, after trimming; any other
name, known or not, is out of scope unless the firm lists it.

The stage is read, never guessed: ``GET /matters/{id}/stages`` answers one
object, ``{id, versionId, matter, stageSet, stage: {id, versionId, name,
isDeleted, lastUpdated}, lastUpdated}`` (the seat probe, 2026-12-03);
``stage.name`` is the current stage. Anything else is UNREADABLE for that one
matter: a failed read (a 404 included), an answer that is not that object, no
``stage``, a stage marked ``isDeleted``, or one with no name. That matter is
left off this list and named; the rest of the list goes out. When not one
matter's stage could be read, the read is not answering the way this code
expects (a renamed route, a grant missing, a new shape): the task is held by
name (``NoStageRead``), never sent as an empty list.

A matter the last list carried that this one does not is named in the notes
(``LEFT``) with why: its stage moved, or it is no longer open.
"""

from __future__ import annotations

from typing import Any, Callable

from .outcome import LitigationHold

#: The stage names of the firm's two litigation stage sets (the seat's GET /stages, 2026-12-03).
DEFAULT_STAGES = [
    "Complaint Filed",
    "Complaint Filed - Client Notified",
    "Discovery Sent",
    "Discovery Received",
    "Discovery Complete",
    "Depositions Scheduled",
    "Trial Preparation",
    "Trial",
]
#: The note a list carries for a matter whose stage could not be read.
UNREADABLE = "matter left off this list: its Smokeball stage could not be read"
#: The note naming each matter the last list carried and this one does not.
LEFT = "matter on the last list and not on this one"


class StageUnreadable(Exception):
    """This matter's stage could not be read."""


class NoStageRead(LitigationHold):
    """Not one matter's stage could be read: the list is held, never sent empty."""

    def __init__(self, n: int) -> None:
        super().__init__(
            f"scope_empty: the Smokeball stage could not be read for any of the {n} matters in scope; "
            "the stage read is not answering as expected"
        )


def read(get: Callable[..., Any], mid: str) -> str:
    """The matter's current stage name, trimmed. Raises ``StageUnreadable``."""
    try:
        got = get(f"/matters/{mid}/stages")
    except Exception as exc:  # the connector raises SmokeballApiError, carrying .status
        raise StageUnreadable(f"{type(exc).__name__}: {getattr(exc, 'status', '')}".strip(": ")) from exc
    if not isinstance(got, dict):
        raise StageUnreadable(f"unrecognised stage shape ({type(got).__name__})")
    st = got.get("stage")
    if not isinstance(st, dict):
        raise StageUnreadable("the answer carries no stage")
    if st.get("isDeleted") is not False:
        raise StageUnreadable("the matter's stage is deleted" if st.get("isDeleted") else "no isDeleted on the stage")
    name = st.get("name")
    if not isinstance(name, str) or not name.strip():
        raise StageUnreadable("the matter's stage has no name")
    return name.strip()


def counts(name: str, stages: list[str]) -> bool:
    """Whether ``name`` is one of the firm's litigation stages, exactly, after trimming."""
    return name.strip() in {str(s).strip() for s in stages}
