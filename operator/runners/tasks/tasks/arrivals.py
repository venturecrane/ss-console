"""`arrivals`: which documents were saved to a matter since a kind of work last looked.

Kind-neutral new-document detection, shared by every runner kind of work that keeps a
standing view of open matters current (the litigation status list, the offer
watcher). $0, read-only against Smokeball.

* ``open_matters`` lists the firm's open matters (leads excluded), paged with
  Offset until a short page. A listing that does not parse raises rather than
  passing a partial list for a whole one.
* ``list_files`` is the seat's full file listing for one matter.
* The cursor is a per-matter manifest ``{file_id: dateModified}``, stored under
  ``$TASKS_DATA_DIR/arrivals/<kind>/manifest/<matter_id>.json``. It is
  namespaced by kind of work: one kind's commit never moves another's.
* ``arrivals`` returns, per matter, the file rows that are new or whose
  ``dateModified`` moved since that kind's cursor, filtered by the kind's own
  predicate. A matter with no cursor returns every file passing the predicate:
  a kind of work seeds its cursor (``commit`` with the current listing) before its
  first scheduled run, or run one is the whole firm.
* ``commit`` advances the cursor. Call it only after the kind's delivery is
  read back, so a failed run sees the same arrivals again.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Iterable

import httpx
from . import seat_layout

PAGE = 500
MAX_ROWS = 50_000
LIST_PAUSE_SECONDS = 0.3
DATA_ENV = "TASKS_DATA_DIR"
DEFAULT_DATA_DIR = seat_layout.TASKS_DATA
_WORK_KIND = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
_MATTER = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class ArrivalsError(RuntimeError):
    pass


def _listing(payload: Any) -> list[Any] | None:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("value", "items", "results", "data"):
            if isinstance(payload.get(key), list):
                return payload[key]
    return None


def paged(get: Callable[..., Any], path: str, pause: float = LIST_PAUSE_SECONDS, **params: Any) -> list[Any]:
    rows: list[Any] = []
    offset = 0
    while True:
        page = _listing(get(path, Limit=PAGE, Offset=offset, **params))
        if page is None:
            raise ArrivalsError(f"{path}: the listing did not parse; no partial list is used")
        rows.extend(page)
        if len(page) < PAGE:
            return rows
        offset += PAGE
        if offset > MAX_ROWS:
            raise ArrivalsError(f"{path}: the listing did not end")
        if pause:
            time.sleep(pause)


def getter(seat: Any) -> Callable[..., Any]:
    client = getattr(seat, "client", None)
    if client is None or not hasattr(client, "get"):
        raise ArrivalsError("this seat backend cannot list matters; the task runs on the Machine")
    return client.get


#: Where a matter row names its Person Assisting. The firm's tenant carries
#: both a single ``personAssistingStaffId`` and a ``personAssistingStaffs``
#: list of ``{"id": ...}`` links on the /matters LIST row, and the two can
#: disagree (the list empty while the single id is set); all are read, the
#: same tolerant shape as the routing skills' staff pull.
ASSISTING_KEYS = ("personAssistingStaffIds", "personAssistingStaffId", "personAssistingStaffs")


def assisting_ids(row: dict[str, Any]) -> list[str]:
    """Every Person Assisting staff id on a matter row, lowercased, in order,
    once each: a string, a list of strings, or a list of ``{"id": ...}``."""
    return _ids_under(row, ASSISTING_KEYS)


#: The originating staff on a /matters LIST row: ``originatingStaffId`` and an
#: ``originatingStaffs`` list of links, read the same tolerant way as assisting.
ORIGINATING_KEYS = ("originatingStaffIds", "originatingStaffId", "originatingStaffs")
RESPONSIBLE, ASSISTING, ORIGINATING = "Responsible", "Assisting", "Originating"


def _ids_under(row: dict[str, Any], keys: Iterable[str]) -> list[str]:
    """Every staff id under ``keys``, lowercased, in order, once each."""
    out: list[str] = []
    for key in keys:
        raw = row.get(key)
        items = [raw] if isinstance(raw, (str, dict)) else raw if isinstance(raw, list) else []
        for item in items:
            sid = item.get("id") if isinstance(item, dict) else item
            if isinstance(sid, str) and sid.strip():
                out.append(sid.strip().lower())
    return list(dict.fromkeys(out))


def staff_roles(row: dict[str, Any]) -> dict[str, list[str]]:
    """``{staff id: [Responsible | Assisting | Originating, ...]}``: every staff
    role a matter row names (2026-10-24: one person's files are every matter
    that person holds ANY staff role on). There is no supervisor key on the row."""
    roles: dict[str, list[str]] = {}
    for label, keys in (
        (RESPONSIBLE, ("personResponsibleStaffId",)),
        (ASSISTING, ASSISTING_KEYS),
        (ORIGINATING, ORIGINATING_KEYS),
    ):
        for sid in _ids_under(row, keys):
            roles.setdefault(sid, []).append(label)
    return roles


#: A matter's Staff TAGS (2026-10-24). Smokeball tags staff on a matter apart
#: from its roles, and the tags are NOT on the /matters LIST row: only
#: ``GET /matters/{id}`` returns ``tags``, a list in which a ``type: "Staff"``
#: entry names a staff member (``{"id", "type", "staff": {"id", ...}}``) and a
#: ``type: "Custom"`` entry is a coloured label, ignored. One person's files
#: count every matter they are tagged on, so a people scope reads them.
#:
#: The reads are SEQUENTIAL, one at a time with a pause between, never a
#: thread pool: the Smokeball client has no lock around its token refresh, and
#: Smokeball can rotate the refresh token, so two threads refreshing at once
#: could leave the durable token file holding an invalidated token and take
#: the seat's Smokeball access down until the firm re-consents (ADR 0054).
#: About 576 reads run in about 5 minutes this way.
STAFF = "Staff"
TAG_ATTEMPTS = 4
TAG_BACKOFF_SECONDS = 2.0
TAG_PAUSE_SECONDS = 0.2


class StaffTagsError(ArrivalsError):
    """Some matter's tags could not be read after every retry."""


def tag_staff_ids(payload: Any) -> list[str] | None:
    """The staff ids a ``GET /matters/{id}`` payload tags, lowercased, in
    order, once each; None when the payload carries no ``tags`` list at all."""
    tags = payload.get("tags") if isinstance(payload, dict) else None
    if not isinstance(tags, list):
        return None
    out: list[str] = []
    for t in tags:
        if not isinstance(t, dict) or str(t.get("type") or "").lower() != "staff":
            continue
        staff = t.get("staff")
        sid = (staff.get("id") if isinstance(staff, dict) else None) or t.get("id")
        if isinstance(sid, str) and sid.strip():
            out.append(sid.strip().lower())
    return list(dict.fromkeys(out))


def _retryable(exc: BaseException) -> bool:
    """A rate limit, a server error or a dropped connection clears with time;
    any other 4xx does not."""
    code = getattr(exc, "status", None) or getattr(exc, "status_code", None) or 0
    if isinstance(code, int) and (code in (408, 429) or code >= 500):
        return True
    return isinstance(exc, (httpx.TransportError, ConnectionError, TimeoutError))


def _matter(get: Callable[..., Any], mid: str, attempts: int, backoff: float, sleep: Callable[[float], Any]) -> Any:
    for attempt in range(attempts):
        try:
            return get(f"/matters/{mid}")
        except Exception as exc:
            if attempt + 1 >= attempts or not _retryable(exc):
                raise
            sleep(backoff * (2**attempt))
    raise StaffTagsError(f"/matters/{mid}: no attempt was made")


def _not_found(exc: BaseException) -> bool:
    return (getattr(exc, "status", None) or getattr(exc, "status_code", None)) == 404


def staff_tags(
    get: Callable[..., Any],
    matter_ids: Iterable[str],
    attempts: int = TAG_ATTEMPTS,
    backoff: float | None = None,
    pause: float | None = None,
    sleep: Callable[[float], Any] = time.sleep,
) -> tuple[dict[str, list[str] | None], list[str]]:
    """(``{matter_id: [tagged staff ids] | None}``, matter ids answering 404)
    from ``GET /matters/{id}``, one at a time (see ``TAG_PAUSE_SECONDS``), each
    retried with backoff (``TAG_BACKOFF_SECONDS`` doubling) through 429s, 5xx
    and dropped connections. A 404 is a matter gone since the list was read,
    so it is no one's open file: counted, not raised. Any other matter still
    unread raises ``StaffTagsError`` once every other matter is read: a failed
    read never reads as no tags."""
    backoff = TAG_BACKOFF_SECONDS if backoff is None else backoff
    pause = TAG_PAUSE_SECONDS if pause is None else pause
    ids = list(dict.fromkeys(str(m) for m in matter_ids))
    out: dict[str, list[str] | None] = {}
    gone: list[str] = []
    failed: list[str] = []
    for i, mid in enumerate(ids):
        if i and pause:
            sleep(pause)
        try:
            out[mid] = tag_staff_ids(_matter(get, mid, attempts, backoff, sleep))
        except Exception as exc:  # noqa: BLE001 - counted; raised once the others are read
            if _not_found(exc):
                gone.append(mid)
            else:
                failed.append(type(exc).__name__)
    if failed:
        kinds = ", ".join(sorted(set(failed)))
        raise StaffTagsError(f"{len(failed)} of {len(ids)} matters' staff tags could not be read ({kinds})")
    return out, gone


def originating_listed(row: dict[str, Any]) -> bool:
    """True when the row carries an originating key at all (even empty): the
    list's shape still names who brought a matter in."""
    return any(k in row for k in ORIGINATING_KEYS)


def open_matters(seat: Any, statuses: Iterable[str]) -> list[dict[str, Any]]:
    get = getter(seat)
    out: dict[str, dict[str, Any]] = {}
    for status in statuses:
        for row in paged(get, "/matters", Status=status, IsLead=False):
            if not isinstance(row, dict) or not row.get("id") or row.get("isLead") is True:
                continue
            mid = str(row["id"])
            out[mid] = {
                "id": mid,
                "number": str(row.get("number") or ""),
                "title": str(row.get("title") or ""),
                "staff_id": str(row.get("personResponsibleStaffId") or "").lower(),
                "assisting_ids": assisting_ids(row),
                "roles": staff_roles(row),
                "originating_listed": originating_listed(row),
                "client_ids": [c for c in row.get("clientIds") or [] if isinstance(c, str)],
                "status": status,
            }
    return list(out.values())


def list_files(seat: Any, matter_id: str) -> list[dict[str, Any]]:
    return seat.list_files(matter_id)


def stamp(f: dict[str, Any]) -> str:
    return str(f.get("modified") or f.get("created") or "")


def manifest_of(files: list[dict[str, Any]]) -> dict[str, str]:
    return {str(f["id"]): stamp(f) for f in files if f.get("id") and not f.get("deleted")}


def work_kind_dir(work_kind: str, data: str | Path | None = None) -> Path:
    if not _WORK_KIND.match(work_kind):
        raise ArrivalsError(f"kind name {work_kind!r} is not a plain lowercase identifier")
    root = Path(data) if data else Path(os.environ.get(DATA_ENV) or DEFAULT_DATA_DIR)
    return root / "arrivals" / work_kind


def _path(work_kind: str, matter_id: str, data: str | Path | None) -> Path:
    if not _MATTER.match(matter_id):
        raise ArrivalsError(f"matter id {matter_id!r} is not a plain identifier")
    return work_kind_dir(work_kind, data) / "manifest" / f"{matter_id}.json"


def cursor(work_kind: str, matter_id: str, data: str | Path | None = None) -> dict[str, str] | None:
    """The kind's last committed manifest for the matter, or None if it has
    never committed one. A cursor that does not parse raises: reading it as
    empty would replay the whole matter as new."""
    path = _path(work_kind, matter_id, data)
    if not path.exists():
        return None
    try:
        v = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ArrivalsError(f"{path}: the cursor did not parse") from exc
    if not isinstance(v, dict):
        raise ArrivalsError(f"{path}: the cursor is not a manifest")
    return {str(k): str(x or "") for k, x in v.items()}


def new_since(files: list[dict[str, Any]], prior: dict[str, str] | None) -> list[dict[str, Any]]:
    """Rows new or modified since ``prior``; every live row when ``prior`` is None."""
    live = [f for f in files if f.get("id") and not f.get("deleted")]
    if prior is None:
        return live
    return [f for f in live if prior.get(str(f["id"])) != stamp(f)]


def arrivals(
    seat: Any,
    work_kind: str,
    matters: Iterable[dict[str, Any] | str],
    select: Callable[[dict[str, Any]], bool] | None = None,
    data: str | Path | None = None,
    listings: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """``{matter_id: [new or modified rows passing select]}``, matters with
    none omitted. ``listings`` (matter id -> file rows) reuses a listing the
    caller already holds instead of listing again."""
    out: dict[str, list[dict[str, Any]]] = {}
    for m in matters:
        mid = str(m["id"] if isinstance(m, dict) else m)
        files = listings[mid] if listings is not None and mid in listings else list_files(seat, mid)
        rows = [f for f in new_since(files, cursor(work_kind, mid, data)) if select is None or select(f)]
        if rows:
            out[mid] = rows
    return out


def commit(work_kind: str, matter_id: str, files: list[dict[str, Any]], data: str | Path | None = None) -> None:
    """Advance the kind's cursor to ``files`` (the full listing the delivery
    was built from). Atomic: a crash leaves the old cursor whole."""
    path = _path(work_kind, matter_id, data)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(manifest_of(files), indent=1), encoding="utf-8")
    tmp.replace(path)
