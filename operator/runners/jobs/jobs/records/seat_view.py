"""What the seat reads for one records request, fresh, by code: the request's own words, the one matter they
name (or, when they name none, the one matter the request's thread is bound to: ``thread``), its client, the matter's listing and the firm's internal-paper marks. Reads only.

``plan_by_workspace`` prints it for the firm's workspace (whose two reads name files from it), and
``send_plan`` reads it again at the dry run and at the confirm: nothing the workspace says about the
matter, the listing or the request is taken on its word.

THE REQUEST'S OWN WORDS are the envelope's ``subject`` and ``request_text``, both set by the turn from the
verified inbound email (never by the model), the body's quoted history cut off
(``records_contract.matters.new_text``), as the kind's ``index`` step builds them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..workspace_plan import PlanRefused
from ..workspace_write import Transient
from . import matter as matter_mod, thread as thread_mod

#: The listing's word for a file at the top of the matter (``matter_files._row_view``).
ROOT_FOLDER = "(matter root)"
#: Why this read refuses, each a fixed code given where it is raised (``PlanRefused``, which the workspace's
#: ending names ``plan_refused:<code>``): the firm's records inputs cannot be read; the matter's listing did
#: not end; a file's folder is not in the matter's folder list; and which matter is meant cannot be told
#: (``matter.Unclear``: one number names two open matters, or the thread is bound to two or more).
INPUTS_UNUSABLE, LISTING_INCOMPLETE, FOLDER_NOT_LISTED = (
    "records_inputs_unusable",
    "listing_incomplete",
    "folder_not_listed",
)


@dataclass
class View:
    """One request as the seat reads it now."""

    request: str
    named: matter_mod.Named
    client: str = ""
    #: The matter's files: ``{id, name, folder, type, size}`` (the kind's index row), by id.
    index: dict[str, dict[str, Any]] = field(default_factory=dict)
    words: tuple[str, ...] = ()
    folders: tuple[str, ...] = ()


def request_of(env: dict[str, Any]) -> str:
    """The subject and the body's new text, as the kind's ``index`` step joins them."""
    from records_contract import matters

    return f"{env.get('subject') or ''}\n{matters.new_text(str(env.get('request_text') or ''))}".strip()


def open_seat(lane: Any) -> Any:
    """The seat's Smokeball client (``build_client_from_env``, the old route's own). One that cannot be
    opened now is ``Transient``: the same command again goes on."""
    try:
        from smokeball_connector.client import build_client_from_env

        return build_client_from_env()
    except Exception as exc:  # a client that cannot open now is a retry, never a refusal
        raise Transient(f"the seat's Smokeball client could not be opened ({type(exc).__name__})") from exc


def marks_of(lane: Any) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The firm's own internal words and folders (``records-firm.yaml``), which add to the shared default."""
    from . import firm as firm_mod

    try:
        m = firm_mod.load(getattr(lane, "inputs_dir", None)).internal_marks()
    except firm_mod.RecordsConfigError as exc:
        raise PlanRefused(INPUTS_UNUSABLE, f"the records inputs are not usable on this seat ({exc})") from exc
    return tuple(m.words), tuple(m.folders)


def _type(row: dict[str, Any]) -> str:
    return str(row.get("fileExtension") or "").strip().lower().lstrip(".")


def listing(client: Any, matter_id: str, folders_marked: bool) -> dict[str, dict[str, Any]]:
    """The matter's files as the kind's index rows, by id, read to their end. A listing that does not end
    is refused (never a part read as the whole), and, when the firm names internal folders, so is a file
    whose folder the matter's folder list does not hold (it cannot be told internal or not)."""
    from smokeball_connector import matter_files as mf

    try:
        rows, complete = mf._all_files(client, matter_id)
        paths = mf._folder_paths(client, matter_id)
    except Exception as exc:  # a listing that cannot be read now is a retry, never "no files"
        raise Transient(f"the matter's files could not be listed now ({type(exc).__name__})") from exc
    if not complete:
        raise PlanRefused(LISTING_INCOMPLETE, "the matter's listing did not end; no part of it is read as the whole")
    out: dict[str, dict[str, Any]] = {}
    for raw in rows:
        if not isinstance(raw, dict) or not raw.get("id") or raw.get("deleted"):
            continue
        view = mf._row_view(raw, paths)
        folder = "" if view["folder"] == ROOT_FOLDER else str(view["folder"] or "")
        if folders_marked and view["folderId"] and view["folderId"] not in paths:
            raise PlanRefused(
                FOLDER_NOT_LISTED,
                "a file's folder is not in the matter's folder list, so whether it is internal is unknown",
            )
        size = raw.get("sizeBytes")
        out[str(raw["id"])] = {
            "id": str(raw["id"]), "name": str(raw.get("name") or ""), "folder": folder,
            "type": _type(raw), "size": size if type(size) is int else 0,
        }  # fmt: skip
    return out


def _from_thread(env: dict[str, Any], rows: list[dict[str, Any]]) -> matter_mod.Named:
    """A request whose own words name no matter, read against its thread: a reply on a thread the Operator
    wrote in carries that thread's matter (``thread.matters``), never one read from quoted text."""
    try:
        bound = thread_mod.matters(env)
    except Exception as exc:  # could not look at the thread is never "no matter": a retry
        raise Transient(f"the request's thread could not be read now ({type(exc).__name__})") from exc
    try:
        return matter_mod.from_thread(bound, rows)
    except matter_mod.Unclear as exc:  # two matters in one thread: held for SMD, never a guess
        raise PlanRefused(exc.code, str(exc)) from exc


def read(lane: Any, env: dict[str, Any], client: Any) -> View:
    """The request, its one matter, the client and the listing, all read now."""
    request = request_of(env)
    try:
        rows = matter_mod.open_rows(client)
    except Exception as exc:  # could not look is never "no such matter": a retry
        raise Transient(f"the firm's open matters could not be read now ({type(exc).__name__})") from exc
    try:
        named = matter_mod.from_email(str(env.get("subject") or ""), str(env.get("request_text") or ""), rows)
    except matter_mod.Unclear as exc:  # one number names two open matters: held for SMD, never a guess
        raise PlanRefused(exc.code, str(exc)) from exc
    if named.code == matter_mod.NO_MATTER:
        named = _from_thread(env, rows)
    if not named.id:
        return View(request=request, named=named)
    words, folders = marks_of(lane)
    try:
        client_name = matter_mod.client_of(client, named.id)
    except Exception as exc:  # the client's name heads every reply: a retry, never a guess
        raise Transient(f"the matter's client could not be read now ({type(exc).__name__})") from exc
    index = listing(client, named.id, bool(folders))
    return View(request=request, named=named, client=client_name, index=index, words=words, folders=folders)


def to_json(v: View) -> dict[str, Any]:
    """What the workspace reads: the request, the matter (or the whole-request code), the listing, the marks."""
    out: dict[str, Any] = {"request": v.request}
    src = {"from": v.named.source} if v.named.source else {}
    if v.named.code:
        out["whole"] = v.named.code
        return {**out, "matter": {"number": v.named.number, **src} if v.named.number else None}
    out["matter"] = {"id": v.named.id, "number": v.named.number, "client": v.client, **src}
    out["index"] = sorted(v.index.values(), key=lambda r: (r["folder"], r["name"], r["id"]))
    return {**out, "internal_words": list(v.words), "internal_folders": list(v.folders)}


__all__ = [
    "FOLDER_NOT_LISTED",
    "INPUTS_UNUSABLE",
    "LISTING_INCOMPLETE",
    "ROOT_FOLDER",
    "View",
    "listing",
    "marks_of",
    "open_seat",
    "read",
    "request_of",
    "to_json",
]
