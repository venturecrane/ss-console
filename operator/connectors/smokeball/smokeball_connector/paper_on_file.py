"""Is this exact paper already on this matter? One home for that question.

WHY (2026-12-29). A colleague emailed a batch of receipts. Nothing in the filing
tool looked at what the matter already held, so the same receipt was filed as
many times as it was asked for: twice in one email, and again whenever a turn
was run a second time.

THE COMPARISON IS THE BYTES, never the name: the matter's own listing gives the
files of the same size, and only those are downloaded and hashed. A renamed copy
is the same paper; two receipts that happen to be one size are not. A listed
file with no recorded size is opened only when it carries the same name, so one
filing can never download a whole matter.

ONE MATTER ONLY. The same paper may rightly be on two matters (one bill, two
claimants), so nothing here looks at, or remembers across, another matter.

"COULD NOT LOOK" STILL FILES. When the listing or a same-size file cannot be
read, the paper is filed as it always was and ``duplicateCheck`` on the result
says the look was not finished. A second copy is visible and can be removed; a
paper refused because a read failed is one the firm believes it has.

THE INDEX LAGS AN UPLOAD, so the listing alone would miss a paper this process
filed a moment ago. The ids this process filed are remembered per matter and
hash, and read by id beside the listing. A restart forgets them; by then the
listing has them. A remembered file that was deleted since does not count.

ANOTHER FOLDER. When the paper is on the matter in a folder other than the one
asked for, nothing is uploaded and nothing is moved: a second copy is what the
firm does not want, and where a document already sits is a person's choice. The
answer says where it is and that this is not the folder asked for, so whoever
asked can have it moved (``move_files_to_folder``).
"""

from __future__ import annotations

import hashlib
import threading
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from .library import _entry_folder_id, _listing, _walk_folder_paths, list_matter_files, name_matches
from .readback import _live, _size, file_and_prove

ALREADY_ON_FILE = "already_on_file"

_FILED: dict[tuple[str, str], str] = {}
#: One filing at a time per matter and paper: the tools run on worker threads,
#: and two calls for one paper would each look before the other had filed.
_LOCKS: defaultdict[tuple[str, str], threading.Lock] = defaultdict(threading.Lock)
_GUARD = threading.Lock()


def sha(blob: bytes) -> str:
    return hashlib.sha256(bytes(blob)).hexdigest()


def full_name(meta: dict[str, Any]) -> str:
    """The name as the firm sees it: Smokeball keeps the extension apart
    (``library.name_matches``)."""
    return f"{meta.get('name') or ''}{meta.get('fileExtension') or ''}"


@dataclass(frozen=True)
class Look:
    """What the look found: the file already there, or why it could not finish."""

    found: dict[str, Any] | None = None
    unfinished: str = ""

    def noted(self, result: dict[str, Any]) -> dict[str, Any]:
        """A filing's result, saying so when the look was not finished."""
        return {**result, "duplicateCheck": self.unfinished} if self.unfinished else result


def _file_id(row: dict[str, Any]) -> str:
    return str(row.get("id") or row.get("fileId") or "")


def _could_be(row: Any, size: int, file_name: str) -> bool:
    if not _live(row) or not _file_id(row):
        return False
    listed = _size(row)
    return name_matches(row, file_name) if listed is None else listed == size


def _remembered(client: Any, matter_id: str, key: tuple[str, str]) -> list[dict[str, Any]]:
    """The file this process filed for this paper, read again by id."""
    file_id = _FILED.get(key)
    if not file_id:
        return []
    try:
        row = client.get(f"/matters/{matter_id}/documents/files/{file_id}")
    except Exception:  # noqa: BLE001 - gone or unreadable: the listing below decides
        return []
    return [{**row, "id": file_id}] if isinstance(row, dict) else []


def look(client: Any, matter_id: str, data: bytes, file_name: str, folder_id: str | None = None) -> Look:
    """The file on this matter holding exactly these bytes, one in ``folder_id``
    first, or nothing."""
    if not data:
        return Look()
    want, unfinished = sha(data), ""
    rows = _remembered(client, matter_id, (matter_id, want))
    try:
        rows += list_matter_files(client, matter_id)
    except Exception:  # noqa: BLE001 - a look that failed never stops a filing; see the module docstring
        unfinished = "the matter's files could not be listed, so a copy already on it could not be ruled out"
    unique = {_file_id(row): row for row in rows if _could_be(row, len(data), file_name)}
    for row in sorted(unique.values(), key=lambda r: bool(folder_id) and _entry_folder_id(r) != folder_id):
        try:
            same = sha(client.download_file(matter_id, _file_id(row))[1]) == want
        except Exception:  # noqa: BLE001 - as above
            unfinished = f"{full_name(row)!r} is on the matter at the same size and could not be opened to compare"
            continue
        if same:
            return Look(found=row)
    return Look(unfinished=unfinished)


def remember(matter_id: str, data: bytes, file_id: Any) -> None:
    if file_id:
        _FILED[(matter_id, sha(data))] = str(file_id)


def _folder_names(client: Any, matter_id: str) -> dict[str, str]:
    try:
        tree = _listing(client.get(f"/matters/{matter_id}/documents/folders", Limit=500, Offset=0))
    except Exception:  # noqa: BLE001 - the paper is found either way; only the folder's name is missing
        return {}
    return {str(node.get("id")): " / ".join(path) for node, path in _walk_folder_paths(tree)}


def answer(client: Any, matter_id: str, row: dict[str, Any], folder_id: str | None = None) -> dict[str, Any]:
    """The result for a paper already there: which file, which folder, and that
    nothing was uploaded."""
    here = _entry_folder_id(row)
    names = _folder_names(client, matter_id) if here or folder_id else {}

    def called(fid: str) -> str:
        return f"the folder {names[fid]!r}" if fid in names else "a folder whose name could not be read"

    place = called(here) if here else "the matter's main documents list, in no folder"
    message = f"This paper is already on the matter as {full_name(row)!r}, in {place}. Nothing was uploaded."
    out: dict[str, Any] = {
        "status": ALREADY_ON_FILE,
        "uploaded": False,
        "matterId": matter_id,
        "fileId": _file_id(row),
        "fileName": full_name(row),
        "folder": {"id": here, "name": names.get(here)} if here else None,
    }
    if folder_id:
        out["inFolderAsked"] = here == folder_id
        if here != folder_id:
            message += f" It is not in {called(folder_id)}, which was asked for, and it was not moved."
    return {**out, "message": message}


def file_once(
    client: Any, matter_id: str, file_name: str, data: bytes, *, folder_id: str | None = None
) -> dict[str, Any]:
    """``readback.file_and_prove``, unless this matter already holds this paper."""
    key = (matter_id, sha(data))
    with _GUARD:
        lock = _LOCKS[key]
    with lock:
        looked = look(client, matter_id, data, file_name, folder_id)
        if looked.found:
            return answer(client, matter_id, looked.found, folder_id)
        out = file_and_prove(client, matter_id, file_name, data, folder_id=folder_id)
        remember(matter_id, data, out.get("fileId"))
        return looked.noted(out)


def forget() -> None:
    """Drop what this process filed, as a restart does. For tests."""
    _FILED.clear()


__all__ = ["ALREADY_ON_FILE", "Look", "answer", "file_once", "forget", "full_name", "look", "remember", "sha"]
