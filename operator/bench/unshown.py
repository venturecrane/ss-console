"""Which of the control's own checks a saved case cannot be judged by, because the case lacks what they read.

A check is never told here by its name. Each is run alone, on a copy of the row home, and belongs with a gap of the
case when the gap is what stops it or what its finding turns on:

- it says that very input is not there (``FAULTS``), or asks the matter for something the case did not keep;
- its finding is another one once the unknown thing is filled in with anything at all (``VARIED``);
- the reply speaks of a file this case does not have, and the check reads the reply.

The Supervisor judges the whole of the work, and would call right work wrong for a request it was not shown, so it is
asked only of a case that has everything but the paper the work began as, which its folder may lack by design.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from bench.case import Case, read_json
from bench.ports import CaseMail, CasePractice
from control import checklist as cl
from control import checklist_run as cr
from control.ports import Clock, Ports
from control.reasoners.scripted import Scripted

SUPERVISOR = "supervisor"
NO_READ, NO_ANSWER = "no_saved_read", "no_saved_answer"
REQUEST, PROFILE, STARTING, FOLDER = "request_text", "profile_lines", "starting_example", "folder_path"
REPLY_NAMES_ANOTHER = "reply_names_a_file_filed_before"
#: What a check says when the control finds the input is not there, and the gap that is.
FAULTS = {"no_request_text": REQUEST, "unreadable:profile_lines": PROFILE}

Unshown = dict[str, set[str]]  # by why, each check's id


def _a_start(home: Path) -> None:
    """The record as if every drafted file had begun as the first paper of its shelf."""
    build = read_json(home / "build.json")
    for f in build["files"]:
        if f.get("examples") or f.get("base"):
            f["starting"] = (f.get("examples") or [f.get("base")])[0]
    (home / "build.json").write_text(json.dumps(build), encoding="utf-8")


def _a_folder(home: Path) -> None:
    result = read_json(home / "result.json")
    for f in result["files"]:
        if not f.get("revises") and not f.get("folder"):
            f["folder"] = {"id": "any-folder"}
    (home / "result.json").write_text(json.dumps(result), encoding="utf-8")


VARIED: dict[str, Callable[[Path], None]] = {STARTING: _a_start, FOLDER: _a_folder}


def _alone(row: cl.Property, case: Case, home: Path, clock: Clock) -> tuple[Any, bool]:
    """(what the check finds, or the words of its fault; whether it asked for what the case did not keep)."""
    practice = CasePractice(case.folder, clock, home.parent)
    ports = Ports(practice, CaseMail(case, clock, home.parent), Scripted([], clock), clock)
    ctx, runs = cr.load_work(home, ports, read_json(home / "row.json")), cl.built(row)
    try:
        said = runs(ctx, row) if row.check == cl.CODE else runs(ctx, row, ()) if runs else None  # type: ignore[misc]
    except Exception as exc:  # noqa: BLE001 - whatever else is wrong with it, the run itself will say
        said = str(exc) if isinstance(exc, cr.Fault) else type(exc).__name__
    return said, bool(practice.missing)


def found(case: Case, lay: Callable[[str], Path], listed: cl.Checklist, clock: Clock) -> Unshown:
    """``lay``: a fresh copy of the case's row home, under a name of its own."""
    assert case.document is not None
    gaps, out = set(case.document.gaps), Unshown()
    rows = [r for r in listed.properties if r.when not in (cl.READING, cl.ACTED) and cl.built(r) is not None]
    home = lay("as-saved")
    said = {r.id: _alone(r, case, home, clock) for r in rows}
    for r in rows:
        what, missing = said[r.id]
        gap = FAULTS.get(what) if isinstance(what, str) else None
        if gap in gaps:
            out.setdefault(str(gap), set()).add(r.id)
        elif missing:
            out.setdefault(NO_READ, set()).add(r.id)
        elif r.reply and REPLY_NAMES_ANOTHER in gaps:
            out.setdefault(REPLY_NAMES_ANOTHER, set()).add(r.id)
    for gap in sorted(gaps & set(VARIED)):
        home = lay(gap)
        VARIED[gap](home)
        turned = {r.id for r in rows if r.check == cl.CODE and _alone(r, case, home, clock)[0] != said[r.id][0]}
        if turned:
            out[gap] = turned
    for gap in sorted(gaps - {STARTING})[:1]:
        out.setdefault(gap, set()).add(SUPERVISOR)
    return out


def ids(unshown: Unshown) -> set[str]:
    return {i for some in unshown.values() for i in some}


def without(listed: cl.Checklist, gone: Iterable[str]) -> cl.Checklist:
    """The Checklist less these checks. Its own version and sha256 stay: it is the same list, read in part."""
    left = set(gone)
    return cl.Checklist(listed.version, tuple(p for p in listed.properties if p.id not in left), listed.sha256)


def told(unshown: Unshown) -> str:
    """``not_shown:<why>=<id>,<id>;<why>=...``"""
    return "not_shown:" + ";".join(f"{why}={','.join(sorted(some))}" for why, some in sorted(unshown.items()))


__all__ = ["NO_ANSWER", "NO_READ", "SUPERVISOR", "Unshown", "found", "ids", "told", "without"]
