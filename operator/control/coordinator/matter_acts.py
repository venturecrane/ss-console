"""What a request asks to be done to the matter's own files, done on the seat: a file moved, a folder made. Each act is
written down before it is made, looked for before it is made again, and read back after.

An act is one of the result's ``acts`` (items/code_acts.py has their form). ``send_file`` is none of these: it goes with
the reply (:func:`sent_with`). ``rename_file`` is refused by its own code: the practice system's connector has no call
that gives a file another name.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any, Protocol

from control.coordinator import schema
from control.coordinator.machine import Refused
from control.ports import FileRow, MatterFiles, PortFailed, PracticeSystem, SentFile

MOVE, MAKE, RENAME, SEND = "move_file", "make_folder", "rename_file", "send_file"
NO_RENAME = "rename_not_available"
#: What no further try can mend. The rest is asked again.
NEVER = frozenset({NO_RENAME, "act_unknown", "act_no_matter", "act_file_gone", "act_file_changed", "act_folder_gone"})


class Matter(PracticeSystem, MatterFiles, Protocol):
    """The practice system as the seat has it."""


def _text(act: dict[str, Any], key: str) -> str:
    value = act.get(key) or ""
    if not isinstance(value, str):
        raise Refused("act_unknown")
    return value


def do(conn: sqlite3.Connection, practice: Matter, r: sqlite3.Row, act: Any) -> str:
    """Do one act, or find that it was done: the id of the file or folder it is about."""
    said = act if isinstance(act, dict) else {}
    makes: dict[str, Callable[..., str]] = {MOVE: _move, MAKE: _make}
    if said.get("do") == RENAME:
        raise Refused(NO_RENAME)
    if said.get("do") not in makes:
        raise Refused("act_unknown")
    if not r["matter_id"]:
        raise Refused("act_no_matter")
    one = {k: _text(said, k) for k in ("do", "file_id", "sha256", "parent_id", "to")}
    key = f"{r['pass_n']}:{sha256(json.dumps(one, sort_keys=True).encode()).hexdigest()}"
    kept = conn.execute("SELECT * FROM request_acts WHERE request_id = ? AND key = ?", (r["id"], key)).fetchone()
    if kept and kept["state"] == "done":
        return str(kept["target_id"])

    def settle(state: str, target_id: str) -> None:
        with schema.tx(conn):
            conn.execute(
                "INSERT INTO request_acts VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (request_id, key) DO UPDATE SET target_id = excluded.target_id, state = excluded.state",
                (r["id"], key, one["do"], target_id, state),
            )

    target_id = makes[one["do"]](practice, r["matter_id"], one, lambda: settle("begun", one["file_id"]))
    settle("done", target_id)
    return target_id


def _there(practice: Matter, matter: str, file_id: str, sha: str) -> FileRow:
    """The file on this very matter, with the bytes that were looked at."""
    held = next((f for f in practice.files(matter) if f.file_id == file_id), None)
    if held is None:
        raise Refused("act_file_gone")
    if practice.read_back(file_id).sha256 != sha:
        raise Refused("act_file_changed")
    return held


def _move(practice: Matter, matter: str, act: dict[str, str], begin: Callable[[], None]) -> str:
    file_id, to = act["file_id"], act["to"]
    held = _there(practice, matter, file_id, act["sha256"])
    if not to or to not in {f.folder_id for f in practice.folders(matter)}:
        raise Refused("act_folder_gone")
    if held.folder_id != to:
        begin()
        practice.move_file(matter, file_id, to)
        back = practice.read_back(file_id)
        if (back.folder_id, back.sha256) != (to, act["sha256"]):
            raise PortFailed("act_not_read_back")  # it may still be on its way: looked at again
    return file_id


def _make(practice: Matter, matter: str, act: dict[str, str], begin: Callable[[], None]) -> str:
    above, name = act["parent_id"], act["to"].strip()
    folders = practice.folders(matter)
    if not name or (above and above not in {f.folder_id for f in folders}):
        raise Refused("act_folder_gone")
    for f in folders:
        if (f.parent_id, f.name.casefold()) == (above, name.casefold()):
            return f.folder_id
    begin()
    return practice.make_folder(matter, name, above)


def any_done(conn: sqlite3.Connection, request_id: str) -> bool:
    """Whether an act was made, or may have been."""
    return conn.execute("SELECT 1 FROM request_acts WHERE request_id = ?", (request_id,)).fetchone() is not None


# -- with the reply --------------------------------------------------------------------------------------------


def shaped(raw: Any) -> bool:
    """``sends`` in a result: each ``{"file_id", "sha256"}``, once."""
    if not isinstance(raw, list) or not all(isinstance(s, dict) for s in raw):
        return False
    ids = [s.get("file_id") for s in raw]
    return all(isinstance(s.get(k), str) and s[k] for s in raw for k in ("file_id", "sha256")) and len(set(ids)) == len(
        ids
    )


def check_sent(practice: Matter, matter: str, sends: list[dict[str, str]]) -> None:
    for s in sends:
        if not matter:
            raise Refused("act_no_matter")
        try:
            _there(practice, matter, s["file_id"], s["sha256"])
        except PortFailed:
            return  # not answering is no fault of the work: it is looked at again when the reply goes


def sent_with(
    practice: Matter, matter: str, sends: list[dict[str, str]], at: Callable[[str], Path], sha_of: Callable[[Path], str]
) -> tuple[SentFile, ...]:
    """The files the reply carries, fetched as they are now and held to the bytes that were looked at. ``at``: where
    bytes with that sha256 are kept until the request ends."""
    out = []
    for s in sends:
        held, path = _there(practice, matter, s["file_id"], s["sha256"]), at(s["sha256"])
        if not (path.is_file() and sha_of(path) == s["sha256"]):
            path.parent.mkdir(parents=True, exist_ok=True)
            practice.fetch(matter, s["file_id"], path)
            if sha_of(path) != s["sha256"]:
                path.unlink(missing_ok=True)
                raise Refused("act_file_changed")
        out.append(SentFile(held.name, path, s["sha256"]))
    return tuple(out)


__all__ = [
    "MAKE",
    "MOVE",
    "NEVER",
    "NO_RENAME",
    "SEND",
    "Matter",
    "any_done",
    "check_sent",
    "do",
    "sent_with",
    "shaped",
]
