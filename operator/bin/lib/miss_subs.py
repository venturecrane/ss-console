"""What a saved ledger already says about a miss beyond its code: the sub-code
where the reason's fixed words or the ledger's own structure tell it, the
refusal code inside an owed row's detail, the free sentence a person gave a
stop (for the classifier, in the workspace only), and a hand finish nobody
recorded (``operator/bin/miss-collect.py``).

WHY (2026-12-02). The $0 history run over 75 real requests found three codes
each covering several causes (``stopped_by_smd`` 27 requests and 8 causes,
``lane_unproven`` 15 and 6, ``audit_unrepaired`` 7 causes). The stopping sites
now owe a sub-code, but the saved ledger predates them, so history never
carried one. What the ledger can still tell apart, code tells apart here:

* ``audit_unrepaired``: the reason is built from fixed words
  (``drafting/converge.py`` ``end(...)``, ``repair_budget.Plan.over``), so the
  words name the ending: ``persisting``, ``unplaced``, ``stalled``,
  ``budget``, and ``guard_any`` for a refused repair (which fact kind it added
  was never written). A reason naming several held sets, or none of the words,
  derives nothing.
* ``stopped_by_smd``: the ledger shows two of its causes by structure:
  ``duplicate`` (the stopped job is a later job of the same request and kind
  as one submitted before it) and ``add_to_request`` (an added ask reached the job before it).
  The rest live only in the stop's free sentence: the classifier's.
* ``lane_unproven``: no sub. Its causes are which kind of job waited on a lane
  proof, and that is the miss's KIND, taken from the job's own SUBMITTED row
  (document class, ``.revise``), never the census's coarser label.

CODES OUT, NEVER WORDS. Every function returns a registered token or "". The
reason sentence leaves this module only through :func:`why_sentence`, which
the history run hands to the classifier in the workspace and nowhere else.

A HAND FINISH NOBODY RECORDED (:func:`hand_finishes`). A job that failed or
was stopped, then a new file on its matter that the Operator did not file, is
a hand finish: one ``helped`` miss carrying the stop's stage, code and sub,
``by`` ``inferred``. The file events come from the workspace's matter listing
(``{"matter", "at", "ours"}`` per line: ids, a time and a flag, no names); a
file within :data:`OURS_WINDOW` after one of our own deliveries on that
matter is ours whatever the feed says.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from bin.lib.miss_signature import Miss, Registry, clean

#: audit_unrepaired's ending words (drafting/converge.py, repair_budget.py) -> sub.
AUDIT_WORDS = (
    (re.compile(r"\bon a full read\b"), "persisting"),
    (re.compile(r"\bcould not place\b"), "unplaced"),
    (re.compile(r"\bdid not reduce\b"), "stalled"),
    (re.compile(r"\brepair cap\b|\bafter \d+ repairs\b"), "budget"),
    (re.compile(r"\brefused for adding a fact\b"), "guard_any"),
)
_SEVERAL = re.compile(r"\bevery served set was held\b")
_REFUSED = re.compile(r"\brefused on our side: ([a-z][a-z0-9_]{0,47})\b")
_ADDITION = re.compile(r"\bjob \S+ had ended\b")
_STOP_WHY = re.compile(r"\Astopped_by_smd:\s*(?:by [^:]{0,120}:\s*)?(.*?)(?:; spend unknown.*)?\Z", re.S)
OURS_WINDOW = timedelta(minutes=30)
HAND_CODE_EVENTS = frozenset({"stop", "held"})


def audit_sub(reason: str) -> str:
    """The audit_unrepaired sub its reason's fixed words name, or ""."""
    text = (reason or "").lower()
    if _SEVERAL.search(text):
        return ""
    found = {sub for pat, sub in AUDIT_WORDS if pat.search(text)}
    return found.pop() if len(found) == 1 else ""


def derive(reg: Registry, code: str, reason: str, *, duplicate: bool = False, added: bool = False) -> str:
    """The sub a ledger tells for ``code`` without the stopping site's help, or ""."""
    if code == "audit_unrepaired":
        return reg.sub(code, audit_sub(reason))
    if code == "stopped_by_smd":
        return reg.sub(code, "duplicate" if duplicate else "add_to_request" if added else "")
    return ""


def refused_code(kind: str, detail: str) -> str:
    """The code inside an owed row's detail: the broker's refusal code (the
    detail's LEADING word is the document class, never the cause)."""
    text = (detail or "").lower()
    if kind == "drafting_addition" and _ADDITION.search(text):
        return "addition_job_ended"
    found = _REFUSED.search(text)
    return clean("code", found.group(1)) if found else ""


def why_sentence(code: str, reason: Any) -> str:
    """The free words of a stop's reason, for the classifier only ("" when none)."""
    text = str(reason or "").strip()
    if code == "stopped_by_smd":
        found = _STOP_WHY.match(text)
        text = found.group(1) if found else ""
    else:
        head, sep, rest = text.partition(":")
        text = rest if sep and clean("code", head.strip().lower()) == code else ""
    return " ".join(text.split())[:300]


@dataclass
class FileEvent:
    matter: str
    at: datetime
    ours: bool


def parse_ts(value: Any) -> Optional[datetime]:
    try:
        got = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


def read_files(path: Path) -> list[FileEvent]:
    """The workspace's matter file events (jsonl); a line without a matter and a time is skipped."""
    out: list[FileEvent] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        at = parse_ts(row.get("at"))
        matter = row.get("matter")
        if at is not None and isinstance(matter, (str, int)) and str(matter):
            out.append(FileEvent(str(matter), at, row.get("ours") is True))
    return out


@dataclass
class JobFacts:
    """What :func:`hand_finishes` needs of a job: its matter and our deliveries' times."""

    matter: str
    delivered_at: list[datetime]


def _ours(f: FileEvent, ours_at: list[datetime]) -> bool:
    return f.ours or any(t <= f.at <= t + OURS_WINDOW for t in ours_at)


def hand_finishes(misses: list[Miss], jobs: dict[str, JobFacts], files: list[FileEvent]) -> list[Miss]:
    """One ``helped`` miss per failed or stopped job whose matter got a file we
    did not file after the stop; none where the job already has a helped miss."""
    helped = {m.job for m in misses if m.event == "helped"}
    ours_by_matter: dict[str, list[datetime]] = {}
    for facts in jobs.values():
        if facts.matter:
            ours_by_matter.setdefault(facts.matter, []).extend(facts.delivered_at)
    out: list[Miss] = []
    for m in misses:
        facts = jobs.get(m.job)
        stop_at = parse_ts(m.at)
        if m.event not in HAND_CODE_EVENTS or m.job in helped or not facts or not facts.matter or stop_at is None:
            continue
        mine = ours_by_matter.get(facts.matter, [])
        if any(f.matter == facts.matter and f.at > stop_at and not _ours(f, mine) for f in files):
            helped.add(m.job)
            out.append(Miss(m.lane, m.kind, "helped", m.stage, m.code, m.sub, m.job, m.request, m.release, m.at,
                            "inferred"))  # fmt: skip
    return out


__all__ = [
    "AUDIT_WORDS",
    "OURS_WINDOW",
    "FileEvent",
    "JobFacts",
    "audit_sub",
    "derive",
    "hand_finishes",
    "parse_ts",
    "read_files",
    "refused_code",
    "why_sentence",
]
