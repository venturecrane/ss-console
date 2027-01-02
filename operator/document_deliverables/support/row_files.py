"""The files attached to a request's emails, fetched for the lead (``row_tools thread``), and the line shown for each
one that is not there. Reads only; names, sizes and codes are all it says."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from document_deliverables.seat.calls.seat_calls import SeatCall
from document_deliverables.support.tool_says import NOT_FETCHED_MARK

#: What the lead is told when the seat's mail answer lists no file of any message (a seat older than the list):
#: nothing on the request email or before the claim was fetched, so a file there is not silently missing.
OLD_SEAT_FILES = (
    "FILES BEFORE THE CLAIM NOT LISTED: this seat does not list the files of the request email and earlier mail,"
    " so none of them were fetched"
)


def fetch_files(seat: SeatCall, files: Path, messages: list[dict[str, Any]]) -> list[str]:
    """Every file attachment the seat lists on these messages, the request email and the mail before the claim
    included (``handover_mail``'s ``attachments``; a seat that lists none there lays out none, as before), each
    once by (message, attachment), fetched into ``files`` by the one file read (``answer_file``, which writes a
    file whole or not at all, so one there is fetched). A message given twice (before the claim and after it) is
    read from every copy, so a copy with no list never hides the files another lists. An inline picture is
    fetched like any other file and named with its size, marked so: whether it is a signature's logo or a photographed
    page is the lead's to say. The other lines the lead is shown for what is not there: a
    file not fetched, by name, size and code; an attachment that is not a file (a forwarded email, a cloud link),
    by name and kind; and a message no copy of which listed its files."""
    lines: list[str] = []
    for gid, copies in _by_message(messages).items():
        listed = [c for c in copies if isinstance(c.get("attachments"), list)]
        if not listed and any(c.get("attachments_unread") is True for c in copies):
            lines.append(f"FILES NOT LISTED {gid}")
        wanted = _files_of(listed)
        names = [_file_name(a) for a in wanted]
        for a, name in zip(wanted, names, strict=True):
            aid = str(a["attachment_id"])
            # Two files of one name in one message: each told apart by its own id, the same on every run.
            mark = f"{hashlib.sha256(aid.encode()).hexdigest()[:8]}-" if names.count(name) > 1 else ""
            dest = files / f"{gid[-12:]}-{mark}{name}"
            if not dest.exists():
                ask = {"graph_message_id": gid, "attachment_id": aid, "dest": str(dest)}
                if not (fetched := seat("answer_file", ask)).get("ok"):
                    code = fetched.get("error") or "refused"
                    lines.append(f"{NOT_FETCHED_MARK} {name} {a.get('size') or '-'} bytes {code}")
            if dest.exists() and _inline_picture(a):
                lines.append(f"FILE {dest.name} {a.get('size') or '-'} bytes inline picture")
        skipped = next((s for c in listed if (s := c.get("attachments_skipped"))), [])  # every copy names the same
        lines += [f"{NOT_FETCHED_MARK} {k.get('name') or '-'} - bytes {k.get('type') or '-'}" for k in skipped]
    return lines


def _by_message(messages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for m in messages:
        if gid := str(m.get("graph_message_id") or ""):
            out.setdefault(gid, []).append(m)
    return out


def _inline_picture(a: dict[str, Any]) -> bool:
    return a.get("inline") is True and str(a.get("content_type") or "").lower().startswith("image/")


def _file_name(a: dict[str, Any]) -> str:
    return Path(str(a.get("name") or a["attachment_id"])).name


def _files_of(listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One message's file attachments across its copies, once per attachment id."""
    seen: set[str] = set()
    out = []
    for c in listed:
        for a in c.get("attachments") or []:
            aid = str(a.get("attachment_id") or "")
            if aid and aid not in seen:
                seen.add(aid)
                out.append(a)
    return out


__all__ = ["OLD_SEAT_FILES", "fetch_files"]
