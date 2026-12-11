"""File the revision as NEW VERSIONS of the filed files, in place, by id.

The order and the guards are the 04:53 hand filing of 2026-11-04, as code:

1. the brief first, then the attorney notes, and the notes only once the
   brief's new version reads back as ours: the notes describe this revision,
   so a brief held or refused (the firm changed it, it would not read back)
   leaves the filed notes describing the brief that is still filed;
2. COMPARE AND STOP: before each upload the file's current bytes must still be
   the bytes the revision read (``base_sha256``), and its version id is read
   just before the upload and handed to it (``expected_version``): a file the
   firm changed while the revision ran is never written over (held: a person
   decides);
3. every upload's intent is written before it is sent, so a resume after a
   crash never versions a file twice: a file already carrying our bytes is
   done, and one still at the version read before is sent again;
4. the read-back: the file downloaded by id, its sha256 ours, its version id
   moved. Only then is the next file sent, and only all of them is delivered.

THE FILE IS ITS ID, WHEREVER THE FIRM KEPT IT (2026-12-02). Staff move filed
responses into another folder and rename them; revisions were held for it
("moved, renamed or deleted") though the file, by id and by bytes, was the one
the revision read. A file still there (not deleted) and still of the planned
extension takes its new version where it now is, under its current name: the
folder and name read just before the send are what the connector's
compare-and-stop is handed, so a move during the send still stops it. Only a
deleted file, or one whose extension changed, is held.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable

from records_contract import file_marks

from ...filing import full_name, marked, ready_file
from ...proof.readback import READBACK_PAUSE_SECONDS, remote_sha
from ..outcome import DraftingFailed, DraftingHold
from ..paper import fingerprint

ORDER = ("draft", "attorney_notes")
#: The proven method's read-back: 16 polls (a stated override of the shared
#: ``READBACK_TRIES``; both new versions landed in one wait), at the shared pause.
TRIES = 16
PAUSE_SECONDS = READBACK_PAUSE_SECONDS
SHORT = "stage_unfinished: file: a new version did not read back as ours after its retries"


def _ready(p: dict[str, Any], log: Callable[[str], None]) -> dict[str, Any]:
    """The plan entry with its file made ready (``filing.ready_file``: no mark of ours code can fix) and its
    hash taken from those bytes. A mark code cannot scrub stops it before anything is written over. The same
    every attempt, so a resume compares the same hash."""
    blob = ready_file(Path(p["local_path"]))
    if marked([{"name": p["name"], "local_path": p["local_path"]}], log):
        raise DraftingFailed(
            f"{file_marks.CODE}: the new version of the {p['role']} carries a mark of ours; nothing was written over"
        )
    return {**p, "sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob)}


def _order(p: dict[str, Any]) -> int:
    return ORDER.index(p["role"]) if p["role"] in ORDER else len(ORDER)


def _meta(seat: Any, matter_id: str, file_id: str) -> dict[str, Any]:
    m = seat.file_meta(matter_id, file_id)
    return m if isinstance(m, dict) else {}


def _ext(name: str) -> str:
    return Path(str(name)).suffix.casefold()


def where(m: dict[str, Any]) -> tuple[str, str]:
    """The file's folder id and full name as the vendor reads them now."""
    return str((m.get("folder") or {}).get("id") or ""), f"{m.get('name') or ''}{m.get('fileExtension') or ''}"


def _shown(m: dict[str, Any]) -> tuple[str, str]:
    """Its folder and name as a person reads them: a name that already ends in
    its extension is that name (``filing.full_name``), never a rename."""
    return where(m)[0], full_name({"name": m.get("name"), "ext": m.get("fileExtension")})


def _same_file(m: dict[str, Any], p: dict[str, Any]) -> bool:
    """Still this file: not deleted, and still of the planned extension. Its
    folder and name may be the firm's since (moved, renamed)."""
    name = where(m)[1]
    return m.get("isDeleted") is False and bool(name) and _ext(name) == _ext(p["name"])


def _send(seat: Any, matter_id: str, p: dict[str, Any], meta: dict[str, Any], vid: str) -> None:
    blob = Path(p["local_path"]).read_bytes()
    folder, name = where(meta)
    try:
        seat.add_file_version(
            matter_id, str(p["file_id"]), blob, expected_version=vid, expected_folder=folder, expected_name=name
        )
    except Exception as exc:  # noqa: BLE001 - which of the two it is decides hold or failure
        if "nothing sent" in str(exc):
            raise DraftingHold(
                f"filing_refused: the filed {p['role']} changed just before its new version was sent; nothing was "
                "written over"
            ) from None
        raise DraftingFailed(
            f"stage_unfinished: file: the new version of the {p['role']} was not accepted ({type(exc).__name__})"
        ) from None


def _units(path: Path) -> dict[str, str] | None:
    """Each unit's fingerprint as filed, so a later change can tell which units
    staff edited; None when it cannot be taken. Never raises: the version is
    already filed and read back, and an error here would leave it unproven and
    stick every resume on the same error."""
    try:
        return fingerprint.of_file(path)
    except Exception:  # noqa: BLE001 - a fingerprint is a hint for a later change; a filed, proven version never waits on it
        return None


def file_versions(
    seat: Any,
    matter_id: str,
    plan: list[dict[str, Any]],
    data: Path,
    log: Callable[[str], None],
    *,
    folder_id: str,
    tries: int = TRIES,
    pause: float = PAUSE_SECONDS,
) -> list[dict[str, Any]]:
    """``plan``: per role {role, file_id, name (as filed, with extension),
    base_sha256, base_version, local_path, sha256, bytes}, and ``key`` when
    several entries share a role (a set revision's drafts). Returns the proof
    files [{name, file_id, size, sha256, version_id}]."""
    state_p = data / "versions.json"
    state: dict[str, Any] = json.loads(state_p.read_text(encoding="utf-8")) if state_p.is_file() else {}

    def save() -> None:
        tmp = data / ".versions.json.tmp"
        tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
        tmp.replace(state_p)

    scratch = data / "readback"
    proven: list[dict[str, Any]] = []
    for p in [_ready(x, log) for x in sorted(plan, key=_order)]:  # every file ready, or none sent
        # A set revision files several drafts: each is its own entry, by ``key``.
        rec = state.setdefault(str(p.get("key") or p["role"]), {})
        fid = str(p["file_id"])
        meta = _meta(seat, matter_id, fid)
        vid = str(meta.get("versionId") or "")
        cur = remote_sha(seat, matter_id, fid, scratch)
        if cur is None or not vid:  # nothing minted or no version read: a lag, never "changed"
            raise DraftingFailed(SHORT)
        if cur != p["sha256"]:
            if rec.get("sent") and vid != rec.get("version_before"):
                raise DraftingHold(
                    f"filing_refused: the filed {p['role']} moved to a version that is not this revision; "
                    "nothing more was written"
                )
            if not rec.get("sent") and (vid != p["base_version"] or cur != p["base_sha256"]):
                raise DraftingHold(
                    f"filing_refused: the filed {p['role']} changed after the revision read it; nothing was "
                    "written over"
                )
            if not _same_file(meta, p):
                raise DraftingHold(
                    f"filing_refused: the filed {p['role']} was deleted or is no longer a {_ext(p['name'])} file; "
                    "nothing was written"
                )
            rec.update(version_before=vid, sent=True, at=time.strftime("%Y-%m-%dT%H:%M:%S"))
            save()  # the intent, before the send: a resume never sends twice
            _send(seat, matter_id, p, meta, vid)
            if (now := _shown(meta)) != (folder_id, p["name"]):
                log(f"  the {p['role']} is now {now[1]!r} in folder {now[0]}: its version filed there")
            log(f"  sent a new version of the {p['role']}")
        before = rec.get("version_before")
        for attempt in range(tries):
            meta = _meta(seat, matter_id, fid)
            moved = not before or str(meta.get("versionId") or "") != before
            if moved and str(meta.get("sizeBytes") or "") == str(p["bytes"]):
                break
            if attempt + 1 < tries:
                time.sleep(pause)
        else:
            raise DraftingFailed(SHORT)
        if remote_sha(seat, matter_id, fid, scratch) != p["sha256"] or not _same_file(meta, p):
            raise DraftingFailed(f"readback_mismatch: {p['role']}: the new version's bytes by id are not ours")
        version_after = str(meta.get("versionId") or "")
        rec.update(proven=True, version_after=version_after, units=_units(Path(p["local_path"])))
        save()
        proven.append(
            {
                "name": p["name"],
                "file_id": fid,
                "size": int(p["bytes"]),
                "sha256": p["sha256"],
                "version_id": version_after,
            }
        )
        log(f"  read back the {p['role']} by id: sha256 ours, version moved")
    return proven
