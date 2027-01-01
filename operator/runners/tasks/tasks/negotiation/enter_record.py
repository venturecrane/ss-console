"""The record the firm's workspace sends the seat for one negotiation watch run, checked: only what its readers
listed for each matter. Pure.

    {"job": <task id>, "asks": <the instructions the readers answered>, "seen": <the plan's "seen">,
     "cents"?: <the run's spend so far, whole cents>,
     "documents": [{"file_id", "sha256"} a new document read | {"file_id", "failed": <code>}
                   | {"file_id", "later": <code>} one left for the next sitting (the spend limit)],
     "matters": [{"matter": <matter id>, "reads": [<one list per reader>]}],
     "looked"?: {<file id>: true | false | null},   the emails its look asked about; null, no answer
     "look_micros"?: <what those looks cost, whole micros>}

``looked`` is absent on a workspace that asks no such question, or had no look money left. It names new emails and
earlier ones (the plan's ``back``) alike. An email it does not name was not asked about, and waits.

A reader's list is ``{"events": [...], "set_aside": [...]}`` in the shape its instructions ask for
(packs/law_ca/negotiation/briefs), a document's number already its ``file`` id. A value of the wrong kind is
kept as an empty one, which the seat's checks count against the entry and never as a vote (``votes``).
``asks`` left out, or not the seat's own (``votes.ASKS``), is a record made under other instructions: it is
taken, and decides nothing (``enter_plan``). The workspace decides nothing here: no row is written because it
says so. The seat fetches each file again, checks its bytes, and holds every entry to it.
"""

from __future__ import annotations

import math
import re
from typing import Any

from records_contract import both_names

from .. import hand_delivery
from ..hand_delivery import Refused
from .votes import ASKS, READERS

_ID = re.compile(r"\A[A-Za-z0-9_-]{1,80}\Z")
_SHA = re.compile(r"\A[0-9a-f]{64}\Z")
_CODE = re.compile(r"\A[a-z][a-z0-9_]{0,47}\Z")
#: The most entries of either kind one reader lists for one matter, and the longest words it quotes
#: (packs/law_ca/negotiation/reads.py keeps to the same).
MAX_ENTRIES = 60
MAX_WORDS = 2_000


def _text(raw: Any) -> str:
    return raw[:MAX_WORDS] if isinstance(raw, str) else ""


def _number(raw: Any) -> int | None:
    return raw if type(raw) is int else None


def _amount(raw: Any) -> float | None:
    real = isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw)
    return float(raw) if real else None


def _at(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("file"), str) or type(raw.get("message")) is not int:
        return None
    return {"file": raw["file"], "message": raw["message"]}


def _sources(raw: Any) -> list[dict[str, Any]]:
    return [s for s in map(_at, raw if isinstance(raw, list) else []) if s is not None]


def _sent(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    where = _at(raw) or {"file": "", "message": -1}
    return {"by": _text(raw.get("by")), "words": _text(raw.get("words")), **where}


def _event(e: dict[str, Any]) -> dict[str, Any]:
    words = {k: _text(e.get(k)) for k in ("sentence", "side", "kind", "amount_words", "date", "date_words", "payer",
                                          "about_words")}  # fmt: skip
    tab = "all" if e.get("tab") == "all" else _number(e.get("tab"))
    rows = {k: _number(e.get(k)) for k in ("row", "answers_row")}
    return {**words, **rows, "sources": _sources(e.get("sources")), "amount": _amount(e.get("amount")),
            "limits": e.get("limits") is True, "sent": _sent(e.get("sent")), "tab": tab}  # fmt: skip


def _aside(a: dict[str, Any]) -> dict[str, Any]:
    return {"sources": _sources(a.get("sources")), "why": _text(a.get("why")), "from_firm": a.get("from_firm") is True,
            "amount": _amount(a.get("amount")), "row": _number(a.get("row"))}  # fmt: skip


def _read(raw: Any, mid: str) -> dict[str, Any]:
    lists = [raw.get(k) if isinstance(raw, dict) else None for k in ("events", "set_aside")]
    if not all(isinstance(x, list) and len(x) <= MAX_ENTRIES and all(isinstance(e, dict) for e in x) for x in lists):
        raise Refused(f"matter {mid}: each reader gives its events and what it set aside, at most {MAX_ENTRIES} each")
    events, asides = lists
    return {"events": [_event(e) for e in events or []], "set_aside": [_aside(a) for a in asides or []]}


def _matter(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or not _ID.match(str(raw.get("matter") or "")):
        raise Refused("each matter names its id")
    mid, reads = str(raw["matter"]), raw.get("reads")
    if not isinstance(reads, list) or len(reads) != READERS:
        raise Refused(f"matter {mid}: reads are the {READERS} readers' lists")
    return {"matter": mid, "reads": [_read(r, mid) for r in reads]}


def _doc(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or not _ID.match(str(raw.get("file_id") or "")):
        raise Refused("each document names its file id")
    fid = str(raw["file_id"])
    for why in ("failed", "later"):
        if why in raw:
            if not _CODE.match(str(raw.get(why) or "")):
                raise Refused(f"document {fid}: one not read names its code (a-z, 0-9, _)")
            return {"file_id": fid, why: str(raw[why])}
    sha = str(raw.get("sha256") or "")
    if not _SHA.match(sha):
        raise Refused(f"document {fid}: sha256 is the hash of the bytes the readers read")
    return {"file_id": fid, "sha256": sha}


def _looked(raw: Any) -> dict[str, bool | None]:
    """The answers, by file id; anything but yes or no is none."""
    given = raw if isinstance(raw, dict) else {}
    return {fid: moves if isinstance(moves, bool) else None for fid, moves in given.items() if _ID.match(str(fid))}


def _each_once(rows: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    if len({r[key] for r in rows}) != len(rows):
        raise Refused(f"a {'document' if key == 'file_id' else 'matter'} is in the record twice")
    return rows


def parse(rec: Any, task_id: str, env: dict[str, Any]) -> dict[str, Any]:
    """The record's values, checked (``Refused`` when it is not one)."""
    rec = both_names.file_fields(rec)
    if not isinstance(rec, dict) or str(rec.get("task") or "") != task_id:
        raise Refused("the record names this task")
    seen = str(rec.get("seen") or "")
    if not re.fullmatch(r"[0-9a-f]{16,64}", seen):
        raise Refused("seen is the plan's seen, repeated")
    cents = rec.get("cents", 0)
    if isinstance(cents, bool) or not isinstance(cents, int) or cents < 0:
        raise Refused("cents is the run's spend so far, in whole cents")
    micros = rec.get("look_micros")
    if "look_micros" in rec and (type(micros) is not int or micros < 0):
        raise Refused("look_micros is what the run's looks cost, in whole micros")
    asks, docs = str(rec.get("asks") or "")[:40], rec.get("documents")
    matters = rec.get("matters") if asks == ASKS else []
    if not isinstance(docs, list) or not isinstance(matters, list):
        raise Refused("documents and matters are lists")
    looked = _looked(rec.get("looked")) if asks == ASKS else {}
    return {"asks": asks, "seen": seen, "looked": looked, "look_micros": micros, "cents": cents,
            "documents": _each_once([_doc(d) for d in docs], "file_id"),
            "matters": _each_once([_matter(m) for m in matters], "matter")}  # fmt: skip


def digest(env: dict[str, Any], fields: dict[str, Any]) -> str:
    """What the workspace sent, for which run. Not the spend: a confirm after more spend is the same record."""
    said = {k: fields[k] for k in ("seen", "documents", "asks", "matters")}
    said |= {"looked": fields["looked"]} if fields.get("looked") else {}
    return hand_delivery.digest({"slot": env.get("message_ref"), **said})


__all__ = ["MAX_ENTRIES", "digest", "parse"]
