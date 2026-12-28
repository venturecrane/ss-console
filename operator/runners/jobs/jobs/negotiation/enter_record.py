"""The record the firm's workspace sends the seat for one negotiation watch run, checked: only what its three
reads named in each document. Pure.

    {"job": <job id>, "asks": <the instructions the reads answered>, "seen": <the plan's "seen">, "cents"?: <the run's spend so far, whole cents>,
     "documents": [{"file_id", "sha256", "reads": [read1, read2, read3]}       a document read
                   | {"file_id", "failed": <code>}]}                            one the workspace could not read

Each read is a list of events in ``named``'s shape: the number of the message that makes the event in the
plan's text (``messages.render``), its sentence, and the reader's answers with the words they rest on.
``asks`` left out, or not the seat's own (``named.ASKS``), is a record made under other instructions: it is
taken, and decides nothing (``enter_plan``). The workspace decides nothing here: no row, no entry. The seat fetches each file
again, checks its bytes against ``sha256``, and decides every event in code (``enter_plan``).
"""

from __future__ import annotations

import re
from typing import Any

from .. import hand_delivery
from ..hand_delivery import Refused

READS = 3
_ID = re.compile(r"\A[A-Za-z0-9_-]{1,80}\Z")
_SHA = re.compile(r"\A[0-9a-f]{64}\Z")
_CODE = re.compile(r"\A[a-z][a-z0-9_]{0,47}\Z")
MAX_EVENTS = 40
MAX_SENTENCE = 2_000


def _read(raw: Any, fid: str) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) > MAX_EVENTS or not all(isinstance(e, dict) for e in raw):
        raise Refused(f"document {fid}: each read is a list of at most {MAX_EVENTS} events")
    for e in raw:
        if len(str(e.get("sentence") or "")) > MAX_SENTENCE:
            raise Refused(f"document {fid}: a sentence is the making message's own, at most {MAX_SENTENCE} characters")
    return [dict(e) for e in raw]


def _doc(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or not _ID.match(str(raw.get("file_id") or "")):
        raise Refused("each document names its file id")
    fid = str(raw["file_id"])
    if "failed" in raw:
        if not _CODE.match(str(raw.get("failed") or "")):
            raise Refused(f"document {fid}: a failed document names its code (a-z, 0-9, _)")
        return {"file_id": fid, "failed": str(raw["failed"])}
    sha = str(raw.get("sha256") or "")
    if not _SHA.match(sha):
        raise Refused(f"document {fid}: sha256 is the hash of the bytes the reads read")
    reads = raw.get("reads")
    if not isinstance(reads, list) or len(reads) != READS:
        raise Refused(f"document {fid}: reads are the {READS} reads' lists of events")
    return {"file_id": fid, "sha256": sha, "reads": [_read(r, fid) for r in reads]}


def parse(rec: Any, job_id: str, env: dict[str, Any]) -> dict[str, Any]:
    """The record's values, checked (``Refused`` when it is not one)."""
    if not isinstance(rec, dict) or str(rec.get("job") or "") != job_id:
        raise Refused("the record names this job")
    seen = str(rec.get("seen") or "")
    if not re.fullmatch(r"[0-9a-f]{16,64}", seen):
        raise Refused("seen is the plan's seen, repeated")
    cents = rec.get("cents", 0)
    if isinstance(cents, bool) or not isinstance(cents, int) or cents < 0:
        raise Refused("cents is the run's spend so far, in whole cents")
    docs = rec.get("documents")
    if not isinstance(docs, list):
        raise Refused("documents is a list")
    out = [_doc(d) for d in docs]
    ids = [d["file_id"] for d in out]
    if len(set(ids)) != len(ids):
        raise Refused("a document is in the record twice")
    return {"asks": str(rec.get("asks") or "")[:40], "seen": seen, "cents": cents, "documents": out}


def digest(env: dict[str, Any], fields: dict[str, Any]) -> str:
    """What the workspace decided, for which run: its reads of each document's bytes, and what it saw. Not
    the spend: a confirm after more spend is the same record."""
    seen = {"slot": env.get("message_ref"), "seen": fields["seen"], "documents": fields["documents"]}
    return hand_delivery.digest({**seen, "asks": fields["asks"]} if fields.get("asks") else seen)


__all__ = ["READS", "digest", "parse"]
