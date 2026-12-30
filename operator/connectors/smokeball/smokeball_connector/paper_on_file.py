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

THE LOOK IS SHORT. It runs before the upload, inside one 300 s tool call, and a
vendor asking for a 30 s pause on every page of a listing once used the whole
call up before anything was uploaded. So everything read here has
``LOOK_SECONDS``, a call waiting behind another call for the same paper has
``WAIT_SECONDS``, and a deadline the caller already set is never made longer.
Out of time is one more way of "could not look". The bound ends with the look:
the upload and its read-back keep their own time.

THE INDEX LAGS AN UPLOAD, so the listing alone would miss a paper this process
filed a moment ago. The ids this process filed are remembered per matter and
hash, and read by id beside the listing. A restart forgets them; by then the
listing has them. A remembered file that was deleted since does not count.

ANOTHER FOLDER. When the paper is on the matter in a folder other than the one
asked for, nothing is uploaded and nothing is moved: a second copy is what the
firm does not want, and where a document already sits is a person's choice. The
answer says where it is and that this is not the folder asked for, or not the
one the firm's settings name when nobody asked for one, so it can be moved
(``move_files_to_folder``).
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from . import draft_budget
from .library import _entry_folder_id, _listing, _walk_folder_paths, list_matter_files, name_matches
from .readback import _live, _size, file_and_prove

ALREADY_ON_FILE = "already_on_file"

#: The whole look: the listing, and opening the files that could be the paper.
LOOK_SECONDS = 20.0
#: Naming the folder of a paper already found.
NAME_SECONDS = 10.0
#: Waiting for another call that is filing this same paper: its look, its
#: upload and its read-back's pauses (``readback.WAITS``, 31 s) fit in it.
WAIT_SECONDS = 75.0

_FILED: dict[tuple[str, str], str] = {}
#: One filing at a time per matter and paper: the tools run on worker threads,
#: and two calls for one paper would each look before the other had filed.
_LOCKS: defaultdict[tuple[str, str], threading.Lock] = defaultdict(threading.Lock)
_GUARD = threading.Lock()


@contextmanager
def _within(seconds: float) -> Iterator[None]:
    """Every vendor call inside ends within ``seconds``, or sooner when the
    caller's own deadline is nearer."""
    left = draft_budget.remaining()
    token = draft_budget.set_deadline(time.monotonic() + (seconds if left is None else min(seconds, left)))
    try:
        yield
    finally:
        draft_budget.reset_deadline(token)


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
    with _within(LOOK_SECONDS):
        return _look(client, matter_id, data, file_name, folder_id)


def _look(client: Any, matter_id: str, data: bytes, file_name: str, folder_id: str | None) -> Look:
    want, unfinished = sha(data), ""
    rows = _remembered(client, matter_id, (matter_id, want))
    try:
        rows += list_matter_files(client, matter_id)
    except Exception:  # noqa: BLE001 - a look that failed never stops a filing; see the module docstring
        unfinished = "the matter's files could not be listed, so a copy already on it could not be ruled out"
    unique = {_file_id(row): row for row in rows if _could_be(row, len(data), file_name)}
    for row in sorted(unique.values(), key=lambda r: bool(folder_id) and _entry_folder_id(r) != folder_id):
        try:
            draft_budget.check("looking for a copy already on the matter")
            same = sha(client.download_file(matter_id, _file_id(row))[1]) == want
        except draft_budget.OutOfTime:
            return Look(
                unfinished="the files already on the matter could not all be compared in the time allowed, "
                "so a copy already on it could not be ruled out"
            )
        except Exception:  # noqa: BLE001 - one file that cannot be opened never stops the filing or the rest of the look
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
        with _within(NAME_SECONDS):
            tree = _listing(client.get(f"/matters/{matter_id}/documents/folders", Limit=500, Offset=0))
    except Exception:  # noqa: BLE001 - the paper is found either way; only the folder's name is missing
        return {}
    return {str(node.get("id")): " / ".join(path) for node, path in _walk_folder_paths(tree)}


def answer(
    client: Any, matter_id: str, row: dict[str, Any], folder_id: str | None = None, *, firm_folder: bool = False
) -> dict[str, Any]:
    """The result for a paper already there: which file, which folder, and that
    nothing was uploaded. ``firm_folder``: ``folder_id`` is the one the firm's
    settings name, so nobody asked for it and the answer does not say so."""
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
        out["inFirmFolder" if firm_folder else "inFolderAsked"] = here == folder_id
        if here != folder_id:
            whose = "where the firm's settings put such a paper" if firm_folder else "which was asked for"
            message += f" It is not in {called(folder_id)}, {whose}, and it was not moved."
    return {**out, "message": message}


def file_once(
    client: Any, matter_id: str, file_name: str, data: bytes, *, folder_id: str | None = None
) -> dict[str, Any]:
    """``readback.file_and_prove``, unless this matter already holds this paper.

    A call that waited ``WAIT_SECONDS`` behind another for the same paper looks
    and files without the lock and says so: the other may yet fail, and a paper
    nobody filed is worse than one filed twice."""
    key = (matter_id, sha(data))
    with _GUARD:
        lock = _LOCKS[key]
    left = draft_budget.remaining()
    held = lock.acquire(timeout=WAIT_SECONDS if left is None else max(0.0, min(WAIT_SECONDS, left)))
    try:
        looked = look(client, matter_id, data, file_name, folder_id)
        if not held and not looked.found:
            looked = Look(unfinished="another call was still filing this same paper, so it may now be on it twice")
        if looked.found:
            return answer(client, matter_id, looked.found, folder_id)
        out = file_and_prove(client, matter_id, file_name, data, folder_id=folder_id)
        remember(matter_id, data, out.get("fileId"))
        return looked.noted(out)
    finally:
        if held:
            lock.release()


def forget() -> None:
    """Drop what this process filed, as a restart does. For tests."""
    _FILED.clear()


__all__ = ["ALREADY_ON_FILE", "Look", "answer", "file_once", "forget", "full_name", "look", "remember", "sha"]
