"""The finished work as the workspace gives it back, and what it must satisfy before it is accepted.

``{"mail_seq_seen": n, "verdicts": {graph_id: "answered" | "nothing_asked"}, "reply_text", "matter_id"?,
"already_answered"?: the id of the message of ours that answered it, "asks_firm"?: true when the reply asks the firm what
the work cannot go on without, and nothing is filed, "items"?: [{"name", "sha256", "bytes", "folder":
{"id"} | {"path"} | {"same_as": a file's id}, "matter_id"?} or, for a new version of a file, {"name", "sha256",
"bytes", "revises", "base_sha256", "matter_id"?}]}``. Anything else in it is kept and not read.

A correction has no email and is given back without a word: no ``verdicts``, no ``reply_text``, and either ``items``, each
a new version of a file the corrected request filed, or ``refutes``, the source that shows nothing was wrong.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from control.coordinator import corrections, elsewhere, limits
from control.coordinator.doors import ANSWERED, NOTHING_ASKED, Doors, sha_of
from control.coordinator.folders import Item, item, resolve
from control.coordinator.machine import Refused
from control.coordinator.text import check_text
from control.ports import PortFailed, PracticeSystem

SHA = re.compile(r"[0-9a-f]{64}")


def _shaped(manifest: Any) -> dict[str, Any]:
    raw = manifest if isinstance(manifest, dict) else {}
    texts = {k: raw.get(k) or "" for k in ("reply_text", "matter_id", "already_answered", "refutes")}
    got = {**raw, **texts, "asks_firm": raw.get("asks_firm") or False, "items": raw.get("items") or []}
    fine = (
        type(raw.get("mail_seq_seen")) is int
        and isinstance(raw.get("verdicts"), dict)
        and all(v in (ANSWERED, NOTHING_ASKED) for v in raw["verdicts"].values())
        and all(isinstance(t, str) for t in texts.values())
        and isinstance(got["items"], list)
        and isinstance(got["asks_firm"], bool)
    )
    if not fine:
        raise Refused("malformed_result")
    return got


def check(
    conn: sqlite3.Connection, doors: Doors, practice: PracticeSystem, r: sqlite3.Row, manifest: Any
) -> dict[str, Any]:
    """The manifest as it is kept, or :class:`Refused` with the first thing wrong. Files and sends nothing."""
    got = _shaped(manifest)
    if got["mail_seq_seen"] != r["mail_seq"]:
        raise Refused("new_mail", mail_seq=r["mail_seq"])
    emails, verdicts = doors.emails(r["id"]), got["verdicts"]
    if missing := [i for i in emails if i not in verdicts]:
        raise Refused("email_not_addressed", emails=missing)
    if set(verdicts) - set(emails):
        raise Refused("malformed_result")
    got["matter_id"] = got["matter_id"] or r["matter_id"]
    items = [item(raw, got["matter_id"]) for raw in got["items"]]
    if r["origin"] == limits.CORRECTION:
        _corrects(conn, practice, r, got, items)
        _bytes_held(doors, r["id"], items)
        return got
    if got["already_answered"]:
        if items or got["reply_text"] or got["asks_firm"]:
            raise Refused("malformed_result")
        return got | {"covered": doors.covered_by(r["id"], got["already_answered"])}
    answers = {emails[i]["sender"] for i, said in verdicts.items() if said == ANSWERED}
    if got["asks_firm"] and (items or not answers):
        raise Refused("malformed_result")
    if answers:
        check_text(got["reply_text"])
        if already := elsewhere.answered(conn, r, answers, got["matter_id"]):
            raise Refused("answered_elsewhere", replies=already)
    elif items or got["reply_text"]:  # work, or words, for nobody who asked
        raise Refused("email_not_addressed", emails=list(emails))
    _bytes_held(doors, r["id"], items)
    for it in items:
        _placed(practice, it)
    return got


def _corrects(
    conn: sqlite3.Connection, practice: PracticeSystem, r: sqlite3.Row, got: dict[str, Any], items: list[Item]
) -> None:
    if got["already_answered"] or got["asks_firm"] or got["reply_text"]:
        raise Refused("correction_says_nothing")
    if bool(items) == bool(got["refutes"].strip()):
        raise Refused("correction_not_addressed")
    left = {f["file_id"]: f["sha256"] for f in corrections.files(conn, r["id"])}
    if other := [it.name for it in items if it.revises not in left]:
        raise Refused("not_a_delivered_file", names=other)
    for it in items:
        try:
            now_there = practice.read_back(it.revises).sha256
        except PortFailed as exc:
            if exc.code == "no_such_file":
                raise Refused("revised_file_gone") from exc
            now_there = left[it.revises]  # the file door asks again
        if now_there not in (left[it.revises], it.sha256):
            raise Refused("base_changed")
        if it.base_sha256 != left[it.revises]:
            raise Refused("not_the_delivered_version", names=[it.name])


def _bytes_held(doors: Doors, request_id: str, items: list[Item]) -> None:
    missing = []
    for it in items:
        path = doors.blob(request_id, it.sha256)
        if not (path.is_file() and path.stat().st_size == it.bytes and sha_of(path) == it.sha256):
            missing.append(it.sha256)
    if missing:
        raise Refused("bytes_missing", sha256=missing)


def _placed(practice: PracticeSystem, it: Item) -> None:
    """Whether the file can go where it is asked to. The practice system not answering is no fault of the work: the
    file door asks again."""
    try:
        if not it.revises:
            resolve(practice, it)
        elif practice.read_back(it.revises).sha256 not in (it.base_sha256, it.sha256):
            raise Refused("base_changed")
    except PortFailed:
        return


__all__ = ["SHA", "check"]
