"""The finished work saved on its matter, each file once: a new file in its folder, or a new version of the
client's own file.

One rule for each thing that must never happen:
  saved twice     a receipt is on the disk before every send and every folder made. One that got no answer is looked for
                  by its bytes, later too, and never sent again, but for a new version the seat still shows was never made.
  wrong matter    each file goes to the matter of the task it is for, which the plan takes from the seat's row alone.
  client's edit   a new version goes only over the bytes the work was made from.
The plan, the receipts and the record sent are in ``<home>/saves``. From the first receipt on, the plan is fixed.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any

from tasks.filing import full_name
from tasks.proof.readback import READBACK_PAUSE_SECONDS, READBACK_TRIES
from records_contract import first_copy

from eight.plumbing import NOTHING_SENT, Seat, later, ops

Answer = dict[str, Any]
SAVES, PLAN, SENT = "saves", "saves/plan.json", "saves/record-sent.json"
#: Sent, and not seen on the matter yet: looked for again later (its first words are what the Coordinator goes by).
NOT_SHOWN = "seat_error_not_read_back"
LANDS_BY = 2100.0  # seconds after a send broke off: the seat may work on it for 900 more, and it shows within minutes
FETCH_AGAIN = (
    "WRONG: not saved: the client has changed a document you made a new version of. `fetch` each document you revise "
    "again, make your changes in the new copy, and hand that back. Keep every change of theirs."
)
_LOOKS = str.maketrans("\u2018\u2019\u201c\u201d\u2013\u2014\u2212\u00a0", "''\"\"--- ")


class Stop(Exception):
    """Not saved, or not yet: its code, what the Worker is to fix ("": nothing of theirs), and what SMD is told instead."""

    def __init__(self, code: str, say: str = "", smd: str = "") -> None:
        super().__init__(code)
        self.code, self.say, self.smd = code, say, smd


def asked(got: Answer) -> Answer:
    """A good answer, else the stop: a seat out of reach now is asked again later, and a refusal is for good."""
    if got["ok"]:
        return got
    code = str(got["error"])
    raise Stop(f"seat_error_{code}" if later(code) else f"save_refused_{code}")


def keep(path: Path, held: Answer | bytes) -> None:
    """On the disk itself, name and all, before this returns."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    with part.open("wb") as f:
        f.write(held if isinstance(held, bytes) else json.dumps(held, indent=1).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(part, path)
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def load(path: Path) -> Answer:
    """What was kept, {} when nothing was. One that cannot be read stops everything: it may say "sent"."""
    try:
        return dict(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else {}
    except (OSError, ValueError, TypeError) as exc:
        raise Stop("record_unreadable") from exc


def receipt(home: Path, key: str) -> Path:
    return home / SAVES / f"receipt-{key}.json"


def began(home: Path) -> bool:
    """Whether anything was ever sent for this request, a folder and the reply too."""
    return (home / SENT).exists() or any((home / SAVES).glob("receipt-*.json"))


def _once(at: Path, got: Answer) -> None:
    """After the one send whose receipt is ``at``. Only an answer that proves nothing went takes the receipt away."""
    if not got["ok"] and got["error"] in NOTHING_SENT | {"version_refused"}:
        at.unlink()
        raise Stop(f"seat_error_{got['error']}")


def save_all(home: Path, seat: Seat, plan: Answer) -> list[Answer]:
    """Every file of the plan on its own matter and read back; what the reply's record says of each. Safe to ask again.
    All are looked at before the first is sent, so no set is left half saved for something that could be seen."""
    files = [{"matter_id": plan.get("matter_id"), **f} for f in plan["files"]]  # one for all: a plan kept before tasks
    if not began(home):
        for f in files:
            if f["file_id"]:
                _unchanged(home, seat, f["matter_id"], f, files)
        for matter in dict.fromkeys(f["matter_id"] for f in files if not f["file_id"]):
            got = asked(ops.matter_folders(seat, matter_id=matter))
            for f in (f for f in files if not f["file_id"] and f["matter_id"] == matter):
                _find(got, _parts(f["folder_name"]))
    ids = _new_files(home, seat, {n: f for n, f in enumerate(files) if not f["file_id"]})
    for n, f in ((n, f) for n, f in enumerate(files) if f["file_id"]):  # last: a copy asked for beside one is not it
        ids[n] = _new_version(home, seat, f["matter_id"], f, receipt(home, f"file-{n}"))
    return [{"file_id": ids[n], **{k: f[k] for k in ("name", "bytes", "sha256", "task") if k in f}}
            | ({"revises": ids[n]} if f["file_id"] else {}) for n, f in enumerate(files)]  # fmt: skip


def as_they_are(seat: Seat, plan: Answer, done: list[Answer]) -> None:
    """Each saved file named by the bytes the client has now: somebody may have worked on it since it was seen, and the
    seat ends a request whose reply names bytes that are not there."""
    for f, said in zip(plan["files"], done, strict=True):
        with tempfile.TemporaryDirectory() as came:
            at = {"matter_id": f.get("matter_id") or plan.get("matter_id"), "files": {said["file_id"]: "now"}}
            got = ops.pull_files(seat, **at, dest=came, partial=True)
            if got["ok"] and said["file_id"] in got["sha256"]:
                said |= {"sha256": got["sha256"][said["file_id"]], "bytes": (Path(came) / "now").stat().st_size}


# -- a new version of the client's file --------------------------------------------------------------------------------


def _unchanged(home: Path, seat: Seat, matter: str, f: Answer, files: list[Answer]) -> Answer:
    """The client's file as it is, holding still what the work was made from; else the work is made again from
    what it holds now, unless part of it is saved already."""
    got = ops.read_sha(seat, matter_id=matter, file_id=f["file_id"])
    if got.get("error") == "not_readable":
        raise Stop("delivered_file_gone")
    if asked(got)["sha256"] == f["base_sha256"]:
        return {k: got[k] for k in ("version", "folder_id", "name")}
    if began(home):
        raise Stop("client_changed_a_file_after_part_was_saved")
    for v in filter(None, (v["file_id"] for v in files)):
        first_copy.start_over(home, v)
    raise Stop("client_changed_the_file", FETCH_AGAIN)


def _new_version(home: Path, seat: Seat, matter: str, f: Answer, at: Path) -> str:
    fid, held = f["file_id"], load(at)
    if held.get("seen"):  # proven once: what the client makes of it since is theirs
        return fid
    where = {} if held else _unchanged(home, seat, matter, f, [f])  # a change after this look is refused by the seat
    if held.get("version") and time.time() - at.stat().st_mtime > LANDS_BY:
        got = ops.read_sha(seat, matter_id=matter, file_id=fid)
        if got.get("sha256") == f["base_sha256"] and got["version"] == held["version"]:
            where = {k: got[k] for k in ("version", "folder_id", "name")}  # the very version: that send never landed
    if where:
        keep(at, {"file_id": fid})
        got = ops.send_version(seat, matter_id=matter, file_id=fid, path=f["path"], **where)
        if not held:  # a second send's refusal says nothing of the first: its receipt stays
            _once(at, got)
        if not got["ok"]:  # over, with no answer: only then does the receipt name the version it was for
            keep(at, {"file_id": fid, "version": where["version"]})
    for n in range(READBACK_TRIES):  # a new version can show the old bytes for minutes: waited for
        if n:
            time.sleep(READBACK_PAUSE_SECONDS)
        got = ops.read_sha(seat, matter_id=matter, file_id=fid)
        if got.get("error") != "not_readable" and asked(got)["sha256"] == f["sha256"]:
            keep(at, {"file_id": fid, "seen": True})
            return fid
    raise Stop(NOT_SHOWN)


# -- a new file, and its folder ----------------------------------------------------------------------------------------


def _new_files(home: Path, seat: Seat, files: dict[int, Answer]) -> dict[int, str]:
    """Each new file's id. A send does not say it, so it is found by its name or size, and its bytes. All are sent, then
    all are looked for: one look reads the whole list of the matter, which takes long on a large one."""
    at = {n: receipt(home, f"file-{n}") for n in files}
    held, folders = {n: load(at[n]) for n in files}, dict[Any, str]()
    first = {(f["matter_id"], f["sha256"]): n for n, f in reversed(files.items())}  # the same bytes twice are one file
    _look(seat, {n: f for n, f in files.items() if not held[n]}, held, at)
    for n, f in ((n, files[n]) for n in sorted(first.values()) if not held[n]):
        to = (f["matter_id"], f["folder_name"])
        folders[to] = folders.get(to) or folder_for(home, seat, f["matter_id"], f["folder_name"])
        keep(at[n], {"file_id": ""})
        where = {"folder_id": folders[to], "folder_name": f["folder_name"], "name": f["name"]}
        _once(at[n], ops.send_file(seat, matter_id=f["matter_id"], path=f["path"], **where))
    for n in range(READBACK_TRIES):
        time.sleep(READBACK_PAUSE_SECONDS if n else 0)
        _look(seat, files, held, at)
        if all(h.get("file_id") for h in held.values()):
            return {n: str(h["file_id"]) for n, h in held.items()}
    raise Stop(NOT_SHOWN)


def _look(seat: Seat, files: dict[int, Answer], held: dict[int, Answer], at: dict[int, Path]) -> None:
    """The receipt of each file not seen yet whose bytes are on its matter, in any folder of it, told its id."""
    todo = [(n, f) for n, f in files.items() if not held[n].get("file_id")]
    for matter in dict.fromkeys(f["matter_id"] for _n, f in todo):
        rows = asked(ops.matter_listing(seat, matter_id=matter))["files"]
        for n, f in (t for t in todo if t[1]["matter_id"] == matter):
            for row in (r for r in rows if full_name(r) == f["name"] or r["size"] == f["bytes"]):
                got = ops.read_sha(seat, matter_id=matter, file_id=str(row["id"]))
                if got.get("error") != "not_readable" and asked(got)["sha256"] == f["sha256"]:
                    held[n] = {"file_id": str(row["id"])}
                    keep(at[n], held[n])
                    break


def _parts(path: Any) -> tuple[str, ...]:
    return tuple(p.strip() for p in str(path or "").split("/") if p.strip())


def _key(path: Any) -> tuple[str, ...]:
    """A folder's path as two are compared: look-alike characters, spacing, case and end punctuation set aside."""
    plain = (" ".join(unicodedata.normalize("NFKC", p).translate(_LOOKS).split()) for p in _parts(path))
    return tuple(p.rstrip(".,;:!? ").casefold() for p in plain)


def _find(got: Answer, want: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    """(the deepest folder of the path ``want`` there is, the names to make under it). A plain name that is no top
    folder's is that of one at any depth, when a single path holds it; several are never guessed between. Folders at
    one path are one: exactly as named, else with most files, else with the earliest."""

    def rank(f: Answer) -> tuple[bool, int, str]:
        held = [str(x.get("created") or "~") for x in got["files"] if x.get("folderId") == f["id"]]
        return _parts(f["path"])[-1] not in want, -len(held), min(held, default="~")

    folders = [(_key(f["path"]), f) for f in got["folders"] if _parts(f["path"])]
    key = _key("/".join(want))
    for n in range(len(key), 0, -1):
        hits = [(k, f) for k, f in folders if k == key[:n]]
        hits = hits or [(k, f) for k, f in folders if len(key) == 1 and k[-1:] == key]
        if len({k for k, _f in hits}) > 1:
            paths = sorted({"/".join(_parts(f["path"])) for _k, f in hits})
            raise Stop("folder_name_ambiguous", f"WRONG: not saved: the folder is one of these, name it by its whole "
                       f"path: {', '.join(paths)}")  # fmt: skip
        if hits:
            return str(min((f for _k, f in hits), key=rank)["id"]), want[n:]
    return "", want


def folder_for(home: Path, seat: Seat, matter: str, name: str) -> str:
    """The id of the matter's folder of this name or path, made when there is none. One whose making was not answered is
    waited for in the matter's own list, and never made again: that would be a second folder."""
    for n in range(READBACK_TRIES):
        if n:
            time.sleep(READBACK_PAUSE_SECONDS)
        folder, missing = _find(asked(ops.matter_folders(seat, matter_id=matter)), _parts(name))
        for part in missing:
            folder = _made(home, seat, matter, folder, part)
            if not folder:
                break
        if folder:
            return folder
    raise Stop("seat_error_folder_not_seen")


def _made(home: Path, seat: Seat, matter: str, parent: str, name: str) -> str:
    """The new folder's id; "" while it is not known."""
    told = hashlib.sha256("/".join((matter, parent, *_key(name))).encode()).hexdigest()[:16]
    at = receipt(home, f"folder-{told}")
    if not (held := load(at)):
        keep(at, held := {"name": name, "folder_id": ""})
        got = ops.make_folder(seat, matter_id=matter, name=name, parent_id=parent)
        _once(at, got)
        if got["ok"]:
            keep(at, held := {**held, "folder_id": got["folder_id"]})
    return str(held["folder_id"])
