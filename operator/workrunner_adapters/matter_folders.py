"""The folder a lead's new file is filed into, resolved by code from the matter's folders as they are at filing time.

WHY. A lead names a folder by ``folder_name`` only, and the seat's filing made a folder of that name whenever it was
given no id (seat_scripts ``FOLDER_HEAD``), so every filing into a folder the matter already had made a second one of
the same name beside it, and a path ("Discovery/Responses") was made as one top-level folder of that whole name. The
Operator's own filings look the folder up first (jobs/filing.py ``top_folder``); the lead's did not.

THE RULE (:func:`find`). Names are matched as the firm's own lookup matches them (smokeball_connector library
``_norm``): runs of white space as one space, ends trimmed, case ignored, so "pleadings " is the matter's "Pleadings".
- A path, or a name, whose whole path from the top matches folders on the matter files into one of them.
- A plain name no top-level folder has matches a folder of that name at any depth.
- Several matches at the SAME path are copies of one folder (the duplicate this class made): the one holding the
  earliest-made file is the firm's original and is used; with no files in any, the first the seat lists (nothing
  tells empty copies apart, and nothing is lost by either).
- Matches at DIFFERENT paths are not guessed: refused (``AMBIGUOUS``), naming each path, so the lead names the one it
  means by its path.
- No match: the missing folders are made, each under the deepest one that exists.
No folder id is ever taken from the lead: every id filed into is one this read gave.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from workrunner_adapters.seat_calls import SeatCall

AMBIGUOUS = "folder_name_ambiguous"
#: The refusal's words, at check time (lead_says ``SAYS``) and when the finish meets it (``BY_VERB``, verb finish).
AMBIGUOUS_SAY = (
    'More than one folder on the matter goes by the "folder_name" you gave: {what}. Give the whole path of the one you '
    "mean, from the matter's top folder, and end READY TO FILE again."
)
FILE_AMBIGUOUS = f"file_{AMBIGUOUS}"
SAYS = {AMBIGUOUS: AMBIGUOUS_SAY}
BY_VERB = {("finish", FILE_AMBIGUOUS): AMBIGUOUS_SAY.replace(": {what}", "")}

#: One folder made on the seat, under its parent or at the matter's top: its id.
MAKE_SCRIPT = """
import json, sys
from smokeball_connector.client import build_client_from_env
mid, name, parent = sys.argv[1:4]
made = build_client_from_env().create_folder(mid, name, parent or None) or {}
fid = str(made.get("id") or made.get("folderId") or "")
print("@@SEAT@@" + json.dumps({"ok": True, "folder_id": fid} if fid else {"ok": False, "error": "no_folder"}))
"""


def norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().casefold()


def _parts(path: Any) -> list[str]:
    return [p.strip() for p in str(path or "").split("/") if p.strip()]


def _path(f: dict[str, Any]) -> tuple[str, ...]:
    return tuple(norm(p) for p in _parts(f.get("path") or f.get("name")))


def _pick(same: list[dict[str, Any]], files: list[dict[str, Any]]) -> dict[str, Any]:
    """Of copies of one folder, the one holding the earliest-made file; else the first listed."""

    def first_made(f: dict[str, Any]) -> tuple[int, str]:
        made = sorted(str(x.get("created") or "~") for x in files if str(x.get("folderId")) == str(f.get("id")))
        return (0, made[0]) if made else (1, "")

    return min(same, key=first_made)  # min keeps the first of equals: the seat's own order


def find(folders: list[dict[str, Any]], files: list[dict[str, Any]], wanted: str) -> dict[str, Any]:
    """``{"folder_id"}`` an existing folder; or ``{"parent_id", "make": [names]}`` the folders to make; or
    ``{"ambiguous": [paths]}``. An empty ``wanted`` is ``{}``: nothing to resolve."""
    want = _parts(wanted)
    key = tuple(norm(p) for p in want)
    if not key:
        return {}
    hits = [f for f in folders if _path(f) == key]
    if not hits and len(key) == 1:
        hits = [f for f in folders if _path(f)[-1:] == key]
    paths = sorted({"/".join(_parts(f.get("path"))) for f in hits})
    if len(paths) > 1:
        return {"ambiguous": paths}
    if hits:
        return {"folder_id": str(_pick(hits, files)["id"])}
    for n in range(len(key) - 1, 0, -1):  # the deepest folder of the path that exists, the rest made under it
        if above := [f for f in folders if _path(f) == key[:n]]:
            return {"parent_id": str(_pick(above, files)["id"]), "make": want[n:]}
    return {"parent_id": "", "make": want}


def ambiguous(new: list[tuple[str, str]], folders: list[dict[str, Any]], files: list[dict[str, Any]]) -> list[dict]:
    """``new``: each new file's (name, folder name). One finding per file whose folder name the matter cannot
    settle."""
    out = []
    for name, wanted in new:
        if paths := find(folders, files, wanted).get("ambiguous"):
            what = ", ".join(f'"{p}"' for p in paths)
            out.append({"code": AMBIGUOUS, "file": name, "reference": wanted, "what": what})
    return out


def target(seat: SeatCall, matter_id: str, wanted: str) -> str:
    """The id of the folder a new file named into ``wanted`` is filed into, made first when the matter has none; ""
    when the seat cannot list its folders (the filing then makes one by name, as before); ``FILE_AMBIGUOUS`` or
    ``file_<code>`` when nothing may be filed."""
    got = seat("matter_folders", {"matter_id": matter_id})
    if not got.get("ok") or not isinstance(got.get("folders"), list) or not wanted.strip():
        return ""
    where = find(got["folders"], got.get("files") or [], wanted)
    if where.get("ambiguous"):
        return FILE_AMBIGUOUS
    parent = str(where.get("folder_id") or where.get("parent_id") or "")
    for name in where.get("make") or []:
        made = seat("make_folder", {"matter_id": matter_id, "name": name, "parent_id": parent})
        if not made.get("ok") or not made.get("folder_id"):
            return f"file_{made.get('error') or 'no_folder'}"
        parent = str(made["folder_id"])
    return parent


class FolderOps:
    """Mixed into RealSeat (seat_calls.py): the matter's folders and its files' folders, and one folder made."""

    _ssh_seat: Any
    _connector: Callable[..., dict[str, Any]]

    def op_matter_folders(self, matter_id: str) -> dict[str, Any]:
        seat = self._ssh_seat()
        folders = [{k: f.get(k) for k in ("id", "name", "parentId", "path")} for f in seat.folder_tree(matter_id)]
        files = [{"folderId": f.get("folderId"), "created": f.get("created")} for f in seat.list_files(matter_id)
                 if not f.get("deleted")]  # fmt: skip
        return {"ok": True, "folders": folders, "files": files}

    def op_make_folder(self, matter_id: str, name: str, parent_id: str = "") -> dict[str, Any]:
        return self._connector(MAKE_SCRIPT, matter_id, name, parent_id)


__all__ = ["AMBIGUOUS", "AMBIGUOUS_SAY", "BY_VERB", "FILE_AMBIGUOUS", "MAKE_SCRIPT", "SAYS", "FolderOps", "ambiguous",
           "find", "norm", "target"]  # fmt: skip
