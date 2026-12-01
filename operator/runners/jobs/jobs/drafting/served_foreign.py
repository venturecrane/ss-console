"""A discovery paper from ANOTHER case, misfiled in this matter (``served_find.py``).

WHY (2026-11-30). A matter's file held a one-page set of requests for admission
from an unrelated case: another court, other parties, another case number.
Neither its asking nor its answering party was a party here. The finder kept
it as served on us (only a set OUR client propounded was dropped), the read
found its responding party was not our client, and ``served_ambiguous``
stopped the whole response job, the real served set beside it included.

The rule, by code and before any read is paid for. A served-looking paper is
another case's, listed in ``found-report.json`` as ignored and dropped, when:

1. code reads its responding party and it is NOT our client (a paper served
   on our client is always answered, whatever case number it prints: a
   misprinted number never drops a set we owe; a form whose parties are drawn,
   not typed, is never dropped either), and
2. either the case number printed on its first pages differs from this
   matter's (both known), or, with no comparable number, neither its asking
   nor its responding party is any party on this matter's roster (the roster
   is known only when it names the other side; clients alone cannot tell a
   stranger from a co-party).

A paper printing this matter's case number is never another case's: one that
answers for a non-client party here still stops ``served_ambiguous`` at the
read, exactly as before. So does every paper the rule cannot decide.

The matter's side comes from the matter record (``caption.read_record``: its
case number and its parties, both sides), written once into the job's data
as ``matter-record.json`` before the finder runs (``served_plan``), and from
the caption stage's ``caption.json`` when one is there. A record that cannot
be read leaves the rule off: the finder behaves as it did before.

The hand file (``served.py``) has no such rule: SMD names each set there by
hand, so a set it names is one a person chose to answer; dropping it would
silently overrule them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import parties, provenance
from .caption import CASE_NO
from .served_docs import Doc, load
from .served_page import _value, classify, ours
from .served_slice import ASKING, RESPONDING

#: The matter record's case number and parties, written once per job (``write_record``).
FILE = "matter-record.json"
#: The found-report reason for a dropped paper.
WHY = "another case's paper"
#: Its attorney-note line: the paper is named, so the firm can refile it.
NOTE = "a paper from another case, filed in this matter; it was not answered"


@dataclass(frozen=True)
class Matter:
    """This matter's side: its case numbers (flattened) and its parties' names."""

    case_numbers: tuple[str, ...] = ()
    clients: tuple[str, ...] = ()
    other: tuple[str, ...] = ()


def _flat(case_number: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(case_number or "").upper())


def write_record(data: Path, record: dict[str, Any]) -> None:
    """The matter record's case number and party names (no contact ids), once."""
    rows = [
        {"side": str(p.get("side")), "name": str(p.get("name"))}
        for p in record.get("parties") or []
        if isinstance(p, dict) and p.get("name") and p.get("side") in ("client", "other")
    ]
    out = {"case_number": str(record.get("case_number") or "").strip() or None, "parties": rows}
    p = Path(data) / FILE
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(out, indent=1), encoding="utf-8")
    tmp.replace(p)


def matter_of(data: Path, clients: list[str]) -> Matter:
    """This matter's side from ``matter-record.json`` and ``caption.json``, whichever are there."""
    nums: list[str] = []
    names: dict[str, list[str]] = {"client": list(clients), "other": []}
    for doc in (load(Path(data) / FILE, {}), load(Path(data) / "caption.json", {})):
        if not isinstance(doc, dict):
            continue
        printed = ((doc.get("fields") or {}).get("case_number") or {}) if isinstance(doc.get("fields"), dict) else {}
        for v in (doc.get("case_number"), printed.get("value") if isinstance(printed, dict) else None):
            if _flat(v):
                nums.append(_flat(v))
        for r in doc.get("parties") or []:
            if isinstance(r, dict) and r.get("name") and r.get("side") in names:
                names[str(r["side"])].append(str(r["name"]))
    return Matter(
        tuple(dict.fromkeys(nums)), tuple(dict.fromkeys(names["client"])), tuple(dict.fromkeys(names["other"]))
    )


def _words(s: str) -> set[str]:
    return {w.casefold() for w in re.findall(r"[A-Za-z0-9]+", s)}


def _is_party(line: str, names: tuple[str, ...]) -> bool:
    """A party line names a party: one spelling inside the other (``parties.same``),
    or every word of the roster's name on the line in any order ("DOE, JANE")."""
    got = _words(line)
    return any(parties.same(line, n) or (_words(n) and _words(n) <= got) for n in names)


def _same_case(a: str, b: str) -> bool:
    """One case number in two printings: one flattened form begins the other
    ("30-2026-0001" and "30-2026-0001-CU-PA-CJC")."""
    return a.startswith(b) or b.startswith(a)


def foreign(d: Doc, clients: list[str], m: Matter) -> dict[str, Any] | None:
    """The report extras when ``d`` is another case's paper, else None."""
    responding, asking = _value(RESPONDING, d.first), _value(ASKING, d.first)
    if not responding or ours(responding, clients):  # unread (a drawn form) or served on us: never dropped
        return None
    printed = list(dict.fromkeys(_flat(x) for x in CASE_NO.findall(d.first) if _flat(x)))
    if m.case_numbers and printed:
        if any(_same_case(p, c) for p in printed for c in m.case_numbers):
            return None
        return {"case_number": printed[0], "matter_case_number": m.case_numbers[0]}
    roster = (*clients, *m.clients, *m.other)
    if m.other and asking and not (_is_party(asking, roster) or _is_party(responding, roster)):
        return {"propounding_party": asking[:120], "responding_party": responding[:120]}
    return None


def kept(f: Any, docs: list[Doc], clients: list[str], m: Matter) -> list[Doc]:
    """The documents the finder sorts (``served_find.sort_docs``): each served-looking
    paper of another case is listed as ignored in the finder's report with an
    attorney-note line naming it, and left out."""
    ev = f.ev or provenance.Evidence(tuple(clients))
    out = []
    for d in docs:
        what, kind = classify(d, ev)
        alien = foreign(d, clients, m) if what in ("served", "other_set") else None
        if alien is None:
            out.append(d)
            continue
        f.note(d, "served", False, WHY, set_type=kind, **alien)
        f.notes.append(f'"{d.name}": {NOTE}.')
    return out
