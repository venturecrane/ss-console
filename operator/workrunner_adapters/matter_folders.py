"""The folder a lead's new file is filed into, resolved by code from the matter's folders as they are at filing time.

WHY. A lead names a folder by ``folder_name`` only, and the seat's filing made a folder of that name whenever it was
given no id (seat_scripts ``FOLDER_HEAD``), so every filing into a folder the matter already had made a second one of
the same name beside it, and a path ("Discovery/Responses") was made as one top-level folder of that whole name. The
Operator's own filings look the folder up first (jobs/filing.py ``top_folder``); the lead's did not.

THE RULE (:func:`find`). Names are compared by one normalisation (:func:`norm`), used for matching and for telling
paths apart alike: look-alike characters folded (NFKC, curly quotes and dashes as plain ones), runs of white space as
one space, ends and trailing punctuation trimmed, case ignored, so "pleadings." is the matter's "Pleadings".
- A path, or a name, whose whole path from the top matches folders on the matter files into one of them.
- A plain name no top-level folder has matches a folder of that name at any depth, only when exactly one path holds
  it; that choice is recorded (``why: nested``).
- Several matches at one normalised path ("/Pleadings" and "/PLEADINGS", or copies this class made) are one folder:
  the one whose name is exactly as given wins; else the one holding most of the matter's files; else the one holding
  the earliest-made file; else the first the seat lists. The choice and why are recorded (``why``); never refused.
- Matches at DIFFERENT normalised paths are not guessed: refused (``AMBIGUOUS``), naming each path, so the lead names
  the one it means by its whole path, which then matches one.
- No match: the missing folders are made, each under the deepest one that exists.
- The folders cannot be read (filing time): nothing is filed by name. The filing waits (``WAIT``, next tick) for
  verify_wait ``WAIT_S`` from the first failed read, then ends ``file_folders_unread``, the row SMD's with its
  documents staged (bin/ops-monitor).
No folder id is ever taken from the lead: every id filed into is one this read gave.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path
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
#: The folders could not be read at filing time: ``WAIT`` (this filing again next tick), past the bound ``UNREAD``.
WAIT, UNREAD = "finish_folders_pending", "file_folders_unread"
#: In the finish's home: when the folders first failed to read, and each folder chosen with why.
UNREAD_AT, CHOSEN = "folders-unread.json", "folders-chosen.json"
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


_LOOKS = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                        "\u2212": "-", "\u00a0": " "})  # fmt: skip


def norm(s: Any) -> str:
    folded = unicodedata.normalize("NFKC", str(s or "")).translate(_LOOKS)
    return re.sub(r"\s+", " ", folded).strip().rstrip(".,;:!?").strip().casefold()


def _parts(path: Any) -> list[str]:
    return [p.strip() for p in str(path or "").split("/") if p.strip()]


def _path(f: dict[str, Any]) -> tuple[str, ...]:
    return tuple(norm(p) for p in _parts(f.get("path") or f.get("name")))


def _raw(f: dict[str, Any]) -> tuple[str, ...]:
    return tuple(_parts(f.get("path") or f.get("name")))


def _pick(same: list[dict[str, Any]], files: list[dict[str, Any]], want: list[str] | None = None) -> tuple[dict, str]:
    """Of the folders at one normalised path: (the one used, why). Exactly as named; else most files; else the
    earliest-made file; else the first listed."""
    exact = [f for f in same if want and _raw(f)[-len(want) :] == tuple(want)]
    if len(exact) == 1:
        return exact[0], "exact" if len(same) > 1 else "only"

    def rank(f: dict[str, Any]) -> tuple[int, str]:
        held = sorted(str(x.get("created") or "~") for x in files if str(x.get("folderId")) == str(f.get("id")))
        return (-len(held), held[0] if held else "~")

    pool = exact or same
    best = min(pool, key=rank)  # min keeps the first of equals: the seat's own order
    if len(pool) == 1:
        return best, "only"
    counts = sorted((rank(f) for f in pool))
    return best, "most_files" if counts[0][0] != counts[1][0] else "earliest_file" if counts[0] != counts[
        1
    ] else "first"


def find(folders: list[dict[str, Any]], files: list[dict[str, Any]], wanted: str) -> dict[str, Any]:
    """``{"folder_id"}`` an existing folder; or ``{"parent_id", "make": [names]}`` the folders to make; or
    ``{"ambiguous": [paths]}``. An empty ``wanted`` is ``{}``: nothing to resolve."""
    want = _parts(wanted)
    key = tuple(norm(p) for p in want)
    if not key:
        return {}
    hits, nested = [f for f in folders if _path(f) == key], False
    if not hits and len(key) == 1:
        hits, nested = [f for f in folders if _path(f)[-1:] == key], True
    if len({_path(f) for f in hits}) > 1:  # different paths, by the same normalisation as the match
        return {"ambiguous": sorted({"/".join(_raw(f)) for f in hits})}
    if hits:
        got, why = _pick(hits, files, want)
        return {"folder_id": str(got["id"]), "path": "/".join(_raw(got)), "why": "nested" if nested else why}
    for n in range(len(key) - 1, 0, -1):  # the deepest folder of the path that exists, the rest made under it
        if above := [f for f in folders if _path(f) == key[:n]]:
            got, why = _pick(above, files, want[:n])
            return {"parent_id": str(got["id"]), "make": want[n:], "path": "/".join(_raw(got)), "why": why}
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


def _load(path: Path) -> dict[str, Any]:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def read(seat: SeatCall, matter_id: str) -> dict[str, Any] | None:
    """The matter's folders and files' folders, whole; None when either could not be read."""
    got = seat("matter_folders", {"matter_id": matter_id})
    whole = got.get("ok") and isinstance(got.get("folders"), list) and isinstance(got.get("files"), list)
    return got if whole else None


def target(seat: SeatCall, matter_id: str, wanted: str, home: Path) -> str:
    """The id of the folder a new file named into ``wanted`` is filed into, made first when the matter has none;
    ``WAIT`` while the folders cannot be read (never filed by name), ``UNREAD`` past the bound; ``FILE_AMBIGUOUS``
    or ``file_<code>`` when nothing may be filed. Each choice is recorded in ``home`` (``CHOSEN``)."""
    from workrunner_adapters.verify_wait import WAIT_S

    if not wanted.strip():
        return ""
    got = read(seat, matter_id)
    if got is None:
        first = float(_load(home / UNREAD_AT).get("at") or time.time())
        (home / UNREAD_AT).write_text(json.dumps({"at": first}), encoding="utf-8")
        return WAIT if time.time() - first <= WAIT_S else UNREAD
    (home / UNREAD_AT).unlink(missing_ok=True)
    where = find(got["folders"], got["files"], wanted)
    if where.get("ambiguous"):
        return FILE_AMBIGUOUS
    chosen = _load(home / CHOSEN)
    chosen[wanted] = {k: where[k] for k in ("path", "why", "make") if k in where}
    (home / CHOSEN).write_text(json.dumps(chosen, indent=1), encoding="utf-8")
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


__all__ = ["AMBIGUOUS", "AMBIGUOUS_SAY", "BY_VERB", "CHOSEN", "FILE_AMBIGUOUS", "MAKE_SCRIPT", "SAYS", "UNREAD",
           "UNREAD_AT", "WAIT", "FolderOps", "ambiguous", "find", "norm", "read", "target"]  # fmt: skip
