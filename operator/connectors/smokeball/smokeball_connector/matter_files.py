"""Find a matter's files by name or folder, and ready named files for a staff reply.

WHY THIS EXISTS (2026-11-01, the ashton-price miss). An attorney emailed the
Operator for five named records on one matter, attached to a reply. The Operator
answered that it could not search the matter's documents by name (the listing
tool returns 500 files a page with no filter, on a matter with thousands) and
that its email could not carry a file. Both were true. This module closes the
connector half of both:

* ``find_files_on_matter`` (READ): every file on the matter whose name, folder
  or extension matches, paged SERVER-SIDE through the whole listing. The vendor
  does offer a ``Search`` parameter on the file listing, but it is answered from
  "the document search index", a separate index whose matching rules, lag behind
  an upload, and coverage we have not observed on a live tenant. The plain
  listing is the record itself, so the filter is applied here, over every page,
  and the result says whether every page was read (``searchComplete``).
* ``prepare_local``, ``attachment_name``, ``_on_matter`` and ``_download_to``:
  the steps by which code readies a matter file for a reply to a colleague
  (``tasks.records.send_files``, ``tasks.handed_attach``). The file's own record
  must name the matter, its bytes are fetched here, and the pages are cut here.
  The model never handles a byte. (``stage_matter_files``, the in-turn tool that
  once did this, left every seat with ADR 0102 amendment 4 and was deleted
  2027-01-01.)

Nothing here sends anything.

EVERY FILE READIED IS A REWRITE (2026-11-02). Whole or cut, the file goes
through ``page_cut.restage``: its embedded files (a scanner's C2PA "Content
Credentials" item, file-attachment annotations, a portfolio) are STRIPPED, so
an ordinary scan is not refused for an item no reader sees; a script, action,
launch, XFA form or encryption is NOT stripped and refuses downstream exactly as
before. A whole file over the reply check's object bound is refused here with
the instruction to name a page range, which carries only those pages' objects.
This applies only on this path: the firm's own file, fetched by code, going to
its own staff. Every other outbound file keeps the full refusal.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .library import _listing, _walk_folder_paths
from .listing import live_files

#: The most one file of a reply may weigh.
MAX_FILE_BYTES = 25 * 1024 * 1024
#: The largest source this connector will fetch to cut pages from (a 2,310-page
#: discovery set ran 413 MB on the miss). Streamed to disk, never held in memory.
MAX_SOURCE_BYTES = 600 * 1024 * 1024

_PAGE = 500
#: 60 pages of 500: 30,000 files. Past that the result says the search is partial.
_MAX_PAGES = 60
_MAX_MATCHES = 100
_ID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_NAME_CHARS = re.compile(r"[^\w .()-]+")


class StageRefused(ValueError):
    """One file (or the whole call) cannot be staged. The message is the reason."""


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


def _norm_words(text: Any) -> str:
    return " ".join(re.sub(r"[^0-9a-z]+", " ", str(text or "").casefold()).split())


def _ext(row: dict[str, Any]) -> str:
    return str(row.get("fileExtension") or "").strip().lower().lstrip(".")


def _folder_id(row: dict[str, Any]) -> str | None:
    folder = row.get("folder")
    if isinstance(folder, dict):
        if folder.get("id"):
            return str(folder["id"])
        href = str(folder.get("href") or "")
        if "/folders/" in href:
            return href.rstrip("/").rsplit("/", 1)[-1]
    return None


def _folder_paths(client: Any, matter_id: str) -> dict[str, str]:
    """Folder id -> its path ("Medical/Records"). Raises when unreadable."""
    resp = client.get(f"/matters/{matter_id}/documents/folders", Limit=500, Offset=0)
    return {str(node["id"]): "/".join(path) for node, path in _walk_folder_paths(_listing(resp))}


def _all_files(client: Any, matter_id: str) -> tuple[list[dict[str, Any]], bool]:
    """Every file row and whether the listing was read to its end."""
    rows: list[dict[str, Any]] = []
    for page in range(_MAX_PAGES):
        batch = _listing(client.get(f"/matters/{matter_id}/documents/files", Limit=_PAGE, Offset=page * _PAGE))
        rows.extend(live_files(batch))
        if len(batch) < _PAGE:
            return rows, True
    return rows, False


def _folder_matches(path: str, wanted: str) -> bool:
    """A folder query matches a folder name at any depth, or a path suffix."""
    want = [_norm_words(p) for p in wanted.split("/") if p.strip()]
    have = [_norm_words(p) for p in path.split("/") if p.strip()]
    if not want or len(want) > len(have):
        return False
    if len(want) == 1:
        return want[0] in have
    return have[-len(want) :] == want


def _row_view(row: dict[str, Any], folders: dict[str, str]) -> dict[str, Any]:
    folder_id = _folder_id(row)
    return {
        "fileId": row.get("id"),
        "name": row.get("name"),
        "fileExtension": row.get("fileExtension"),
        "folderId": folder_id,
        "folder": folders.get(folder_id, "") if folder_id else "(matter root)",
        "sizeBytes": row.get("sizeBytes"),
        "dateCreated": row.get("dateCreated"),
        "dateModified": row.get("dateModified"),
    }


def find_files(
    client: Any,
    matter_id: str,
    *,
    name: str | None = None,
    folder: str | None = None,
    extension: str | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    """The search behind ``find_files_on_matter``. Never returns a partial
    listing as if it were whole: a failed page is an ``error``, and a listing
    past the page bound says ``searchComplete: false``."""
    if not isinstance(matter_id, str) or not _ID_RE.match(matter_id.strip()):
        return {"error": f"{matter_id!r} is not a matter id (a UUID). Resolve the matter first with list_matters."}
    matter_id = matter_id.strip()
    words = _norm_words(name).split() if name else []
    ext = str(extension or "").strip().lower().lstrip(".")
    if not (words or (folder and folder.strip()) or ext):
        return {"error": "name, folder or extension is required: say what to look for."}
    limit = max(1, min(int(limit or 25), _MAX_MATCHES))
    try:
        rows, complete = _all_files(client, matter_id)
    except Exception as exc:  # noqa: BLE001 - could not look is never "none found"
        return {
            "error": f"the matter's file listing could not be read ({exc.__class__.__name__}); nothing was searched"
        }
    try:
        folders = _folder_paths(client, matter_id)
    except Exception as exc:  # noqa: BLE001 - unreadable folders: a folder filter cannot run, so it says so
        if folder:
            return {"error": f"the matter's folders could not be read ({exc.__class__.__name__}); nothing was searched"}
        folders = {}
    hits = []
    for row in rows:
        haystack = _norm_words(f"{row.get('name') or ''} {row.get('fileExtension') or ''}")
        if words and not all(w in haystack for w in words):
            continue
        if ext and _ext(row) != ext:
            continue
        if folder and not _folder_matches(folders.get(_folder_id(row) or "", ""), folder):
            continue
        hits.append(_row_view(row, folders))
    hits.sort(key=lambda r: str(r.get("dateModified") or ""), reverse=True)
    out: dict[str, Any] = {
        "matterId": matter_id,
        "query": {"name": name, "folder": folder, "extension": extension},
        "files": hits[:limit],
        "matchCount": len(hits),
        "returned": min(len(hits), limit),
        "searchedFiles": len(rows),
        "searchComplete": complete,
    }
    if not complete:
        out["note"] = (
            f"The matter holds more than {_PAGE * _MAX_PAGES} files and only that many were searched; "
            "a file not found here may still be on the matter."
        )
    elif len(hits) > limit:
        out["note"] = f"{len(hits)} files matched; the {limit} most recently changed are shown. Narrow the search."
    return out


# ---------------------------------------------------------------------------
# Readying a file for a reply
# ---------------------------------------------------------------------------


def attachment_name(name: Any, pages: tuple[int, int] | None, taken: set[str]) -> str:
    """A plain ``.pdf`` name the attachment validators accept, unique in this reply."""
    base = _NAME_CHARS.sub(" ", str(name or "").strip())
    base = " ".join(base.split()).strip(" .") or "document"
    if base.lower().endswith(".pdf"):
        base = base[:-4].rstrip(" .") or "document"
    if pages:
        base += f" pp. {pages[0]}" + (f"-{pages[1]}" if pages[1] != pages[0] else "")
    base = base[:110].rstrip(" .")
    candidate, n = f"{base}.pdf", 2
    while candidate.lower() in taken:
        candidate, n = f"{base} ({n}).pdf", n + 1
    taken.add(candidate.lower())
    return candidate


def _on_matter(meta: Any, matter_id: str) -> bool:
    """Does the file's OWN record name this matter? Absent is not proof."""
    if not isinstance(meta, dict):
        return False
    matter = meta.get("matter")
    named = ""
    if isinstance(matter, dict):
        named = str(matter.get("id") or "") or str(matter.get("href") or "").rstrip("/").rsplit("/", 1)[-1]
    named = named or str(meta.get("matterId") or "")
    return bool(named) and named.lower() == matter_id.lower()


def _download_to(client: Any, matter_id: str, file_id: str, dest: Path, cap: int) -> int:
    """Stream a file to ``dest``; refuse past ``cap`` bytes. Returns the size."""
    info = client.request("GET", f"/matters/{matter_id}/documents/files/{file_id}/download")
    if not isinstance(info, dict) or not info.get("downloadUrl"):
        raise StageRefused("Smokeball gave no download for this file")
    size = 0
    with client._http.stream("GET", info["downloadUrl"]) as resp:
        if resp.status_code >= 400:
            raise StageRefused(f"the download was refused (HTTP {resp.status_code})")
        with open(dest, "wb") as fh:
            for chunk in resp.iter_bytes():
                size += len(chunk)
                if size > cap:
                    raise StageRefused(f"the file is over {cap // (1024 * 1024)} MB, too large to fetch here")
                fh.write(chunk)
    return size


def prepare_local(source: Path, pages: tuple[int, int] | None) -> tuple[bytes, int]:
    """(the PDF to attach, embedded items removed): ``source`` whole or the
    named pages, rewritten with its embedded files stripped (page_cut.py).

    Rewritten in a memory-capped child process from a file handle: a 413 MB set
    must never be read whole into the connector, a child of the gateway. Whole
    files go through the same rewrite, so a scanner's "Content Credentials"
    item never reaches the reply's PDF check, while a script, action, launch or
    XFA form still does, and still refuses there.

    THE ONE PREPARATION PATH: the reply's papers go through it, and so does the
    workspace ``page_finder check``, so a check and a live send cannot disagree.
    Name and signature are that contract. Raises :class:`StageRefused` with the
    plain reason (over the object bound, encrypted, unreadable, too large)."""
    from .page_cut import CutRefused, restage

    dest = source.with_suffix(".out.pdf")
    try:
        return restage(source, pages, dest)
    except CutRefused as exc:
        raise StageRefused(str(exc)) from exc
    finally:
        dest.unlink(missing_ok=True)


def register(server: Any) -> None:
    """``find_files_on_matter``, registered through attachment_tools (server.py
    is size-ratcheted)."""

    def _client() -> Any:
        from . import server as _server

        return _server._get_client()

    def _enrich(resp: dict[str, Any]) -> dict[str, Any]:
        from . import server as _server

        if resp.get("matterId"):
            _server._attach_matter_ref(_client(), resp, matter_id=resp["matterId"])
        return resp

    @server.tool()
    def find_files_on_matter(
        matter_id: str,
        name: str | None = None,
        folder: str | None = None,
        extension: str | None = None,
        limit: int = 25,
    ) -> Any:
        """Find a matter's files by NAME words, FOLDER and/or EXTENSION.

        Use this, not get_files_on_matter, when looking for named documents:
        it reads every page of the matter's file listing and filters here.
        ``name`` matches when every word appears in the file name (any order,
        case and punctuation ignored); ``folder`` matches a folder name at any
        depth or a path like "Medical/Records"; ``extension`` like "pdf".
        Returns ``fileId``, ``name``, ``fileExtension``, ``folder``,
        ``sizeBytes``, ``dateCreated``, ``dateModified``, newest first, plus
        ``matchCount`` and ``searchComplete`` (false means a match could exist
        past what was searched; say so rather than "not on the matter")."""
        return _enrich(find_files(_client(), matter_id, name=name, folder=folder, extension=extension, limit=limit))


__all__ = [
    "MAX_FILE_BYTES",
    "StageRefused",
    "attachment_name",
    "find_files",
    "prepare_local",
    "register",
]
