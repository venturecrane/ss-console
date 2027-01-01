"""The reads that are more than one command: files in pieces, a matter's folders beside its files, files by their ids.
``RealSeat.call`` finds each by its call's name. "Not there" and "could not be looked at" are always two answers here."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shlex
import shutil
import tempfile
import time
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
from operator_connector_sdk.library import roster  # pyright: ignore[reportMissingImports] - the tasks venv's
from tasks import seat_layout
from tasks.matter import pull
from tasks.proof.readback import remote_sha
from tasks.seat import normalize_file
from workspace_broker import knowledge_for as knowledge

if TYPE_CHECKING:
    from document_deliverables.plumbing import Answer
    from document_deliverables.plumbing.seat import RealSeat

CONFIG, NOTES, NOTE_BYTES = seat_layout.SMD_CONFIG, "/opt/data/.smd-root/working-notes", 4000
ROSTER = f"{Path(roster.DEFAULT_DIR).name}/{roster.FILE_NAME}"  # as ``firm_files`` names it
GONE = (400, 404, 410)
ROLES = {"styles": "base", "marked": "base", "prototypes": "base", "example": "examples"}
FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")


class SeatUnreachable(RuntimeError):
    """No answer came back: the connection, or a broker not up yet. Never the seat saying no."""


def answer_file(seat: RealSeat, graph_message_id: str, attachment_id: str, dest: str) -> Answer:
    """The file whole, or none of it: one too large for an answer comes in pieces, all of one size and sha256."""
    ask = ("answer-file", graph_message_id, attachment_id)
    got, data = seat.broker(*ask), b""
    if pieces := got.get("error") == "file_in_pieces":
        got = seat.broker(*ask, "0")
    first = got
    while got["ok"]:
        try:
            piece = base64.b64decode(str(got.get("b64") or ""), validate=True)
        except ValueError:
            piece, pieces = b"", True
        same = all(got.get(k) == first.get(k) for k in ("size", "sha256")) and got.get("offset") == len(data)
        data += piece
        if pieces and (not same or not piece or type(got.get("size")) is not int):
            break
        if not pieces or len(data) >= got["size"]:
            if hashlib.sha256(data).hexdigest() != first.get("sha256"):
                break
            part = Path(dest + ".part")
            part.write_bytes(data)
            part.replace(dest)
            return {"ok": True, "name": str(first.get("name") or ""), "sha256": first["sha256"], "bytes": len(data)}
        got = seat.broker(*ask, str(len(data)))
    return {"ok": False, "error": "file_unreadable"} if got["ok"] else got


def page_readings(seat: RealSeat, sha256: str, pages: list[int]) -> Answer:
    if not re.fullmatch(r"[0-9a-f]{64}", sha256) or not 0 < len(pages) <= 400:
        return {"ok": False, "error": "bad_query"}
    args = (seat_layout.TASKS_TEXTCACHE, sha256, ",".join(str(int(p)) for p in pages))
    return seat.program("page_readings", *args, python=seat_layout.TASKS_PYTHON)


def _look(seat: RealSeat, path: str) -> tuple[bool, bytes] | None:
    """What is at a root-only path: whether it was read whole, and its bytes. None: the seat says nothing is there."""
    q = shlex.quote(path)
    done = seat.root(["sh", "-c", f"if [ -e {q} ]; then echo @@SEAT@@HAVE; cat {q}; else echo @@SEAT@@NONE; fi"])
    if b"@@SEAT@@HAVE\n" in done.stdout:
        return done.returncode == 0, done.stdout.split(b"@@SEAT@@HAVE\n", 1)[1]
    if b"@@SEAT@@NONE" in done.stdout:
        return None
    raise SeatUnreachable("no answer from the seat")


def _file(seat: RealSeat, path: str) -> bytes | None:
    if (got := _look(seat, path)) and not got[0]:
        raise SeatUnreachable("half a file from the seat")
    return got[1] if got else None


def firm_files(seat: RealSeat, names: list[str]) -> Answer:
    if any(n.startswith("/") or ".." in n.split("/") for n in names):
        return {"ok": False, "error": "bad_query"}
    held = {n: _file(seat, f"{CONFIG}/{n}") for n in names}
    return {"ok": True, "files": {n: None if b is None else b.decode("utf-8") for n, b in held.items()}}


def working_notes(seat: RealSeat, names: list[str]) -> Answer:
    got = seat.program("working_notes", "read", NOTES, str(NOTE_BYTES), *names)
    if "working_notes" not in got:
        return got
    held = {n: [state, base64.b64decode(b)] for n, (state, b) in got["working_notes"].items()}
    return {"ok": True, "notes": {n: [state, b.decode("utf-8", "replace")] for n, (state, b) in held.items()}}


def knowledge_for(seat: RealSeat, work: str, person: str = "", subject: str = "", scheduled: bool = False) -> Answer:
    """The Knowledge Base's answer, asked as the agent user, whose database the notes are in: root never opens it. A
    seat one version behind has no such verb: the same choice is made here, of its files as they are read."""
    asked = {k: v for k, v in (("work", work), ("person", person), ("subject", subject), ("scheduled", scheduled)) if v}
    got = seat.connector("knowledge_for", json.dumps(asked), seat_layout.BROKER_PYTHON, seat_layout.BROKER_ROOT)
    if got.get("error") != "unknown_verb":
        return got
    rels = {part: f"specs/{rel}" for part, _section, rel, _reach in knowledge.PARTS}
    held = firm_files(seat, [ROSTER, *rels.values()])["files"]
    rules = {part: knowledge.rules_of(held[rel]) for part, rel in rels.items()}
    choose = partial(knowledge.select, rules, knowledge.people_of(held[ROSTER]) or {})
    notes = f"{seat_layout.DATA}/agent-state.db"
    return knowledge.whole(asked, choose, lambda a: seat.connector("ways_before", notes, a)["ways"])


def responsible_attorney(seat: RealSeat, matter_id: str) -> Answer:
    got = seat.connector("responsible_attorney", matter_id)
    return {"ok": True, "name": got["responsible_attorney"] or ""} if got["ok"] else got


def library(seat: RealSeat, kind: str, dest: str) -> Answer:
    """The ledger is read here, since today's program takes one it cannot read for an empty library; the program then
    gives the bytes, and each is matched to its row by its sha256."""
    unreadable: Answer = {"ok": False, "error": "library_unreadable"}
    ledger = _file(seat, f"{CONFIG}/specs/library/accepted.json")
    if ledger is None:
        none: Answer = {"ok": True, "files": [], "kinds": [], "attorneys": []}
        return unreadable if _look(seat, f"{CONFIG}/specs/library") else none
    try:
        rows = [e for e in json.loads(ledger)["entries"] if e["contract"] in ROLES]
        rows.sort(key=lambda e: e["accepted_at"])
        kinds, mine = sorted({e["kind"] for e in rows}), {e["sha256"] for e in rows if e["kind"] == kind}
    except (ValueError, KeyError, TypeError):
        return unreadable
    got = seat.program("library", f"{CONFIG}/specs", kind) if mine else {"ok": True, "base": [], "examples": []}
    if not got["ok"]:
        return got
    came = [base64.b64decode(e["data"]) for e in got["base"] + got["examples"]]
    data = {hashlib.sha256(b).hexdigest(): b for b in came}
    if mine - set(data):
        return unreadable
    for sha in mine:
        (Path(dest) / f"{sha}.docx").write_bytes(data[sha])
    who = [" ".join((e.get("attorney") or "").split()).casefold() or None for e in rows]
    keep = ("set_type", "file_id", "sha256", "accepted_at")
    files = [{"role": ROLES[e["contract"]], "attorney": w, **{k: e.get(k) for k in keep}}
             for e, w in zip(rows, who, strict=True) if e["kind"] == kind]  # fmt: skip
    return {"ok": True, "files": files, "kinds": kinds, "attorneys": sorted({w for w in who if w})}


def matter_listing(seat: RealSeat, matter_id: str, within: float = 0) -> Answer:
    ssh = seat.ssh(within)
    rows = [f for f in ssh.list_files(matter_id) if not f.get("deleted")]
    paths = {str(f.get("id")): str(f.get("path") or "").strip("/") for f in ssh.folder_tree(matter_id)}
    keep = ("id", "name", "ext", "size", "folderId", "modified", "created")
    return {"ok": True, "files": [{**{k: r.get(k) for k in keep}, "updated": r.get("modified") or r.get("created"),
                                   "folder": paths.get(str(r.get("folderId")), "")} for r in rows]}  # fmt: skip


def matter_folders(seat: RealSeat, matter_id: str) -> Answer:
    ssh = seat.ssh()
    folders = [{k: f.get(k) for k in ("id", "name", "parentId", "path")} for f in ssh.folder_tree(matter_id)]
    rows = [f for f in ssh.list_files(matter_id) if not f.get("deleted")]
    return {"ok": True, "folders": folders, "files": [{k: f.get(k) for k in ("folderId", "created")} for f in rows]}


def read_sha(seat: RealSeat, matter_id: str, file_id: str) -> Answer:
    """Its bytes as they are now. ``not_readable``: gone, or it holds none. A look that failed is never that: a file
    that is gone breaks the program as a failed read does, so what it broke on is asked for."""
    meta, sha = seat.connector("file_meta", matter_id, file_id), None
    if meta.get("error") == "no_payload":
        why = seat.connector("files_meta", matter_id, file_id)
        if why["ok"] and why["files"][0].get("status") in GONE:
            return {"ok": False, "error": "not_readable"}
    if not meta["ok"]:
        return meta
    with tempfile.TemporaryDirectory(prefix="readback-") as work:
        try:
            sha = None if meta["deleted"] else remote_sha(seat.ssh(), matter_id, file_id, Path(work))
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (403, 404):
                raise ConnectionError from None
        except httpx.HTTPError:
            raise ConnectionError from None  # its words hold the address, which is a credential
    if sha is None:
        return {"ok": False, "error": "not_readable"}
    return {"ok": True, "sha256": sha, **{k: meta[k] for k in ("version", "folder_id", "name")}}


def pull_files(seat: RealSeat, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> Answer:
    """Each by its own id, never through a listing. One that did not come is named with why; without ``partial`` that is
    an error."""
    if len({Path(n).name.casefold() for n in files.values()}) != len(files):
        return {"ok": False, "error": "ambiguous_delivery"}  # two files, one name: never one over the other
    rows = _details(seat, matter_id, list(files))
    for _n in range(pull.RETRY_PASSES):
        if not (again := [f for f, r in rows.items() if "ok" in r and pull.retryable(r)]):
            break
        time.sleep(pull.RETRY_PAUSE_SECONDS)
        rows |= _details(seat, matter_id, again)
    got: Answer = {"sha256": {}, "created": {}, "failed": {}}
    with tempfile.TemporaryDirectory(prefix=".pull-files-", dir=Path(dest).parent) as work:
        found = [pull.target(r) for r in rows.values() if "ok" not in r]
        came = {str(r["id"]): r for r in pull.fetch_all(seat.ssh(), matter_id, found, Path(work), lambda _l: None)}
        for f, name in files.items():
            row, target = came.get(f) or rows[f], Path(dest) / Path(name).name
            try:
                if not (row.get("ok") and (path := pull.resolve(came, f))):  # the same bytes twice: one path for both
                    raise OSError(f"{row.get('error')} HTTP {row.get('http_status')}")
                shutil.copyfile(path, target)
                got["sha256"][f], got["created"][f] = str(row["sha256"]), rows[f]["created"]
            except OSError as exc:
                target.unlink(missing_ok=True)
                got["failed"][f] = why_not(str(exc))
    lost = got["failed"] and not partial
    return {"ok": False, "error": "delivered_file_missing", **got} if lost else {"ok": True, **got}


def _details(seat: RealSeat, matter_id: str, ids: list[str]) -> dict[str, Answer]:
    """Each id's listing row, or its failed row: a 4xx time cannot clear is said once, as a 404 or a 403."""
    out, asked = {}, [f for f in ids if FILE_ID.fullmatch(f)]
    answers = [{"id": f, "status": 404} for f in ids if f not in asked]
    for n in range(0, len(asked), 40):
        got = seat.connector("files_meta", matter_id, ",".join(asked[n : n + 40]))
        if not got["ok"]:
            raise SeatUnreachable("no file details from the seat")
        answers += got["files"]
    for r in answers:
        row, status = normalize_file({**r["file"], "id": r["id"]}) if r.get("file") else None, r.get("status", 404)
        if row and not row["deleted"]:
            out[r["id"]] = row
            continue
        passing = not isinstance(status, int) or status in (401, 408, 429) or status >= 500
        status = status if passing else 404 if status in GONE else 403
        out[r["id"]] = {"id": r["id"], "ok": False, "http_status": status, "error": f"HTTP {status}"}
    return out


def why_not(error: str) -> str:
    """Why a file did not come, as a code."""
    said = {"No space left": "no_space", "File too large": "too_large", "HTTP 403": "refused", "HTTP 404": "not_held",
            "size mismatch": "changed_while_read", "no url": "not_served"}  # fmt: skip
    return next((code for words, code in said.items() if words in error), "not_downloaded")
