"""`select`: which matters move, read-only.

Every matter in the asked statuses whose Person Assisting is one of the FROM
people is a candidate. A candidate is IN SCOPE when (litigation only) it passes
the deadlines report's litigation test (``deadlines/book.py`` ``Rules.is_lit``:
enough court-named file names, or a Filed date, or a Case number) and (when an
attorney was named) its responsible staff is that attorney. Every candidate
outside the scope is counted by its responsible attorney and the limit that kept
it out, so the list can say what stays and why.

For each in-scope matter the open tasks naming a FROM person are recorded
BEFORE anything is written (the baseline): after the move, those that name the
TO person and no FROM person were moved by the practice system itself.

THE CASES A PERSON NAMED to leave or to keep to (``named.py``) are found first,
among every candidate, before the scope is applied.

AN APPROVED LIST (``run_approved``) is not selected again by the scope: what moves
is what is on the list and still the outgoing person's. A case that became theirs
since the list, or left them, is counted and left as it is.

A candidate whose reads raise is not guessed at: the stage fails
``read_incomplete`` once every other candidate is read, and the resume reads
only what is missing (``data/select/<id>.json``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from ...arrivals import assisting_ids, getter, paged
from ..deadlines.book import Rules
from ..deadlines.pull import _layout_values, file_names
from ..outcome import LitigationFailed
from ..tools import dump
from . import named

CASE_NUMBER = "Matter/CaseDetails/StandardCaseDetails/CaseNumber"
FILED = "Matter/CaseDetails/PleadingsDetails/FiledDate"
#: Why a case of theirs stays: the request named only others, another attorney is responsible for it, it is not in
#: litigation, or it has no number a list could name it by.
NOT_NAMED, ATTORNEY, KIND, NO_NUMBER = "not_named", "attorney", "kind", "no_number"


def task_ids(row: dict[str, Any]) -> list[str]:
    """The assignee ids on a task row, lowercased, in order, once each."""
    return staff_ids(row.get("assignees"))


def staff_ids(people: Any) -> list[str]:
    """Staff ids from a task's assignees or an event's attendees (``{"id": ...}``
    links or bare strings), lowercased, in order, once each."""
    out = []
    for a in people if isinstance(people, list) else []:
        sid = a.get("id") if isinstance(a, dict) else a
        if isinstance(sid, str) and sid.strip():
            out.append(sid.strip().lower())
    return list(dict.fromkeys(out))


def swapped(ids: list[str], from_ids: set[str], to: str) -> list[str]:
    """A task's assignees or an event's attendees with every FROM person
    replaced by TO, the other people kept in order, once each."""
    out: list[str] = []
    for i in ids:
        j = to if i in from_ids else i
        if j not in out:
            out.append(j)
    return out


def open_tasks(get: Callable[..., Any], mid: str) -> list[dict[str, Any]]:
    return [
        t
        for t in paged(get, "/tasks", MatterId=mid, IsCompleted=False)
        if isinstance(t, dict) and t.get("id") and not t.get("isCompleted") and not t.get("isDeleted")
    ]


def candidates(get: Callable[..., Any], statuses: list[str], from_ids: set[str]) -> tuple[int, list[dict[str, Any]]]:
    """(rows listed, the matters a FROM person assists, each once: a status can change while the list is read)."""
    listed, out = 0, {}
    for status in statuses:
        for r in paged(get, "/matters", Status=status, IsLead=False):
            listed += 1
            if not isinstance(r, dict) or r.get("isLead") is True or not r.get("id"):
                continue
            on = sorted(set(assisting_ids(r)) & from_ids)
            if not on:
                continue
            mid = str(r["id"]).lower()
            out[mid] = {
                "id": mid,
                "number": str(r.get("number") or ""),
                "status": status,
                "resp": str(r.get("personResponsibleStaffId") or "").lower(),
                "title": str(r.get("title") or ""),
                "clients": [c for c in r.get("clientIds") or [] if isinstance(c, str) and c.strip()],
                "from_on": on,
            }
    return listed, list(out.values())


def read_candidate(get: Callable[..., Any], stub: dict[str, Any], need_lit: bool, from_ids: set[str]) -> dict[str, Any]:
    """The litigation evidence (only when the scope needs it) and the open
    tasks naming a FROM person. Raises on any failed read."""
    rec = dict(stub)
    mid = stub["id"]
    if need_lit:
        vals = _layout_values(get, mid)
        rec["caseNumber"], rec["filed"] = vals.get(CASE_NUMBER), vals.get(FILED)
        rec["fileNames"] = file_names(get, mid)
    on = {t["id"]: [i for i in dict.fromkeys(task_ids(t)) if i in from_ids] for t in open_tasks(get, mid)}
    rec["baseline"] = {tid: people for tid, people in on.items() if people}
    return rec


def _listed(get: Callable[..., Any], root: Path, spec: dict[str, Any], from_ids: set[str]) -> list[dict[str, Any]]:
    """The candidates, listed once per task."""
    root.mkdir(parents=True, exist_ok=True)
    head = root / "listing.json"
    if not head.is_file():
        listed, stubs = candidates(get, spec["statuses"], from_ids)
        dump(head, {"listed": listed, "stubs": stubs})
    return json.loads(head.read_text(encoding="utf-8"))["stubs"]


def _read(
    get: Callable[..., Any], root: Path, stubs: list[dict[str, Any]], need_lit: bool, from_ids: set[str],
    log: Callable[[str], None],
) -> list[dict[str, Any]]:  # fmt: skip
    failed = 0
    for stub in stubs:
        path = root / f"{stub['id']}.json"
        if path.is_file():
            continue
        try:
            dump(path, read_candidate(get, stub, need_lit, from_ids))
        except Exception as exc:  # noqa: BLE001 - counted; the stage fails after the others are read
            failed += 1
            log(f"[select] a matter read raised {type(exc).__name__}")
    if failed:
        raise LitigationFailed(f"read_incomplete: {failed} of {len(stubs)} matters could not be read; resumable")
    return [json.loads((root / f"{s['id']}.json").read_text(encoding="utf-8")) for s in stubs]


def run(
    seat: Any, data: Path, resolved: dict[str, Any], spec: dict[str, Any], rules: Rules, log: Callable[[str], None]
) -> dict[str, Any]:
    """The first run's list: what would move, what the person said to leave, and what is outside the request."""
    get, from_ids, root = getter(seat), set(resolved["from_ids"]), data / "select"
    stubs = _listed(get, root, spec, from_ids)
    found, unresolved, unread = named.resolve(get, spec, stubs)
    left, only = found[named.LEAVE], found[named.KEEP_TO]
    held = any(u["how"] == named.KEEP_TO for u in unresolved)
    asked = [s for s in stubs if not held and s["id"] not in left and (not only or s["id"] in only)]
    recs = _read(get, root, asked, spec["litigation_only"], from_ids, log)
    return {**plan(recs, stubs, found, resolved, spec, rules), "unresolved": unresolved, "unread": unread}


def run_approved(
    seat: Any, data: Path, resolved: dict[str, Any], spec: dict[str, Any], log: Callable[[str], None]
) -> dict[str, Any]:
    """What is on the approved list and still the outgoing person's, and how many are no longer, or newly, theirs."""
    get, from_ids, root = getter(seat), set(resolved["from_ids"]), data / "select"
    stubs = _listed(get, root, spec, from_ids)
    on_list, seen = set(spec["approved"]["cases"]), set(spec["approved"]["seen"])
    recs = _read(get, root, [s for s in stubs if s["id"] in on_list], False, from_ids, log)
    theirs = {s["id"] for s in stubs}
    return {
        **_plan(stubs, recs, {}, []),
        "gone_since": len(on_list - theirs),
        "joined_since": len(theirs - on_list - seen),
    }


def _plan(
    stubs: list[dict[str, Any]], move: list[dict[str, Any]], left: dict[str, int], outside: list[dict[str, Any]]
) -> dict[str, Any]:
    going = {m["id"] for m in move}
    return {
        "matters_read": len(stubs),
        "move": [{k: m[k] for k in ("id", "number", "resp", "from_on", "baseline")} for m in move],
        "left": [{"id": s["id"], "number": s["number"], "index": left[s["id"]]} for s in stubs if s["id"] in left],
        "seen": [s["id"] for s in stubs if s["id"] not in going],
        "outside": outside,
        "from_moved_ids": sorted({i for m in move for i in m["from_on"]}),
        "from_with_cases": sorted({i for s in stubs for i in s["from_on"]}),
    }


def plan(
    recs: list[dict[str, Any]], stubs: list[dict[str, Any]], found: dict[str, dict[str, int]], resolved: dict[str, Any],
    spec: dict[str, Any], rules: Rules,
) -> dict[str, Any]:  # fmt: skip
    """The move list, the cases the person said to leave, and the rest by why each stays and its responsible attorney,
    with the numbers of those the person named."""
    attorneys, left = set(resolved["attorney_ids"]), found[named.LEAVE]
    read = {m["id"]: m for m in recs}

    def stays(s: dict[str, Any]) -> str:
        if s["id"] not in read:
            return NOT_NAMED
        if attorneys and s["resp"] not in attorneys:
            return ATTORNEY
        if spec["litigation_only"] and not rules.is_lit(read[s["id"]]):
            return KIND
        return "" if s["number"] else NO_NUMBER

    move, outside = [], {}
    for s in stubs:
        if s["id"] in left:
            continue
        why = stays(s)
        if not why:
            move.append(read[s["id"]])
            continue
        who = resolved["names"].get(s["resp"], "")
        row = outside.setdefault((why, who), {"why": why, "attorney": who, "n": 0, "named": []})
        row["n"] += 1
        if s["id"] in found[named.KEEP_TO]:
            row["named"].append(s["number"])
    return _plan(stubs, move, left, [outside[k] for k in sorted(outside)])


__all__ = [
    "candidates",
    "open_tasks",
    "plan",
    "read_candidate",
    "run",
    "run_approved",
    "staff_ids",
    "swapped",
    "task_ids",
]
