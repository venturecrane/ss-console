"""The files attached to a request's emails, fetched for the lead (``row_tools thread``), and the line shown for each
one that is not there. Reads only; names, sizes and codes are all it says."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_calls import SeatCall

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
    read from every copy, so a copy with no list never hides the files another lists. A small inline image (a
    signature's logo, :data:`LOGO_MAX`) is not fetched, and is named on its message's one line; an inline image
    that is larger, or whose size is not known, may be a photographed page and is fetched. The lines the lead is shown for what is not there: a
    file not fetched, by name, size and code; an attachment that is not a file (a forwarded email, a cloud link),
    by name and kind; and a message no copy of which listed its files."""
    lines: list[str] = []
    for gid, copies in _by_message(messages).items():
        listed = [c for c in copies if isinstance(c.get("attachments"), list)]
        if not listed and any(c.get("attachments_unread") is True for c in copies):
            lines.append(f"FILES NOT LISTED {gid}")
        every = _files_of(listed)
        wanted = [a for a in every if not _logo(a)]
        if logos := [f"{_file_name(a)} {a['size']} bytes" for a in every if _logo(a)]:
            lines.append(f"SMALL INLINE IMAGES NOT FETCHED {gid} {', '.join(logos)}")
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
                    lines.append(f"FILE NOT FETCHED {name} {a.get('size') or '-'} bytes {code}")
        skipped = next((s for c in listed if (s := c.get("attachments_skipped"))), [])  # every copy names the same
        lines += [f"FILE NOT FETCHED {k.get('name') or '-'} - bytes {k.get('type') or '-'}" for k in skipped]
    return lines


def _by_message(messages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for m in messages:
        if gid := str(m.get("graph_message_id") or ""):
            out.setdefault(gid, []).append(m)
    return out


#: An inline image under this many bytes is taken as a signature's logo.
LOGO_MAX = 100 * 1024


def _logo(a: dict[str, Any]) -> bool:
    size = a.get("size")
    image = a.get("inline") is True and str(a.get("content_type") or "").lower().startswith("image/")
    return image and isinstance(size, int) and 0 < size < LOGO_MAX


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


__all__ = ["LOGO_MAX", "OLD_SEAT_FILES", "fetch_files"]
