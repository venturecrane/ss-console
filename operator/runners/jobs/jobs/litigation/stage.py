"""`stage`: which matters the status list covers, by the firm's own Smokeball
stage. $0, read-only.

WHY (2026-12-03). The list chose its matters by guessing from file names (any
file that read as a court paper). That listed 218 matters, pre-suit cases among
them. The firm marks a case as in litigation with its matter STAGE, "Complaint
Filed" (about 77 open matters), so the list now reads that stage and nothing
else decides. ``litigation_stages`` in the firm file names the stages that
count (default ``["Complaint Filed"]``); a firm widens it in one line as its
later stages (discovery, depositions, trial prep) come into use.

The stage is read, never guessed: ``GET /matters/{id}/stages`` (Smokeball's
MatterStage: ``stage.name`` is the current stage's name). A 404 is the API's
"this matter has no stage", so the matter is not in litigation. A stage that
cannot be read (any other failure, or a stage with no name) leaves that one
matter off this list and names it; the rest of the list goes out. Every read
failing is the API failing, and fails the list (``inventory``).
"""

from __future__ import annotations

from typing import Any, Callable

#: The note a list carries for a matter whose stage could not be read.
UNREADABLE = "matter left off this list: its Smokeball stage could not be read"


class StageUnreadable(Exception):
    """This matter's stage could not be read."""


def _norm(s: str) -> str:
    return " ".join(str(s).split()).casefold()


def read(get: Callable[..., Any], mid: str) -> str | None:
    """The matter's current stage name; None when the matter has no stage."""
    try:
        got = get(f"/matters/{mid}/stages")
    except Exception as exc:  # the connector raises SmokeballApiError, carrying .status
        if getattr(exc, "status", None) == 404:
            return None
        raise StageUnreadable(f"{type(exc).__name__}: {getattr(exc, 'status', '')}".strip(": ")) from exc
    if not isinstance(got, dict):
        raise StageUnreadable(f"unrecognised stage shape ({type(got).__name__})")
    st = got.get("stage")
    if st is None:
        return None
    name = st.get("name") if isinstance(st, dict) else None
    if not isinstance(name, str) or not name.strip():
        raise StageUnreadable("the matter's stage has no name")
    return name


def counts(name: str | None, stages: list[str]) -> bool:
    """Whether ``name`` is one of the firm's litigation stages."""
    return name is not None and _norm(name) in {_norm(s) for s in stages}
