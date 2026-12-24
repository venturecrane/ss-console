"""One file of a result, and the folder it goes to: read from the matter's folders as they are, never guessed."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from control.coordinator.machine import Refused
from control.ports import FileRow, Folder, PracticeSystem

_SHA = re.compile(r"[0-9a-f]{64}")


# -- one file of a result --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Item:
    name: str
    sha256: str
    bytes: int
    matter: str
    folder: dict[str, str]  # one of {"id"}, {"path"}, {"same_as": a file's id}; empty for a new version
    revises: str = ""  # the file this is a new version of
    base_sha256: str = ""  # what that file was when the work read it

    @property
    def asked_for(self) -> str:
        """Where it is to go, as asked: two files asked for in one place go to one place."""
        return self.revises or "\0".join([self.matter, *(f"{k}={v}" for k, v in sorted(self.folder.items()))])


def item(raw: Any, matter: str) -> Item:
    """One item of a manifest, or ``malformed_result``. ``matter``: the manifest's own, for an item that names none."""

    def text(value: Any) -> str:
        if value is not None and not isinstance(value, str):
            raise Refused("malformed_result", item=n)
        return (value or "").strip()

    raw = raw if isinstance(raw, dict) else {}
    n = raw.get("name") if isinstance(raw.get("name"), str) else ""
    folder = raw.get("folder") or {}
    got = Item(
        name=text(raw.get("name")),
        sha256=text(raw.get("sha256")),
        bytes=raw["bytes"] if type(raw.get("bytes")) is int else -1,
        matter=text(raw.get("matter_id")) or matter,
        folder={k: text(folder[k]) for k in ("id", "path", "same_as") if folder.get(k)}
        if isinstance(folder, dict)
        else {},
        revises=text(raw.get("revises")),
        base_sha256=text(raw.get("base_sha256")),
    )
    named = got.name and got.name not in (".", "..") and not re.search(r"[/\\\x00]", got.name)
    # A new version goes where its file is; a new file goes to the one folder named for it.
    placed = _SHA.fullmatch(got.base_sha256) and not got.folder if got.revises else len(got.folder) == 1
    if not (named and placed and _SHA.fullmatch(got.sha256) and got.bytes >= 0 and got.matter):
        raise Refused("malformed_result", item=got.name)
    return got


# -- the folder ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    folder_id: str  # the folder, or the deepest one there is of the path asked for; empty: the matter's top
    path: str
    make: tuple[str, ...] = ()  # the folders to make under it, none when it is there


_LOOKALIKES = str.maketrans("\u2018\u2019\u201c\u201d\u2013\u2014\u2212", "''\"\"---")


def _plain(name: str) -> str:
    """A folder's name as a person would match it: case, spacing, curly marks and closing punctuation set aside."""
    folded = unicodedata.normalize("NFKC", name).translate(_LOOKALIKES)
    return " ".join(folded.split()).rstrip(".,;:!? ").casefold()


def _names(path: str) -> list[str]:
    return [p.strip() for p in path.split("/") if p.strip()]


def _key(path: str) -> tuple[str, ...]:
    return tuple(_plain(p) for p in _names(path))


def _one_of(same: list[Folder], files: list[FileRow], wanted: list[str]) -> Folder:
    """Of folders that go by one path: the one named exactly so, else the one holding the most, else the first."""
    exact = [f for f in same if _names(f.path)[-len(wanted) :] == wanted] or same
    return max(exact, key=lambda f: sum(x.folder_id == f.folder_id for x in files))


def _by_path(folders: list[Folder], files: list[FileRow], path: str) -> Place:
    wanted, key = _names(path), _key(path)
    if not key:
        raise Refused("folder_not_found")
    hits = [f for f in folders if _key(f.path) == key]
    if not hits and len(key) == 1:  # one name, and no top folder has it: a folder of that name further down
        hits = [f for f in folders if _key(f.path)[-1:] == key]
    if len({_key(f.path) for f in hits}) > 1:
        raise Refused("folder_ambiguous", paths=sorted(f.path for f in hits))
    if hits:
        found = _one_of(hits, files, wanted)
        return Place(found.folder_id, found.path)
    for n in range(len(key) - 1, 0, -1):
        if above := [f for f in folders if _key(f.path) == key[:n]]:
            found = _one_of(above, files, wanted[:n])
            return Place(found.folder_id, found.path, tuple(wanted[n:]))
    return Place("", "", tuple(wanted))


def resolve(practice: PracticeSystem, it: Item) -> Place:
    """Where a new file goes, from the matter's folders as they are now. Reads only."""
    folders = practice.folders(it.matter)
    if path := it.folder.get("path"):
        return _by_path(folders, practice.files(it.matter), path)
    folder_id = it.folder.get("id")
    if prior := it.folder.get("same_as"):
        held = next((f for f in practice.files(it.matter) if f.file_id == prior), None)
        if held is None:
            raise Refused("folder_not_found")
        if not held.folder_id:
            return Place("", "")
        folder_id = held.folder_id
    found = next((f for f in folders if f.folder_id == folder_id), None)
    if found is None:
        raise Refused("folder_not_found")
    return Place(found.folder_id, found.path)
