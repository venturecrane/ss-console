"""A bench case: one folder, and what is refused before any of it is run.

    <case>/case.json   {"case", "slot", "class", "as_of", "expect", "stub", "key", "seat_down_from"?}
    <case>/mail.json   {"mailbox", "request", "thread": [], "later": [], "promises": []}
    <case>/matter.json, <case>/reads.json   what the practice system answers (bench/ports.py), each optional
    <case>/stub/<name>   the finished files a past run left
    <case>/key/...       the version the firm accepted, or the one SMD corrected

``expect``, control and draft: ``{"records": n, "filings": [{"folder", "name"?, "sha256"?}], "replies": n,
"closed": reason or null, ...}``; ``closed`` null means still open and owed when the bench stops waiting, and a list gives
each record's own, in the order they opened. It may also say:

    held_by        "workspace" when the work must reach the workspace, "operator" when it must never be offered to it
    linked         how many records name another one they follow or are related to
    passes         how many times the work was handed to the workspace, over every record
    seat_down_min  the seat is down this long from the case's ``seat_down_from``: nothing runs until it is back

Read: a list of ``{"property", "outcome_in", "by_in"}``.

``stub``: ``{"lead_result": record or null, "files": [{"name", "sha256"}], "verdicts": [record, ...] or null,
"source": text}``; a record is a saved ``Answered`` (control/reasoners/scripted.py).

``key``: ``{"files": [{"path", "sha256"}], "origin": "firm_accepted" or "smd_corrected", "revision_of"?}``. A draft
case needs one. A draft or read case whose stub holds a key file's bytes is refused: it would be marked against
itself.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bench.slots import Slot
from control.reasoners.scripted import Saved, saved

CASE_ID = re.compile(r"[0-9a-z][0-9a-z-]{1,60}")
SHA = re.compile(r"[0-9a-f]{64}")
ORIGINS = ("firm_accepted", "smd_corrected")
HOLDERS = ("operator", "workspace")
#: What a read case may accept: the defect was caught. A pass, or a "not verified", is never a catch.
CAUGHT = frozenset({"send_back", "hold"})
READERS = frozenset({"code", "checker", "supervisor"})
EXPECT_KEYS = frozenset({"records", "filings", "replies", "closed"})
EXPECT_COUNTS = frozenset({"linked", "passes", "seat_down_min"})


class CaseRefused(ValueError):
    """The case cannot prove anything as saved. Its text is a code, never the case's own words."""


@dataclass(frozen=True)
class Case:
    id: str
    slot: str
    klass: str
    folder: Path
    as_of: float
    expect: Any  # the dict of a control or draft case, the list of a read case
    answers: tuple[Saved, ...]
    stub_files: tuple[tuple[str, str], ...]  # (name, sha256), under stub/
    key: dict[str, Any] | None
    mail: dict[str, Any]
    seat_down: tuple[float, float] | None = None  # from, to


def epoch(stamp: Any) -> float:
    """An ISO time as seconds since the epoch; ValueError when it is not one."""
    at = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()


def read_json(path: Path) -> dict[str, Any]:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CaseRefused(f"unreadable:{path.name}") from exc
    if not isinstance(got, dict):
        raise CaseRefused(f"unreadable:{path.name}")
    return got


def under(folder: Path, name: Any) -> Path:
    """The file ``name`` inside ``folder``; anything that leaves it is refused."""
    path = (folder / str(name)).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise CaseRefused("file_not_in_case")
    return path


def load_case(folder: Path, slots: dict[str, Slot]) -> Case:
    """The case in ``folder``, or :class:`CaseRefused` with why."""
    raw = read_json(folder / "case.json")
    if raw.get("case") != folder.name or not CASE_ID.fullmatch(folder.name):
        raise CaseRefused("case_id_is_not_its_folder")
    slot = slots.get(str(raw.get("slot")))
    if slot is None:
        raise CaseRefused("no_such_slot")
    if not slot.fail_looks_like.strip():
        raise CaseRefused("slot_cannot_say_how_it_fails")
    if raw.get("class") != slot.klass:
        raise CaseRefused("class_is_not_its_slots")
    if slot.case not in (None, folder.name):
        raise CaseRefused("slot_is_another_cases")
    try:
        as_of = epoch(raw.get("as_of"))
    except ValueError as exc:
        raise CaseRefused("no_as_of") from exc
    _check_expect(raw.get("expect"), slot)
    files, answers = _stub(raw.get("stub"), slot.klass, folder)
    key = _key(raw.get("key"), slot.klass, folder)
    if slot.klass != "control" and {s for _n, s in files} & {f["sha256"] for f in (key or {}).get("files", [])}:
        raise CaseRefused("stub_is_the_key")
    return Case(
        id=folder.name,
        slot=slot.slot,
        klass=slot.klass,
        folder=folder,
        as_of=as_of,
        expect=raw["expect"],
        answers=answers,
        stub_files=files,
        key=key,
        mail=_mail(read_json(folder / "mail.json"), as_of, folder),
        seat_down=_down(raw, as_of) if slot.klass != "read" else None,
    )


def _down(raw: dict[str, Any], as_of: float) -> tuple[float, float] | None:
    minutes, start = raw["expect"].get("seat_down_min"), raw.get("seat_down_from")
    if minutes is None and start is None:
        return None
    try:
        at = epoch(start)
    except ValueError as exc:
        raise CaseRefused("bad_seat_down") from exc
    if not minutes or at < as_of:
        raise CaseRefused("bad_seat_down")
    return at, at + minutes * 60.0


def _count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _check_expect(expect: Any, slot: Slot) -> None:
    if slot.klass == "read":
        if not isinstance(expect, list) or not expect or not all(_catch(r) for r in expect):
            raise CaseRefused("bad_expect")
        return
    if not isinstance(expect, dict) or set(expect) - {"held_by"} - EXPECT_COUNTS != EXPECT_KEYS:
        raise CaseRefused("bad_expect")
    filings, closed = expect["filings"], expect["closed"]
    fine = (
        _count(expect["records"])
        and _count(expect["replies"])
        and isinstance(filings, list)
        and all(isinstance(f, dict) and f.get("folder") and set(f) <= {"folder", "name", "sha256"} for f in filings)
        and all(c is None or (isinstance(c, str) and c) for c in (closed if isinstance(closed, list) else [closed]))
        and (not isinstance(closed, list) or len(closed) == expect["records"])
        and all(_count(expect[k]) for k in EXPECT_COUNTS & set(expect))
        and expect.get("held_by", HOLDERS[0]) in HOLDERS
    )
    if not fine:
        raise CaseRefused("bad_expect")
    if any(expect.get(k) != v for k, v in slot.expect.items()):
        raise CaseRefused("expects_other_than_its_slot")


def _catch(row: Any) -> bool:
    if not isinstance(row, dict) or set(row) != {"property", "outcome_in", "by_in"} or not row["property"]:
        return False
    lists = [(row["outcome_in"], CAUGHT), (row["by_in"], READERS)]
    return all(isinstance(got, list) and got and set(got) <= known for got, known in lists)


def _held(folder: Path, name: Any, sha: Any) -> str:
    """The sha256 the case states, once the bytes it holds are found to be that."""
    path = under(folder, name)
    if not SHA.fullmatch(str(sha)) or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
        raise CaseRefused("sha_is_not_the_files")
    return str(sha)


def _stub(stub: Any, klass: str, folder: Path) -> tuple[tuple[tuple[str, str], ...], tuple[Saved, ...]]:
    if not isinstance(stub, dict) or set(stub) != {"lead_result", "files", "verdicts", "source"}:
        raise CaseRefused("bad_stub")
    if not isinstance(stub["files"], list) or not str(stub["source"] or "").strip():
        raise CaseRefused("bad_stub")
    records = ([stub["lead_result"]] if stub["lead_result"] else []) + list(stub["verdicts"] or [])
    if records and klass != "control":
        raise CaseRefused("scripted_answers_prove_the_control_only")
    files = []
    for f in stub["files"]:
        name = str(f.get("name") or "") if isinstance(f, dict) else ""
        if not name or Path(name).name != name:
            raise CaseRefused("bad_stub")
        files.append((name, _held(folder / "stub", name, f.get("sha256"))))
    if klass == "read" and not files:
        raise CaseRefused("nothing_to_read")
    try:
        return tuple(files), tuple(saved(r) for r in records)
    except (ValueError, TypeError, AttributeError) as exc:
        raise CaseRefused("bad_saved_answer") from exc


def _key(key: Any, klass: str, folder: Path) -> dict[str, Any] | None:
    if key is None:
        if klass == "draft":
            raise CaseRefused("no_key")
        return None
    files = key.get("files") if isinstance(key, dict) else None
    if not isinstance(files, list) or not files or key.get("origin") not in ORIGINS:
        raise CaseRefused("bad_key")
    for f in files:
        if not isinstance(f, dict):
            raise CaseRefused("bad_key")
        _held(folder, f.get("path"), f.get("sha256"))
    return key


def _mail(mail: dict[str, Any], as_of: float, folder: Path) -> dict[str, Any]:
    """The mail, each message whole and its files in the case; the request had arrived by the as-of time."""
    try:
        before = [mail["request"], *(mail.get("thread") or [])]
        later = list(mail.get("later") or [])
        for m in [*before, *later]:
            if not m["id"] or not m["sender"] or not isinstance(m["text"], str):
                raise CaseRefused("bad_mail")
            for a in m.get("attachments") or []:
                under(folder, a["path"])
        known = {str(m["id"]) for m in before}
        fine = (
            bool(mail["mailbox"])
            and len(known | {str(m["id"]) for m in later}) == len(known) + len(later)
            and all(epoch(m["received_at"]) <= as_of for m in before)
            and all(epoch(m["received_at"]) > as_of for m in later)
            and {str(p) for p in mail.get("promises") or []} <= known
        )
    except (KeyError, TypeError, AttributeError) as exc:
        raise CaseRefused("bad_mail") from exc
    except ValueError as exc:
        raise exc if isinstance(exc, CaseRefused) else CaseRefused("bad_mail") from exc
    if not fine:
        raise CaseRefused("bad_mail")
    return mail


__all__ = ["CASE_ID", "Case", "CaseRefused", "epoch", "load_case", "read_json", "under"]
