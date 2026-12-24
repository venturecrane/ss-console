"""Each finished document saved in the client's system once, whatever dies on the way.

THE SEAT DOES NOT CHECK THIS: a new file asked for twice is two files. What prevents it is here, on this disk:

1. Nothing is sent until every file has been checked (check.py): one bad file means none is saved.
2. What will be saved is written down, bytes and all (:func:`pin`). From the first send on, those are the files.
3. A file's receipt says ``sending`` on disk before its first call that changes anything (:class:`_Door`), and
   ``saved`` once it is read back at our own bytes.
4. A later try skips ``saved``. At ``sending`` it only LOOKS: the exact file there is taken as ours, one not there is
   waited for, then handed to SMD. It is never sent again. One exception, upload.py's: a large file whose begin is on
   record is completed, that same file.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eight.plumbing import BEGUN, CUT_OFF, LATER, NOT_SEEN_YET, NOTHING_SENT, OPS, SAVED, SAVES, SENDING, UNREACHABLE
from eight.plumbing import File, Receipt, Seat, files, upload

PLAN, FOLDERS, BYTES = f"{SAVES}/plan.json", f"{SAVES}/folders.json", f"{SAVES}/bytes"
STALE = f"{SAVES}/stale.json"
#: How long a file that went out may stay unseen before SMD is told: shorter than the half hour the caller asks for.
UNSEEN_S = 1500.0
#: upload.py's own words for "ask again": nothing went, or it is not seen yet.
_LOOK_AGAIN = frozenset({"folders_unread", "folder_not_seen_yet", "version_refused"})
#: The only codes that prove a save changed nothing, so its receipt may go and the next try may send it. A list and not
#: "whatever is not a lost answer": a code nobody thought of must leave the receipt, never a second file.
NOTHING_HAPPENED = NOTHING_SENT | {"no_folder", "version_refused", "upload_refused"}
CHANGED = frozenset({"delivered_file_changed", "delivered_file_gone"})


class Stop(Exception):
    """The finish ends here, with this code for its caller."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def refused(codes: list[str]) -> Stop:
    """What the Worker can put right. A number after a code is the file's place in the list handed back."""
    return Stop("refused:" + ",".join(codes))


def waits(code: str) -> bool:
    """Whether a code says "not now" rather than "no"."""
    return code in NOTHING_SENT | LATER | NOT_SEEN_YET | _LOOK_AGAIN or code.partition(":")[0] in UNREACHABLE | CUT_OFF


def stop_for(code: str) -> Stop:
    return Stop(f"not_yet:{code}" if waits(code) else f"for_smd:{code}")


def keep(path: Path, held: dict[str, Any] | bytes) -> None:
    """A record whole on the disk itself before this returns: the send that follows must never outlive its receipt."""
    data = held if isinstance(held, bytes) else json.dumps(held, indent=1).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    with part.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    part.replace(path)
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def load(path: Path) -> dict[str, Any]:
    """A record, {} when there is none. One that is there and cannot be read may say "sent", so it stops everything."""
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        got = None
    if not isinstance(got, dict):
        raise Stop("for_smd:record_unreadable")
    return got


def began(home: Path) -> bool:
    """Whether any file may have gone out. From here on the files are the ones written down, and only those."""
    return any((home / SAVES).glob("file-*.json")) or any((home / BEGUN).glob("file-*.json"))


def touched(home: Path) -> bool:
    """Whether anything at all may have been made in the client's system, a folder too."""
    return began(home) or bool(load(home / FOLDERS))


@dataclass(frozen=True)
class Made:
    """One finished document as it will be saved, its folder still only a name."""

    file: File
    folder_name: str
    data: bytes


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def let_go(home: Path, file_id: str, base: str, work: str) -> None:
    """The client changed a file since it was fetched: the copy is dropped so the work can be made again from a new
    one. The work already made is written down first, so that very work is never taken for the new."""
    keep(home / STALE, {**load(home / STALE), file_id: {"base": base, "work": work}})
    files.start_over(home, file_id)


# -- saving ------------------------------------------------------------------------------------------------------------


def pin(seat: Seat, home: Path, matter_id: str, form: str, made: list[Made]) -> None:
    """Every folder settled, then what will be saved written down. A save that names no folder makes a new one each
    time, and a folder that cannot be told from another must be known before the first file goes."""
    out: list[File] = []
    for m in made:
        folder_id = ""
        if not m.file.revises:
            try:
                folder_id = upload.folder_for(seat, matter_id, m.folder_name, home / FOLDERS)
            except upload.NotSaved as exc:
                unclear = exc.code == "folder_name_ambiguous"
                raise (refused([f"{exc.code}:{m.file.key}"]) if unclear else stop_for(exc.code)) from exc
        path = home / BYTES / f"file-{m.file.key}{Path(m.file.name).suffix}"
        keep(path, m.data)
        out.append(replace(m.file, path=str(path), folder_id=folder_id))
    keep(home / PLAN, {"form": form, "matter_id": matter_id, "files": [asdict(f) for f in out]})


def pinned(home: Path) -> dict[str, Any]:
    """What was written down before the first send: the form, the matter and the files."""
    if not (held := load(home / PLAN)):
        raise Stop("for_smd:record_unreadable")
    return {**held, "files": [File(**f) for f in held["files"]]}


def save_all(seat: Seat, home: Path) -> list[dict[str, Any]]:
    """Every file written down, saved in order; what the reply's record names. Raises :class:`Stop` at the first that
    is not proven saved, and the next try goes on from that one."""
    (home / BEGUN).mkdir(parents=True, exist_ok=True)
    plan, out = pinned(home), []
    for f in plan["files"]:
        r = _saved(seat, home, plan["matter_id"], f)
        out.append({"file_id": r.file_id, "name": r.name, "bytes": r.size, "sha256": r.sha256})
        out[-1] |= {"revises": f.revises} if f.revises else {}
    return out


class _Door:
    """The seat as upload.py has it for one file: the receipt goes to disk before the first call that changes anything.
    Here and not before the save, so a death while only reading never looks like a file that may have gone out. Asking
    where a version may be sent (``begin_version``) saves nothing: the receipt is for the bytes that follow."""

    def __init__(self, seat: Seat, sending: Callable[[], None]) -> None:
        self.seat, self.sending = seat, sending

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        if not OPS[op].read and op != "begin_version":
            self.sending()
        return self.seat.call(op, **args)


def _saved(seat: Seat, home: Path, matter_id: str, f: File) -> Receipt:
    path, begun = home / SAVES / f"file-{f.key}.json", home / BEGUN / f"file-{f.key}.json"
    at, was = datetime.now(timezone.utc).isoformat(), Receipt(**held) if (held := load(path)) else None
    fresh = Receipt(f.key, SENDING, matter_id, f.folder_id, f.name, f.sha256, f.size, at, f.revises)
    if was and was.state == SAVED:
        return was
    if was and not begun.exists():
        file_id = _looked(seat, was, bool(f.revises))
    else:
        if sha(Path(f.path).read_bytes()) != f.sha256:
            raise Stop("for_smd:kept_bytes_changed")
        door = _Door(seat, lambda: None if path.exists() else keep(path, asdict(fresh)))
        try:
            if f.revises:
                to = {"file_id": f.revises, "base_sha256": f.base_sha256, "path": f.path}
                file_id = upload.save_version(door, matter_id=matter_id, **to).file_id
            else:
                to = {"folder_id": f.folder_id, "name": f.name, "path": f.path}
                file_id = upload.save_new(door, matter_id=matter_id, **to, begun=begun).file_id
        except upload.NotSaved as exc:
            if path.exists() and (exc.maybe or begun.exists() or exc.code not in NOTHING_HAPPENED | CHANGED):
                raise stop_for(exc.code) from exc  # it may be there: the receipt stays
            path.unlink(missing_ok=True)
            # Changed by the client since the check: redone, but never with others of the set already saved.
            if exc.code in CHANGED and not began(home):
                let_go(home, f.revises, f.base_sha256, f.sha256)
                raise refused([f"base_not_live:{f.key}"]) from exc
            raise stop_for(exc.code) from exc
    done = replace(was or fresh, state=SAVED, file_id=file_id)
    keep(path, asdict(done))
    return done


def _looked(seat: Seat, was: Receipt, version: bool) -> str:
    """The id of the file an earlier try sent, by its place and bytes: the client's system may keep it under another
    name. Only ever a look."""
    try:
        if version:
            there = was.file_id if upload.version_landed(seat, was.matter_id, was.file_id, was.sha256) else None
        else:
            there = upload.on_matter(seat, was.matter_id, was.folder_id, was.name, was.sha256, was.size)
    except upload.NotSaved as exc:
        raise stop_for(exc.code) from exc
    if there:
        return there
    age = datetime.now(timezone.utc) - datetime.fromisoformat(was.at)
    raise Stop("not_yet:not_read_back" if age.total_seconds() < UNSEEN_S else "for_smd:save_not_proven")
