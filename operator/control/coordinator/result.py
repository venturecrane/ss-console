"""The finished work as the workspace gives it back, and what it must satisfy before it is accepted.

``{"mail_seq_seen": n, "verdicts": {graph_id: "answered" | "nothing_asked"}, "reply_text", "matter_id"?,
"already_answered"?: the id of the message of ours that answered it, "asks_firm"?: true when the reply asks the firm what
the work cannot go on without, and nothing is filed; taken only when "spent_usd" says the request's money is spent, "items"?: [{"name", "sha256", "bytes", "folder":
{"id"} | {"path"} | {"same_as": a file's id}, "matter_id"?} or, for a new version of a file, {"name", "sha256",
"bytes", "revises", "base_sha256", "matter_id"?}], "sends"?: [{"file_id", "sha256"}], files of the matter's own that go
with the reply}``. Anything else in it is kept and not read.

A correction has no email and is given back without a word: no ``verdicts``, no ``reply_text``, and either ``items``, each
a new version of a file the corrected request filed, or ``refutes``, the source that shows nothing was wrong.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any, cast

from control.coordinator import corrections, elsewhere, limits, matter_acts
from control.coordinator.doors import ANSWERED, NOTHING_ASKED, Doors, sha_of
from control.coordinator.folders import Item, item, resolve
from control.coordinator.machine import Refused
from control.coordinator.text import check_text
from control.ports import PortFailed, PracticeSystem

#: The firm is asked before the request's money is spent.
ASKED_TOO_SOON = "asked_too_soon"
SHA = re.compile(r"[0-9a-f]{64}")


def _shaped(manifest: Any) -> dict[str, Any]:
    raw = manifest if isinstance(manifest, dict) else {}
    texts = {k: raw.get(k) or "" for k in ("reply_text", "matter_id", "already_answered", "refutes")}
    got = {**raw, **texts, "asks_firm": raw.get("asks_firm") or False, "items": raw.get("items") or []}
    got["sends"] = raw.get("sends") or []
    fine = (
        type(raw.get("mail_seq_seen")) is int
        and isinstance(raw.get("verdicts"), dict)
        and all(v in (ANSWERED, NOTHING_ASKED) for v in raw["verdicts"].values())
        and all(isinstance(t, str) for t in texts.values())
        and isinstance(got["items"], list)
        and isinstance(got["asks_firm"], bool)
        and matter_acts.shaped(got["sends"])
    )
    if not fine:
        raise Refused("malformed_result")
    return got


def check(
    conn: sqlite3.Connection,
    doors: Doors,
    practice: PracticeSystem,
    r: sqlite3.Row,
    manifest: Any,
    request_usd: float | None,
) -> dict[str, Any]:
    """The manifest as it is kept, or :class:`Refused` with the first thing wrong. Files and sends nothing.
    ``request_usd``: what the work on one request may cost."""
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
        if items or got["reply_text"] or got["asks_firm"] or got["sends"]:
            raise Refused("malformed_result")
        return got | {"covered": doors.covered_by(r["id"], got["already_answered"])}
    answers = {emails[i]["sender"] for i, said in verdicts.items() if said == ANSWERED}
    if (got["asks_firm"] and (items or got["sends"] or not answers)) or (got["sends"] and not answers):
        raise Refused("malformed_result")
    if got["asks_firm"] and not _spent(got.get("spent_usd"), request_usd):
        raise Refused(ASKED_TOO_SOON)
    if answers:
        check_text(got["reply_text"])
        if already := elsewhere.answered(conn, r, answers, got["matter_id"]):
            raise Refused("answered_elsewhere", replies=already)
    elif items or got["reply_text"]:  # work, or words, for nobody who asked
        raise Refused("email_not_addressed", emails=list(emails))
    _bytes_held(doors, r["id"], items)
    for it in items:
        _placed(practice, it)
    matter_acts.check_sent(cast(matter_acts.Matter, practice), got["matter_id"], got["sends"])
    return got


def _spent(usd: Any, most: float | None) -> bool:
    """Whether too little is left of the request's money for the work to go on without the firm's answer."""
    return most is not None and type(usd) in (int, float) and usd > most - limits.LEAST_USD


def _corrects(
    conn: sqlite3.Connection, practice: PracticeSystem, r: sqlite3.Row, got: dict[str, Any], items: list[Item]
) -> None:
    if got["already_answered"] or got["asks_firm"] or got["reply_text"] or got["sends"]:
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


__all__ = ["ASKED_TOO_SOON", "SHA", "check"]
