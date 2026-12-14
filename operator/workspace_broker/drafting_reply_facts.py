"""Code's facts about a thread of filed discovery, for a reply's own job (2026-12-13, the two-read design of #4611).

A reply the broker's first cut lets through (``drafting_new_ask``) becomes a discovery job that carries the
delivery it replied to (``reply_of``) and these facts, in its queue record, so the job's reply step
(packs/law_ca/documents/reply_read.py) reads the reply against what code knows and nothing else:

* ``parties``: the defendants the thread's deliveries covered, and those they left out only because the request
  did not ask for them, by name as printed: each delivery's fixed reply lines (records_contract/order.py
  ``reply_lines``), the planner's own words. A party left out as our client, dismissed or not a defendant is
  never one a reply can ask sets for.
* ``delivered``: each set the thread filed: its file's name, its set type (records_contract/set_names.py
  ``filed_kind``, the party names skipped) and the party it went to, the one party whose name's words all stand
  in the file's name; None when no party or more than one does (the reply step then never makes that set on the
  reads alone).

Facts only: nothing here reads what the reply means.
"""

from __future__ import annotations

import json
import re
from typing import Any

from records_contract import set_names

#: ``reply_lines``' two fixed lines (records_contract/order.py; a test pins the two together).
_COVERS = re.compile(r"^This covers: (?P<list>.+?)\.?$")
_ENTRY = re.compile(r"(?:^|;\s)\d+\.\s(?P<name>[^;]+)")
_NOT_COVERED = re.compile(r"^Not covered: (?P<name>.+), because (?P<why>.+)\.$")
#: The one reason a party left out may still be asked for in a reply ("your request does not ask for them").
NOT_REQUESTED = "your request does not ask for them"
#: Words that never tell a party's name apart (as records_contract.set_names reads names).
_FILLER = frozenset("the of a an and inc llc l c corp corporation co company ltd lp llp pc".split())


def party_lines(lines: Any) -> list[dict[str, Any]]:
    """Each party a delivery's reply lines name: ``{"name", "covered": bool, "askable": bool}``, in their order."""
    out: list[dict[str, Any]] = []
    for line in lines if isinstance(lines, list) else []:
        line = str(line)
        if (m := _COVERS.match(line)) is not None:
            out += [{"name": e.group("name").strip().rstrip("."), "covered": True, "askable": True}
                    for e in _ENTRY.finditer(m.group("list"))]  # fmt: skip
        elif (m := _NOT_COVERED.match(line)) is not None:
            out.append({"name": m.group("name").strip().rstrip("."), "covered": False,
                        "askable": m.group("why") == NOT_REQUESTED})  # fmt: skip
    return out


def _delivery(row: dict[str, Any]) -> dict[str, Any]:
    try:
        got = json.loads(row.get("delivery_json") or "{}") or {}
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def names(rows: list[dict[str, Any]]) -> list[str]:
    """Every party name the rows' deliveries print, each once: what a set name is never read inside."""
    out: list[str] = []
    for row in rows:
        for p in party_lines(_delivery(row).get("coverage")):
            if p["name"] not in out:
                out.append(p["name"])
    return out


def _words(name: str) -> frozenset[str]:
    return frozenset(w for w in re.findall(r"[a-z0-9]+", name.lower()) if w not in _FILLER)


def _party_of(file_name: str, parties: list[dict[str, Any]]) -> str | None:
    """The one party whose name's words all stand in the file's name, else None."""
    have = set(re.findall(r"[a-z0-9]+", file_name.lower()))
    hits = [p["id"] for p in parties if (w := _words(p["name_as_printed"])) and w <= have]
    return hits[0] if len(hits) == 1 else None


def facts(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The thread's facts for a reply's job: ``{"delivered": [...], "parties": [...]}``."""
    parties: list[dict[str, Any]] = []
    for row in rows:
        for p in party_lines(_delivery(row).get("coverage")):
            if p["askable"] and all(p["name"] != q["name_as_printed"] for q in parties):
                parties.append({"id": f"p{len(parties) + 1}", "name_as_printed": p["name"], "role": None, "roles": []})
    skip = names(rows)
    delivered: list[dict[str, Any]] = []
    for row in rows:
        for f in _delivery(row).get("files") or []:
            if not isinstance(f, dict):
                continue
            name = str(f.get("name") or "")
            for kind in set_names.filed_kind(name, str(f.get("role") or set_names.DRAFT_ROLE), skip):
                delivered.append({"name": name, "set_type": kind, "party": _party_of(name, parties)})
    return {"delivered": delivered, "parties": parties}


__all__ = ["NOT_REQUESTED", "facts", "names", "party_lines"]
