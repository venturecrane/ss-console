"""A finished file onto the matter: its folder settled, the file sent once, and read back at our own bytes.

NOTHING HERE STOPS A SECOND FILE BY ITSELF: the client's system keeps no key, so a new file asked for twice is two.
The caller's receipt, on disk before :func:`save_new`, prevents it. ``NotSaved.maybe`` says something may have gone
out: then only look (:func:`on_matter`, :func:`version_landed`). One exception: while a large file's ``begun`` record
exists, :func:`save_new` completes that same file and makes no other.

A file past the connector's read limit goes from this disk straight to the store, its begin recorded first. The
address it goes to is a credential: in memory for one send, never in a record, an error or a log.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jobs.filing import full_name
from jobs.proof import readback

from eight.plumbing import NOTHING_SENT, Seat, ops
from eight.plumbing.folders import AGAIN_AFTER_S, NotSaved, keep_first, load
from eight.plumbing.folders import folder_for as folder_for  # asked for by this name with the save

#: How often a large file's bytes are sent in all, or its file begun.
SENDS = 2
#: The answers that say a save did not happen. Any other failure may have: it is looked for, never sent again.
NOT_SENT = NOTHING_SENT | {"no_folder", "version_refused"}
_CONNECTOR = Path(__file__).resolve().parents[2] / "connectors/smokeball/smokeball_connector/client.py"


@dataclass(frozen=True)
class Saved:
    """A file on the matter, read back by its id at ``sha256``."""

    file_id: str
    folder_id: str
    name: str
    size: int
    sha256: str


def read_limit() -> int:
    """The connector's own read limit, from its source: a product of whole numbers."""
    said = re.findall(r"^_MAX_DOWNLOAD_BYTES = ([\d *]+)$", _CONNECTOR.read_text(encoding="utf-8"), re.M)
    return math.prod(int(n) for n in said[0].split("*"))


def _sha(seat: Seat, matter_id: str, file_id: str) -> str | None:
    """The file's bytes now; None when it holds none that can be read. Raises when nobody could look."""
    got = ops.read_sha(seat, matter_id=matter_id, file_id=file_id)
    if not got["ok"] and got["error"] != "not_readable":
        raise NotSaved(got["error"])
    return str(got["sha256"]) if got["ok"] else None


def _there(seat: Seat, matter_id: str, folder_id: str, name: str, size: int) -> dict[str, tuple[str, str | None]]:
    """Each file in this folder of this name or this size, by id: its name now, and its bytes' sha256. The client's
    system keeps some names otherwise than they were sent, so a name alone never says a file is not there."""
    got = ops.matter_listing(seat, matter_id=matter_id)
    if not got["ok"]:
        raise NotSaved(got["error"])
    held = {str(f["id"]): full_name(f) for f in got["files"]
            if f.get("folderId") == folder_id and (full_name(f) == name or f.get("size") == size)}  # fmt: skip
    return {i: (called, _sha(seat, matter_id, i)) for i, called in held.items()}


def on_matter(seat: Seat, matter_id: str, folder_id: str, name: str, sha256: str, size: int = -1) -> str | None:
    """The id of this very file, in this folder at these bytes. None: not there yet. Raises when nobody could look."""
    there = _there(seat, matter_id, folder_id, name, size)
    return next((i for i, (_name, sha) in there.items() if sha == sha256), None)


def version_landed(seat: Seat, matter_id: str, file_id: str, sha256: str) -> bool:
    """Whether the file reads back at these bytes now. A new version can show minutes after its send."""
    return _sha(seat, matter_id, file_id) == sha256


def _seen(look: Callable[[], Any]) -> Any:
    """``look`` until it finds what was just sent: never the send again. A look nobody could make is no answer."""
    for n in range(readback.READBACK_TRIES):
        time.sleep(readback.READBACK_PAUSE_SECONDS if n else 0)
        with suppress(NotSaved):
            if got := look():
                return got
    return None


@dataclass(frozen=True)
class _New:
    """One new file being saved; ``begun`` is the record of its begin when it is a large one."""

    seat: Seat
    to: dict[str, str]  # matter_id, folder_id, name, sha256
    path: str
    begun: Path

    def saved(self, file_id: str) -> Saved:
        self.begun.unlink(missing_ok=True)
        return Saved(file_id, self.to["folder_id"], self.to["name"], Path(self.path).stat().st_size, self.to["sha256"])


def save_new(seat: Seat, *, matter_id: str, folder_id: str, name: str, path: str, begun: Path) -> Saved:
    """A new file into a settled folder. ``begun``: where a large file's begin is recorded, the caller's own."""
    if not folder_id:
        raise NotSaved("no_folder")
    data = Path(path).read_bytes()
    to = {"matter_id": matter_id, "folder_id": folder_id, "name": name}
    new = _New(seat, {**to, "sha256": hashlib.sha256(data).hexdigest()}, path, begun)
    if held := load(begun):
        try:
            return _resume(new, held)
        except NotSaved as exc:
            raise NotSaved(exc.code, maybe=True) from exc  # its file was begun, whatever stopped this try
    there = _there(seat, matter_id, folder_id, name, len(data))
    if ours := [i for i, (_name, sha) in there.items() if sha == new.to["sha256"]]:
        return new.saved(ours[0])
    if len(data) > read_limit():
        return _begin(new, 1, list(there))
    got = ops.send_file(seat, **to, folder_name="", path=path)
    if not got["ok"] and got["error"] in NOT_SENT:
        raise NotSaved(got["error"])
    if found := _seen(lambda: on_matter(seat, **new.to, size=len(data))):
        return new.saved(found)
    raise NotSaved("not_read_back", maybe=True)


def _begin(new: _New, begins: int, there: list[str]) -> Saved:
    """The empty file made, then filled. Recorded before it is asked for: a begin whose answer was lost may have left
    an empty file, so there is never a second. ``there``: the files already of this name, never ours."""
    held = {"sha256": new.to["sha256"], "at": time.time(), "begins": begins, "sends": 0, "there": there}
    keep_first(new.begun, held)
    got = ops.begin_file(new.seat, **new.to, folder_name="")
    if got["ok"]:
        return _fill(new, {**held, "file_id": got["file_id"]}, got)
    if got["error"] in NOT_SENT:
        new.begun.unlink()
        raise NotSaved(got["error"])
    raise NotSaved("upload_pending", maybe=True)


def _fill(new: _New, held: dict[str, Any], up: dict[str, Any]) -> Saved:
    held |= {"at": time.time(), "sent": True, "sends": held["sends"] + 1, "write": up["write"]}
    keep_first(new.begun, held)
    code = _put(new.seat, new.to["matter_id"], held["file_id"], new.to["sha256"], up, new.path)
    if not code:
        return new.saved(held["file_id"])
    keep_first(new.begun, {**held, "write": None, "sent": code != "upload_refused"})
    raise NotSaved("upload_pending", maybe=True)


def _resume(new: _New, held: dict[str, Any]) -> Saved:
    """A begin cut short, that same file. Ours there: done. Anybody else's bytes: nothing is sent over them. No bytes:
    sent again only when no send of ours can still land, and twice at most. Begun once more only when it is known by
    its id and the firm moved or deleted it; one never seen may be there all the same, and is SMD's."""
    early, matter_id, name = time.time() - held["at"] < AGAIN_AFTER_S, new.to["matter_id"], new.to["name"]
    there = _there(new.seat, matter_id, new.to["folder_id"], name, Path(new.path).stat().st_size)
    empty = [i for i, was in there.items() if was == (name, None) and i not in held["there"]]  # a lost begin's own
    file_id = held.get("file_id") or (empty[0] if len(empty) == 1 else "")
    if not file_id:
        raise NotSaved("upload_pending" if early else "begin_not_seen")
    meta = ops.file_meta(new.seat, matter_id=matter_id, file_id=file_id)
    if not meta["ok"]:
        raise _unread(new, held)
    if held.pop("unread_at", None):
        keep_first(new.begun, held)
    now = _sha(new.seat, matter_id, file_id)  # after meta: a later change stops the send there
    ours = now == new.to["sha256"]
    if now is None and early and held.get("sent"):
        raise NotSaved("upload_pending")
    if write := held.pop("write", None):
        keep_first(new.begun, held)
        ops.end_upload(new.seat, write=write, error=None if ours else "not_read_back")
    if ours:
        return new.saved(file_id)
    if now is not None or held["sha256"] != new.to["sha256"]:
        raise NotSaved("begun_file_changed")
    gone = meta["deleted"] or meta["folder_id"] != new.to["folder_id"]
    if held["sends"] >= SENDS or (gone and held["begins"] >= SENDS):
        raise NotSaved("begun_file_gone" if gone else "upload_never_read")
    if gone:
        return _begin(new, held["begins"] + 1, list(there))
    got = ops.begin_version(new.seat, **{**new.to, "name": meta["name"]}, file_id=file_id, version=str(meta["version"]))
    if not got["ok"]:
        raise NotSaved("upload_pending")
    return _fill(new, {**held, "file_id": file_id}, got)


def _unread(new: _New, held: dict[str, Any]) -> NotSaved:
    """Its record could not be read, which is never "gone": waited for, and not for ever."""
    over = time.time() - held.setdefault("unread_at", time.time()) >= SENDS * AGAIN_AFTER_S
    if over and (write := held.pop("write", None)):
        ops.end_upload(new.seat, write=write, error="upload_never_read")
    keep_first(new.begun, held)
    return NotSaved("upload_never_read" if over else "upload_pending")


def _put(seat: Seat, matter_id: str, file_id: str, sha256: str, up: dict[str, Any], path: str) -> str:
    """A begun upload's bytes to the store (a small version went with its own call), read back by the file's id: "" or
    why not. Refused, nothing was stored; after any other answer they may have landed, so they are looked for."""
    got = ops.put_bytes(seat, url=up["url"], path=path) if "url" in up else up
    code = "upload_refused"
    if got.get("error") != code:
        code = "" if _seen(lambda: version_landed(seat, matter_id, file_id, sha256)) else "not_read_back"
    if "write" in up:  # the seat's own note of it: one not taken changes nothing about the file
        ops.end_upload(seat, write=up["write"], error=code or None)
    return code


def save_version(seat: Seat, *, matter_id: str, file_id: str, base_sha256: str, path: str) -> Saved:
    """A new version in place, only while the file holds the bytes the work was made from; at ours already, done."""
    data = Path(path).read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    meta = ops.file_meta(seat, matter_id=matter_id, file_id=file_id)
    if not meta["ok"]:
        raise NotSaved("spool_failed")  # nothing read, nothing sent
    if meta["deleted"] or not meta["version"] or Path(meta["name"]).suffix.lower() != Path(path).suffix.lower():
        raise NotSaved("delivered_file_gone")
    now = _sha(seat, matter_id, file_id)
    if now not in (sha256, base_sha256):
        raise NotSaved("delivered_file_changed")
    done = Saved(file_id, meta["folder_id"], meta["name"], len(data), sha256)
    if now == sha256:
        return done
    to = {k: meta[k] for k in ("version", "folder_id", "name")} | {"matter_id": matter_id, "file_id": file_id}
    large = len(data) > read_limit()
    got = ops.begin_version(seat, **to, sha256=sha256) if large else ops.send_version(seat, **to, path=path)
    if not got["ok"] and (large or got["error"] in NOT_SENT):  # large: only an address was asked for, nothing saved
        raise NotSaved(got["error"])
    if code := _put(seat, matter_id, file_id, sha256, got, path):
        raise NotSaved(code, maybe=code == "not_read_back")
    return done
