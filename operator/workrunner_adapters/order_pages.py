"""The request planner's two economies on the workspace (PR #4611, design D): the saved emails that may show a
dismissal, found at $0, and a scanned page read from every store that already holds it before anyone pays.

* ``email_hits`` (the doorway's read ``{matter, records: [names]}``): every saved email the job laid out (a
  .msg or .eml), read as text (doc_pages ``email_text``), is a hit when it holds a dismissal word (dismiss,
  dismissal, dismissed) and a word of one of the other side's party records the kind passes. The hits, newest
  first by the email's own date, are opened beside the planner's pick (packs/law_ca/work_order/papers.py
  ``chosen``, outside the cap). An email no reader opens is counted (``unread``), never a hold. A dismissal
  signed and not yet filed is known only from one: the pick no longer has to guess which email, by its name.
* ``Chained``: page stores asked in turn for a scanned page's reading (doc_pages ``transcribed``): the seat's
  own (seat_order ``SeatPageStore``), then the workspace's (``workspace_store``, the chronology's store,
  chron_page_store ``STORE_DIR``, a gone-means-gone layer), each asked only for the pages the ones before it did
  not hold. Read only, nothing paid.
"""

from __future__ import annotations

import email.utils
import hashlib
import json
import re
from collections.abc import Callable, Iterable
from datetime import UTC
from pathlib import Path
from typing import Any

from records_contract import file_marks

from workrunner_adapters import doc_pages

TARGET = "email_hits"
_DISMISS = re.compile(r"(?<![a-z])dismiss(?:al|als|ed|es|ing)?(?![a-z])")
_FILLER = frozenset("the of a an and inc llc l c corp corporation co company ltd lp llp pc".split())
_DATE = re.compile(r"^Date:\s*(.+)$", re.M)


def _words(names: Iterable[Any]) -> set[str]:
    return {w for n in names for w in re.findall(r"[a-z0-9]+", str(n).lower()) if w not in _FILLER and len(w) > 2}


def _when(text: str, path: Path) -> float:
    m = _DATE.search(text)
    if m:
        try:
            got = email.utils.parsedate_to_datetime(m.group(1).strip())
            return (got if got.tzinfo else got.replace(tzinfo=UTC)).timestamp()
        except (TypeError, ValueError, IndexError):
            pass
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def scan(files: Iterable[tuple[str, Path]], records: Iterable[Any], read: Callable[[Path], str] | None = None) -> dict[str, Any]:  # fmt: skip
    """``{"hits": [ids newest first], "scanned": n, "unread": n}`` over ``files`` (id, path): each saved email
    holding a dismissal word and a word of ``records`` (the other side's party names). ``read``: an email's text
    (doc_pages ``email_text``); one that raises is unread."""
    reader = read or doc_pages.email_text
    words = _words(records)
    found: list[tuple[float, str]] = []
    scanned = unread = 0
    for fid, path in files:
        if Path(path).suffix.lower() not in doc_pages.EMAILS:
            continue
        scanned += 1
        try:
            text = reader(Path(path))
        except Exception:  # noqa: BLE001 - any reader failure is an unread email, counted and never a hold
            unread += 1
            continue
        low = text.lower()
        if words and _DISMISS.search(low) and set(re.findall(r"[a-z0-9]+", low)) & words:
            found.append((_when(text, Path(path)), fid))
    found.sort(key=lambda x: x[0], reverse=True)
    return {"hits": [fid for _, fid in found], "scanned": scanned, "unread": unread}


def laid_files(folders: dict[str, Path]) -> list[tuple[str, Path]]:
    """Each file a seat job laid out, by its listing id (file_marks ``write_layout``)."""
    root = folders.get("matter_files")
    if root is None:
        return []
    try:
        rows = json.loads(file_marks.layout_record(root).read_text(encoding="utf-8"))["laid"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [
        (str(r["id"]), Path(root) / str(r["name"])) for r in rows if isinstance(r, dict) and "id" in r and "name" in r
    ]


def serve(query: dict[str, Any], files: list[tuple[str, Path]]) -> dict[str, Any]:
    """The ``email_hits`` read over ``files``, for the other-side names ``query["records"]``."""
    records = query.get("records") or []
    return scan(files, records if isinstance(records, list) else [])


class Chained:
    """Page stores asked in turn (module doc): ``readings`` and ``any_reading`` as doc_pages ``transcribed``
    reads a store."""

    def __init__(self, *stores: Any) -> None:
        self.stores = [s for s in stores if s is not None and getattr(s, "on", False)]
        self.on = bool(self.stores)

    def readings(self, sha: str, pages: list[int]) -> dict[int, str]:
        out: dict[int, str] = {}
        for store in self.stores:
            left = [int(p) for p in pages if int(p) not in out]
            if not left:
                break
            many = getattr(store, "readings", None)
            got = many(sha, left) if many is not None else {n: store.any_reading(sha, n) for n in left}
            out |= {int(n): str(t) for n, t in got.items() if isinstance(t, str) and t.strip()}
        return out

    def any_reading(self, sha: str, page: int) -> str | None:
        return self.readings(sha, [page]).get(int(page))


def workspace_store(root: Path | None = None) -> Any:
    """The workspace's page store (chron_page_store ``STORE_DIR``), read only; None when it is not here."""
    from workrunner_adapters import chron_page_store

    where = root or chron_page_store.STORE_DIR
    if not Path(where).is_dir():
        return None
    return chron_page_store.open_store(where, read_only=True)


def chained(first: Any, root: Path | None = None) -> Chained:
    """``first`` (the seat's store, or a saved copy of it), then the workspace's."""
    return Chained(first, workspace_store(root))


#: The doorway's read that keeps the planner's paid page readings (packs/law_ca/work_order/page_read.py).
KEEP = "keep_pages"
_METHOD = frozenset("0123456789abcdef")


def keep(
    query: dict[str, Any],
    files: dict[str, Path],
    matter_id: str,
    root: Path | None = None,
    forget: Any = None,
) -> dict[str, Any]:
    """Keep each reading ``{"file", "page", "text"}`` of ``query["readings"]`` in the workspace's page store
    (``workspace_store``'s folder, written), under ``matter_id``, as the store keeps a finished reading, so the
    draft's own file text and every later job read it for nothing. ``files``: each file id -> its path, whose
    bytes key the reading. ``forget(path)``: drops the job's kept text of that file (doc_pages ``forget``), so
    its next read takes the reading. No store folder here, or no matter: nothing kept. ``{"kept": n}``."""
    from workrunner_adapters import chron_page_store

    where = Path(root or chron_page_store.STORE_DIR)
    method = str(query.get("method") or "")
    readings = query.get("readings")
    if not where.is_dir() or not matter_id or len(method) != 12 or not set(method) <= _METHOD:
        return {"kept": 0}
    store = chron_page_store.open_store(where)
    if store is None or not isinstance(readings, list):
        return {"kept": 0}
    kept, touched = 0, set()
    for r in readings:
        path = files.get(str(r.get("file"))) if isinstance(r, dict) else None
        if path is None or not isinstance(r.get("text"), str) or type(r.get("page")) is not int:
            continue
        sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        raw = chron_page_store.raw(str(r["text"]))
        if store.put(sha, int(r["page"]), method, raw, matter_id, stop_reason="end_turn"):
            kept += 1
            touched.add(Path(path))
    store.flush()
    for path in touched:
        if forget is not None:
            forget(path)
    return {"kept": kept}


__all__ = ["KEEP", "TARGET", "Chained", "chained", "keep", "laid_files", "scan", "serve", "workspace_store"]
