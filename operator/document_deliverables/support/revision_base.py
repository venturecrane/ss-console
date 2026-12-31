"""Whether a new version of a firm's file was made from the copy that is here now (result_check ``resolve``), by the
record of the first copy (records_contract first_copy.py). ``live``: the copies here now, result_check ``_live``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from records_contract import first_copy

#: The refusals of a new version: no copy of its file is here; it was made from another than the one here now.
NOT_FETCHED, NOT_LIVE = "revise_base_not_fetched", "base_not_live"


def begun_from(home: Path, f: dict[str, Any], hit: dict[str, Any], replay: bool) -> bool:
    """Whether the copy here is the one the new version was made from. Code's record says (first_copy.py): a copy
    fetched since may hold the firm's changes, which the work never saw, and a fetched one with no record is never a
    base. The base the lead states must be this copy too: a record begun anew by a later fetch says nothing of work
    handed back unchanged. A file never fetched has the lead's own word alone, and so does a saved request replayed."""
    first = "" if replay else first_copy.sha(home, hit["file_id"])
    if not first and not replay and (hit.get("fetched") or first_copy.path(home, hit["file_id"]).exists()):
        return False
    return all(said == hit["sha256"] for said in (first, f.get("base_sha256")) if said)


def target(f: dict[str, Any], live: list[dict[str, Any]]) -> Any:
    """The live file a new version replaces, by the file id the lead names (else by its name, never one of two),
    with the bytes it is built on; or the code the lead can act on."""
    wanted = Path(str(f.get("revises") or "")).name
    hits = [x for x in live if f.get("file_id") and x["file_id"] == str(f["file_id"])]
    hits = hits or ([x for x in live if x["name"] == wanted] if wanted and not f.get("file_id") else [])
    if len(hits) > 1:
        return "ambiguous_revise_target"
    if not hits or hits[0]["data"] is None:
        return NOT_FETCHED  # row_tools fetch <row> <file id> first: the base is the live copy
    return hits[0]


def revises(result: dict[str, Any], f: dict[str, Any]) -> bool:
    return bool(f.get("file_id") or (result.get("form") == "revision" and f.get("revises")))


def start_over(home: Path, result: dict[str, Any], live: list[dict[str, Any]], found: list[dict[str, Any]]) -> None:
    """After result_check ``resolve`` refused a new version made from an older copy, for a request being saved: every
    revision's work starts over from a copy fetched anew. It removes the fetched copies, so never on a look at a saved
    request."""
    if any(x["code"] == NOT_LIVE for x in found):
        for hit in [target(f, live) for f in result.get("files") or [] if revises(result, f)]:
            if isinstance(hit, dict):
                first_copy.start_over(home, hit["file_id"])
