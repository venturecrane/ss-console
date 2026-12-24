"""The matter's folder a file goes into, found by its name or path and made once when there is none; and the two things
it shares with ``upload.py``: why a save stopped, and a record that is on the disk before the call it speaks of."""

from __future__ import annotations

import json
import os
import time
import unicodedata
from pathlib import Path
from typing import Any

from eight.plumbing import Seat, ops

#: How long what went out may stay unseen: it can show minutes later.
AGAIN_AFTER_S = 600.0
_LOOKS = str.maketrans("\u2018\u2019\u201c\u201d\u2013\u2014\u2212\u00a0", "''\"\"--- ")


class NotSaved(Exception):
    """Why not. ``maybe``: something went out and may be there. ``what``: the folders an ambiguous name fits."""

    def __init__(self, code: str, maybe: bool = False, what: tuple[str, ...] = ()) -> None:
        super().__init__(code)
        self.code, self.maybe, self.what = code, maybe, what


def load(path: Path) -> dict[str, Any]:
    """A record, {} when there is none. One that cannot be read stops the save: it may say "sent"."""
    try:
        return dict(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else {}
    except (OSError, ValueError, TypeError) as exc:
        raise NotSaved("record_unreadable", maybe=True) from exc


def keep_first(path: Path, held: dict[str, Any]) -> None:
    """On the disk itself before the call it speaks of is made, as a receipt is."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    with part.open("w", encoding="utf-8") as f:
        json.dump(held, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(part, path)
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)  # the name too
    finally:
        os.close(folder)


def _parts(path: Any) -> tuple[str, ...]:
    return tuple(p.strip() for p in str(path or "").split("/") if p.strip())


def _key(path: Any) -> tuple[str, ...]:
    """A folder's path as two are compared: look-alike characters, spacing, case and end punctuation set aside."""
    folded = (" ".join(unicodedata.normalize("NFKC", p).translate(_LOOKS).split()) for p in _parts(path))
    return tuple(p.rstrip(".,;:!? ").casefold() for p in folded)


def _find(got: dict[str, Any], want: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    """(the deepest folder of the path ``want`` there is, the names to make under it). A plain name that is no top
    folder's is that of one at any depth, when a single path holds it; several are never guessed between. Folders at
    one path are one: exactly as named, else with most files, else with the earliest."""

    def rank(f: dict[str, Any]) -> tuple[bool, int, str]:
        held = [str(x.get("created") or "~") for x in got["files"] if x.get("folderId") == f["id"]]
        return _parts(f["path"])[-1] not in want, -len(held), min(held, default="~")

    folders = [(_key(f["path"]), f) for f in got["folders"]]
    key = _key("/".join(want))
    for n in range(len(key), 0, -1):
        hits = [(k, f) for k, f in folders if k == key[:n]]
        hits = hits or [(k, f) for k, f in folders if len(key) == 1 and k[-1:] == key]
        if len({k for k, _f in hits}) > 1:
            raise NotSaved("folder_name_ambiguous", what=tuple(sorted({"/".join(_parts(f["path"])) for _k, f in hits})))
        if hits:
            return str(min((f for _k, f in hits), key=rank)["id"]), want[n:]
    return "", want


def folder_for(seat: Seat, matter_id: str, folder_name: str, making: Path) -> str:
    """The id of the matter's folder of this name or path, made when there is none. A save that names no folder makes
    a new one every time, so this comes first. ``making``: the record of each folder made, written before it is asked
    for, because a folder asked for twice is two. ``folders_unread`` is a wait: a file is never saved by name alone."""
    want, got = _parts(folder_name), ops.matter_folders(seat, matter_id=matter_id)
    if not got["ok"] or not want or not all(_key(folder_name)):
        raise NotSaved("no_folder" if got["ok"] else "folders_unread")
    folder_id, missing = _find(got, want)
    for name in missing:
        folder_id = _made(seat, matter_id, name, folder_id, making)
    return folder_id


def _made(seat: Seat, matter_id: str, name: str, parent: str, making: Path) -> str:
    """One folder, asked for once. Its id, once known, is good however long the matter's list lags. Its answer lost, it
    is only waited for, then SMD is told: a second would be a second folder."""
    held, key = load(making), "/".join((matter_id, parent, *_key(name)))
    if was := held.get(key):
        if was.get("folder_id"):
            return str(was["folder_id"])
        early = time.time() - was["at"] < AGAIN_AFTER_S
        raise NotSaved("folder_not_seen_yet" if early else "folder_never_seen", maybe=True)
    now = {"at": time.time()}
    keep_first(making, {**held, key: now})
    got = ops.make_folder(seat, matter_id=matter_id, name=name, parent_id=parent)
    if not got["ok"] or not got["folder_id"]:  # one made and not named to us may be there too
        raise NotSaved("folder_not_seen_yet", maybe=True)
    keep_first(making, {**held, key: {**now, "folder_id": got["folder_id"]}})
    return str(got["folder_id"])
