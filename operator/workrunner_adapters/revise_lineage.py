"""A delivered document as the firm has it now, when our file of it is gone (2026-12-14).

A revision reads each delivered document by its file id (seat_revise.py: A DOCUMENT IS ITS FILE ID). A firm
may delete the file we delivered and save its own edited copy as a NEW file beside it ("<our name> - <their
words>"). Read by id alone, that revision ends ``revise_delivered_file_missing``.

A DOCUMENT IS ITS CONTENT, NOT ITS NAME. Many different documents carry our name inside theirs: the same
responses for a second defendant, a signed copy, a cover letter about it, another party's brief. So a name
only narrows where to look, and the copy is the one whose WORDS are ours. In order:

- only a delivered file that is GONE (deleted, or no longer listed) is looked for. A file still there is
  revised as it is, whatever sits beside it: switching to another file while ours exists is where a wrong
  document would be revised;
- the name pre-filter (``candidates``): the same folder, the same kind of file, our file name inside its
  name as whole words after case and punctuation are evened out, CREATED after our delivery job (its own
  ULID time; never our file's modified time, which the firm's own edits move), not deleted, and never a
  file any delivery of the revision names;
- not made by us: never a file an Operator delivery proved it filed, nor one any write to the firm's
  Smokeball from the seat returned (``SMOKEBALL_WRITE`` result rows, whoever wrote it). When a delivery of
  the revision has a failed proof, what it filed is not fully known: the job is held, never guessed;
- the content (``same_document``): at least ``SHARE`` of our delivered document's paragraphs appear, word
  for word after spacing and case are evened out, in the copy.

Exactly one copy left is the document the revision revises: it is read, and the new version is filed onto
THAT file's id. None ends ``delivered_file_missing`` as before, several ``firm_copy_ambiguous``, and our own
words unreadable ``firm_copy_unread``: each before any paid work, and the hand-over takes each.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable
from datetime import datetime
from html import unescape
from pathlib import Path
from typing import Any

MISSING = "delivered_file_missing"
AMBIGUOUS = "firm_copy_ambiguous"
#: Who made a copy, or what our delivered document said, could not be read: never guessed.
UNREAD = "firm_copy_unread"
REPLACED = "replaced"
#: The share of our document's paragraphs a copy must hold to be our document. A firm's edit of a filed draft
#: rewrites a minority of its paragraphs (the tests' edited copy changes 3 of 10 and adds 2, 0.7); a different
#: document that shares our caption, definitions and boilerplate holds far fewer of our paragraphs word for
#: word (the tests' other documents share 2 to 4 of 10). 0.7 sits between them, on the side that holds.
SHARE = 0.7
#: A paragraph shorter than this, evened out, is a heading, a number or a blank line: never evidence.
MIN_CHARS = 25

_PARA = re.compile(r"<w:p[\s>].*?</w:p>|<w:p/>", re.S)
_RUN = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")


def normal(name: str) -> str:
    """A file name's stem, cased and punctuated alike: words of letters and digits, one space apart."""
    return " ".join(re.sub(r"[\W_]+", " ", Path(str(name)).stem.casefold()).split())


def descends(ours: str, theirs: str) -> bool:
    """Whether ``theirs`` carries ``ours`` as whole words: "<ours> - edited", "edited <ours>", "<ours>"."""
    o, t = normal(ours), normal(theirs)
    return bool(o) and f" {o} " in f" {t} "


def paragraphs(docx: bytes) -> set[str]:
    """A Word file's paragraphs long enough to tell documents apart, spacing and case evened out; empty for a
    file that is not a Word file."""
    try:
        with zipfile.ZipFile(io.BytesIO(docx)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError, OSError):
        return set()
    out = set()
    for p in _PARA.findall(xml):
        text = " ".join(unescape("".join(_RUN.findall(p))).casefold().split())
        if len(text) >= MIN_CHARS:
            out.add(text)
    return out


def same_document(ours: bytes, theirs: bytes) -> bool:
    """Whether ``theirs`` holds at least ``SHARE`` of our document's paragraphs (none: never the same)."""
    mine = paragraphs(ours)
    return bool(mine) and len(mine & paragraphs(theirs)) >= SHARE * len(mine)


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


def full_name(row: dict[str, Any]) -> str:
    name, ext = str(row.get("name") or ""), str(row.get("ext") or "").lstrip(".")
    return f"{name}.{ext}" if ext and not name.casefold().endswith("." + ext.casefold()) else name


def candidates(fid: str, ours: dict[str, Any], listing: list[dict[str, Any]], named: set[str]) -> list[dict[str, Any]]:
    """The listed files that may be the firm's copy of gone file ``fid``, by where, when and name only."""
    row = next((r for r in listing if str(r.get("id")) == fid), None)
    folder = str((row or {}).get("folderId") or ours.get("folder_id") or "")
    since = ulid_s(str(ours.get("delivery") or "")) if ours.get("delivery") else None
    if since is None and row is not None:
        since = stamp(row.get("created"))  # no delivery job named: our file's own creation, never its edits
    if not folder or since is None:
        return []  # where or when our file was is not known: no copy is ever guessed
    name = str(ours.get("name") or "")
    out = []
    for r in listing:
        rid, theirs, made = str(r.get("id")), full_name(r), stamp(r.get("created"))
        if r.get("deleted") or rid == fid or rid in named or str(r.get("folderId") or "") != folder:
            continue
        if made is None or made <= since or Path(name).suffix.casefold() != Path(theirs).suffix.casefold():
            continue
        if descends(name, theirs):
            out.append({"file_id": rid, "name": theirs})
    return out


def resolve(
    lineage: dict[str, Any],
    listing: list[dict[str, Any]],
    ours_made: Callable[[set[str], set[str]], set[str] | None],
    same: Callable[[str, list[str]], list[str] | None],
) -> dict[str, Any]:
    """``{"current": {delivered id: {"file_id", "name", "why"}}}`` for each gone delivered file whose firm
    copy is the document now, or ``{"error": code}``. ``lineage``: ``{"files": {id: {"name", "folder_id",
    "delivery", "sha256", "size"}}, "named": [every id the revise block names]}``. ``ours_made(ids, jobs)``:
    of ``ids``, those we wrote (None when that cannot be known, a delivery of ``jobs`` unproven).
    ``same(id, ids)``: of ``ids``, the files whose content is delivered file ``id``'s (None: ours unread)."""
    files: dict[str, dict[str, Any]] = dict(lineage.get("files") or {})
    named = {str(i) for i in lineage.get("named") or []} | set(files)
    live = {str(r.get("id")) for r in listing if not r.get("deleted")}
    found = {fid: candidates(fid, ours, listing, named) for fid, ours in files.items() if fid not in live}
    asked = {c["file_id"] for cs in found.values() for c in cs}
    mine: set[str] = set()
    if asked:
        jobs = {str(o.get("delivery")) for o in files.values() if o.get("delivery")}
        got = ours_made(asked, jobs)
        if got is None:
            return {"error": UNREAD}
        mine = set(got)
    current: dict[str, dict[str, str]] = {}
    for fid, cs in found.items():
        names = {c["file_id"]: c["name"] for c in cs if c["file_id"] not in mine}
        matched = same(fid, sorted(names)) if names else []
        if matched is None:
            return {"error": UNREAD}
        if not matched:
            return {"error": MISSING}
        if len(matched) > 1:
            return {"error": AMBIGUOUS}
        current[fid] = {"file_id": matched[0], "name": names[matched[0]], "why": REPLACED}
    if len({c["file_id"] for c in current.values()}) != len(current):
        return {"error": AMBIGUOUS}  # one firm copy cannot stand for two delivered documents
    return {"current": current}


#: The seat's audit rows that say we wrote a file, read by id only (read only): of the ids handed in, those an
#: Operator delivery proved it filed (workspace_broker/delivery_proof.py ``PROVEN_TYPE``) or any write to the
#: firm's Smokeball returned (write_record.py ``SMOKEBALL_WRITE`` result rows, whoever wrote). A delivery of the
#: jobs handed in with a failed proof (``DELIVERY_PROOF_FAILED``) answers ``unproven``: what it filed is not known.
OURS_SCRIPT = r"""
import json, sqlite3, sys
paths, ids, jobs = json.loads(sys.argv[1]), set(json.loads(sys.argv[2])), set(json.loads(sys.argv[3]))
hit, read, unproven = set(), False, False
for path in paths:
    try:
        conn = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        rows = conn.execute("SELECT action_type, metadata FROM audit_log WHERE action_type IN "
                            "('DELIVERY_PROVEN', 'SMOKEBALL_WRITE', 'DELIVERY_PROOF_FAILED')").fetchall()
    except sqlite3.Error:
        continue
    read = True
    for kind, meta in rows:
        try:
            m = json.loads(meta or "{}") or {}
        except ValueError:
            continue
        if kind == "DELIVERY_PROVEN":
            hit |= {str(f.get("file_id")) for f in m.get("files") or [] if isinstance(f, dict)} & ids
        elif kind == "SMOKEBALL_WRITE":
            if str(m.get("returned_id") or "") in ids:
                hit.add(str(m["returned_id"]))
        elif str(m.get("job_id") or "") in jobs:
            unproven = True
out = {"ok": True, "ids": sorted(hit), "unproven": unproven} if read else {"ok": False, "error": "no_ledger"}
print("@@SEAT@@" + json.dumps(out))
"""

__all__ = ["AMBIGUOUS", "MISSING", "OURS_SCRIPT", "REPLACED", "SHARE", "UNREAD", "candidates", "descends", "normal",
           "paragraphs", "resolve", "same_document"]  # fmt: skip
