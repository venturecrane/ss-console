"""A row's thread and matter in a case's own words (bench/case.py ``mail.json``, ``matter.json``), for bench/save.py."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from bench.case import epoch
from bench.saved_row import AFTER, BETWEEN, REQUEST, THREAD, Row, read, sha, words

_HEAD = re.compile(r"From: (?P<sender>.*)\nReceived: (?P<at>.*)\nSubject: (?P<subject>.*)\n\n")


def messages(home: Path) -> list[dict[str, Any]]:
    """The thread's messages, the request first, each once. A text that opens with no head is part of the one before."""
    found: list[dict[str, Any]] = []
    for path in (REQUEST, THREAD):
        text = words(home / path).strip()
        for part in text.split(BETWEEN) if text else []:
            head = _HEAD.match(f"{part}\n\n")
            if head is None and found:
                found[-1]["text"] += BETWEEN + part
            elif head is None:
                found.append({"sender": words(home / "requester").strip(), "received_at": "", "text": part})
            else:
                rest = part[head.end() :].strip()
                found.append(
                    {"sender": head["sender"], "received_at": head["at"], "subject": head["subject"], "text": rest}
                )
    later = (read(home / AFTER, {}) or {}).get("messages") or []
    found += [{k: str(m.get(k) or "") for k in ("sender", "received_at", "text")} for m in later if isinstance(m, dict)]
    return list({(m["sender"], m["received_at"], m["text"].strip()): m for m in found}.values())


def mail(home: Path, conversation: str, claimed_at: str) -> dict[str, Any]:
    """``mail.json``. A message whose time was not kept is put at the claim: it had arrived by then."""
    out = []
    for n, m in enumerate(messages(home), 1):
        try:
            epoch(m["received_at"])
        except ValueError:
            m["received_at"] = claimed_at
        sender = m["sender"] or "unknown"
        out.append({**m, "id": f"message-{n}", "sender": sender, "conversation_id": conversation})
    nobody = {"id": "message-0", "sender": "unknown", "received_at": claimed_at, "text": ""}
    return {"mailbox": "operator", "request": out[0] if out else nobody, "thread": out[1:]}


def heads(said: Mapping[str, Any]) -> tuple[str, str]:
    """(request.txt, thread.txt) of a ``mail.json`` handed in, as every route writes them."""

    def one(m: Mapping[str, Any]) -> str:
        head = f"From: {m['sender']}\nReceived: {m['received_at']}\nSubject: {m.get('subject') or ''}"
        return f"{head}\n\n{str(m['text']).strip()}"

    return one(said["request"]) + "\n", BETWEEN.join(one(m) for m in said.get("thread") or []) + "\n"


def matter(row: Row, into: Path) -> dict[str, Any]:
    """``matter.json``: the matter as it was listed to the request, a folder whose id was not listed under one of the
    case's own. ``listed_whole`` false: what is on it is not known, and a check that looks is told so."""
    own = {f["folder"].strip("/"): f["folder_id"] for f in row.listing if f["folder"] and f["folder_id"]}
    ids: dict[str, str] = {}
    folders = []

    def folder(said: str | None) -> str:
        path = (said or "").strip("/")
        if path and path not in ids:
            up, _, name = path.rpartition("/")
            parent = folder(up)
            ids[path] = own.get(path) or f"folder-{len(ids) + 1}"
            folders.append({"id": ids[path], "name": name, "parent_id": parent})
        return ids.get(path, "")

    # A folder the filing made: its id is known and its name is not, so the id is what it is shown by.
    listed = {f["folder_id"] for f in row.listing}
    for f in row.result["files"]:
        made = str((f.get("folder") or {}).get("id") or "") if not f.get("revises") else ""
        if made and made not in listed | {x["id"] for x in folders}:
            folders.append({"id": made, "name": made, "parent_id": ""})
    shas = {str(f["revises"]): str(f.get("base_sha256") or "") for f in row.result["files"] if f.get("revises")}
    held = {p.name.partition(" ")[0]: p for p in sorted((into / "case-files" / "files").glob("* *")) if p.is_file()}
    files = []
    for f in row.listing:
        one = {"id": f["id"], "name": f["name"], "folder_id": folder(f["folder"]), "size": f["size"]}
        one |= {k: f[k] for k in ("created", "updated") if f[k]}
        base, copy = shas.get(f["id"]), held.get(f["id"])
        if copy is not None and base in (None, "", sha(copy)):
            one["path"] = str(copy.relative_to(into.parent))
        elif base:
            one["sha256"] = base
        files.append(one)
    number = str(row.result.get("matter_id") or row.row.get("matter_id") or "matter")
    whole = not {"matter_listing", "revised_file_listing"} & set(row.gaps)
    return {"matters": [
        {"id": number, "number": "", "title": "", "folders": folders, "files": files, "listed_whole": whole}
    ]}  # fmt: skip


__all__ = ["heads", "mail", "matter", "messages"]
