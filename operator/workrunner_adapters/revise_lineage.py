"""A delivered document as the firm has it now, when its file id no longer is (2026-12-14).

A revision reads each delivered document by its file id (seat_revise.py: A DOCUMENT IS ITS FILE ID). The
firm does not always keep that file: it may delete ours after it is filed and save its own edited copy as a
NEW file beside it, under our name with something added ("<our name> - <their words>"), or keep ours and
save its newer copy beside it. Read by id alone, the first ends ``revise_delivered_file_missing`` and the
second revises a copy the firm has moved on from.

So each delivered file's FIRM COPY is found by lineage, with no list of words a firm might add:

- in the same matter folder as our file;
- of the same kind of file (its extension), so a new version of it can be filed;
- whose name, cased and punctuated alike (``normal``), holds our file's name as whole words (it starts with
  it, or contains it);
- made after our file was last written (its delivery, or the delivery's job when our file is not listed);
- and not made by the Operator: never a file any delivery of this revision names, and never one any
  Operator delivery proved it filed (the seat's ``DELIVERY_PROVEN`` rows, read by id only).

Exactly one such copy of a file that is gone is the document the revision revises: it is read, and the new
version is filed onto THAT file's id. None ends ``delivered_file_missing`` as before, and several end
``firm_copy_ambiguous``: both before any paid work, and the hand-over takes either. A delivered file still
there is revised as it is, unless exactly one newer firm copy sits beside it: then that copy is, and the
revision says so in its note (``current`` carries ``why``: ``replaced`` or ``newer_copy``).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

MISSING = "delivered_file_missing"
AMBIGUOUS = "firm_copy_ambiguous"
#: Copies were found and who made them could not be read: never guessed to be the firm's.
UNREAD = "firm_copy_author_unread"
REPLACED, NEWER = "replaced", "newer_copy"


def normal(name: str) -> str:
    """A file name's stem, cased and punctuated alike: words of letters and digits, one space apart."""
    return " ".join(re.sub(r"[\W_]+", " ", Path(str(name)).stem.casefold()).split())


def descends(ours: str, theirs: str) -> bool:
    """Whether ``theirs`` carries ``ours`` as whole words: "<ours> - edited", "edited <ours>", "<ours>"."""
    o, t = normal(ours), normal(theirs)
    return bool(o) and f" {o} " in f" {t} "


def stamp(value: Any) -> float | None:
    """An ISO time as seconds; None when it is not one."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def ulid_s(job_id: str) -> float | None:
    """A job id's own time (its ULID), in seconds; None when it is not a ULID."""
    from jobs.drafting.set_package import ulid_ms  # pyright: ignore[reportMissingImports] - the jobs runner

    ms = ulid_ms(str(job_id or ""))
    return ms / 1000 if ms is not None else None


def _full_name(row: dict[str, Any]) -> str:
    name, ext = str(row.get("name") or ""), str(row.get("ext") or "").lstrip(".")
    return f"{name}.{ext}" if ext and not name.casefold().endswith("." + ext.casefold()) else name


def _ext(name: str) -> str:
    return Path(name).suffix.casefold()


def _since(row: dict[str, Any] | None, delivery: str) -> float | None:
    """When our file was last written: its own times when it is listed, else its delivery job's time."""
    times = [stamp(row.get(k)) for k in ("created", "modified")] if row else []
    times.append(ulid_s(delivery) if delivery else None)
    known = [t for t in times if t is not None]
    return max(known) if known else None


def copies_of(fid: str, ours: dict[str, Any], listing: list[dict[str, Any]], named: set[str]) -> list[dict[str, Any]]:
    """The listed files that descend from delivered file ``fid`` (the module's rules but the Operator's)."""
    by_id = {str(r.get("id")): r for r in listing}
    row = by_id.get(fid)
    folder = str((row or {}).get("folderId") or ours.get("folder_id") or "")
    since = _since(row, str(ours.get("delivery") or ""))
    if not folder or since is None:
        return []  # where or when our file was is not known: no copy is ever guessed
    names = {str(ours.get("name") or "")} | ({_full_name(row)} if row else set())
    out = []
    for r in listing:
        rid, name, made = str(r.get("id")), _full_name(r), stamp(r.get("created"))
        if r.get("deleted") or rid == fid or rid in named or str(r.get("folderId") or "") != folder:
            continue
        if made is None or made <= since or not any(_ext(n) == _ext(name) and descends(n, name) for n in names if n):
            continue
        out.append({"file_id": rid, "name": name})
    return out


def resolve(
    lineage: dict[str, Any], listing: list[dict[str, Any]], operator_made: Callable[[set[str]], set[str] | None]
) -> dict[str, Any]:
    """``{"current": {delivered id: {"file_id", "name", "why"}}}`` for each delivered file whose firm copy is
    the document now, or ``{"error": code}``. ``lineage``: ``{"files": {id: {"name", "folder_id",
    "delivery"}}, "named": [every id the revise block names]}``. ``operator_made``: of the given ids, those
    an Operator delivery filed; None when that could not be read."""
    files: dict[str, dict[str, Any]] = dict(lineage.get("files") or {})
    named = {str(i) for i in lineage.get("named") or []} | set(files)
    live = {str(r.get("id")) for r in listing if not r.get("deleted")}
    found = {fid: copies_of(fid, ours, listing, named) for fid, ours in files.items()}
    asked = {c["file_id"] for cs in found.values() for c in cs}
    ours_too: set[str] = set()
    if asked:
        got = operator_made(asked)
        if got is None:
            return {"error": UNREAD}
        ours_too = set(got)
    current: dict[str, dict[str, str]] = {}
    for fid, cs in found.items():
        firm = [c for c in cs if c["file_id"] not in ours_too]
        if fid in live:
            if len(firm) == 1:
                current[fid] = {**firm[0], "why": NEWER}
            continue
        if not firm:
            return {"error": MISSING}
        if len(firm) > 1:
            return {"error": AMBIGUOUS}
        current[fid] = {**firm[0], "why": REPLACED}
    if len({c["file_id"] for c in current.values()}) != len(current):
        return {"error": AMBIGUOUS}  # one firm copy cannot stand for two delivered documents
    return {"current": current}


#: The seat's audit rows that say the Operator filed a file (workspace_broker/delivery_proof.py
#: ``PROVEN_TYPE``), read by id only: of the ids handed in, those any delivery proved. Read only.
OPERATOR_FILED_SCRIPT = r"""
import json, sqlite3, sys
paths, ids = json.loads(sys.argv[1]), set(json.loads(sys.argv[2]))
hit, read = set(), False
for path in paths:
    try:
        conn = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type = 'DELIVERY_PROVEN'").fetchall()
    except sqlite3.Error:
        continue
    read = True
    for (meta,) in rows:
        try:
            files = (json.loads(meta or "{}") or {}).get("files") or []
        except ValueError:
            continue
        hit |= {str(f.get("file_id")) for f in files if isinstance(f, dict)} & ids
print("@@SEAT@@" + json.dumps({"ok": True, "ids": sorted(hit)} if read else {"ok": False, "error": "no_ledger"}))
"""

__all__ = ["AMBIGUOUS", "MISSING", "NEWER", "OPERATOR_FILED_SCRIPT", "REPLACED", "UNREAD", "copies_of", "descends",
           "normal", "resolve"]  # fmt: skip
