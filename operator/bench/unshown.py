"""Which of the control's own checks a saved case cannot be judged by, because the case lacks what they read.

A check is never told here by its name. Each is run alone, on a copy of the row home, and belongs with a gap of the
case when the gap is what stops it or what its finding turns on:

- it says that very input is not there (``FAULTS``), or asks the matter for something the case did not keep;
- its finding is another one once the unknown thing is filled in with anything at all (``VARIED``);
- the reply speaks of a file this case does not have, or was not kept, and the check reads the reply;
- it sends the work back, and would not had the older route written down one thing it never did (``NEVER_KEPT``): the
  paper the document began as, which the bench took to be the only one laid; the thread's words that name the folder;
  which filed PDF a reading of its pages belongs to, where the row has readings kept for bytes that are not those filed
  (the filing may write a PDF anew). Such a finding proves nothing of the work. One that
  stands whatever that thing was is a failure. ``python -m bench why`` tells them apart (bench/why.py).

The Supervisor judges the whole of the work, and would call right work wrong for a request it was not shown, so it is
asked only of a case that has everything but the paper the work began as, which its folder may lack by design.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bench.case import HOME, Case, read_json
from bench.ports import CaseMail, CasePractice
from bench.saved_row import OLD, THREAD, page_count, read
from bench.saved_row import REQUEST as REQUEST_FILE
from control import checklist as cl
from control import checklist_run as cr
from control.ports import Clock, Ports
from control.reasoners.scripted import Scripted
from workrunner_adapters import result_check
from workrunner_adapters.result_cites import FILED, filed_key

SUPERVISOR = "supervisor"
NO_READ, NO_ANSWER = "no_saved_read", "no_saved_answer"
REQUEST, PROFILE, STARTING, FOLDER = "request_text", "profile_lines", "starting_example", "folder_path"
REPLY_NAMES_ANOTHER, REPLY = "reply_names_a_file_filed_before", "reply_text"
BASE = "revised_file"
START_GUESSED, ASKED, READINGS = "starting_example_was_guessed", "folder_words_of_the_thread", "page_readings"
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


def _a_base(home: Path) -> None:
    """As if the file each new version replaces had been fetched, and was some other copy of the same paper."""
    result = read_json(home / "result.json")
    for f in result["files"]:
        if f.get("revises") and not f.get("base_sha256"):
            f["base_sha256"], path = "0" * 64, Path(f["path"])
            copy = home / "case-files" / "files" / f"{f['revises']} copy{path.suffix}"
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(path.read_bytes())
    (home / "result.json").write_text(json.dumps(result), encoding="utf-8")


VARIED: dict[str, Callable[[Path], None]] = {STARTING: _a_start, FOLDER: _a_folder, BASE: _a_base}


def _as_itself(home: Path) -> None:
    """The record as if every new document had begun as a paper laid out just as it is."""
    result, build = read_json(home / "result.json"), read_json(home / "build.json")
    paths = {f["name"]: str(Path(f["path"]).relative_to(home.resolve())) for f in result["files"]}
    for f in build["files"]:
        if f.get("starting"):
            f["starting"] = paths[f["name"]]
    (home / "build.json").write_text(json.dumps(build), encoding="utf-8")


def _asked_there(home: Path) -> None:
    """As if the thread had named each new file's folder."""
    result, said = read_json(home / "result.json"), []
    new = [f for f in result["files"] if not f.get("revises") and isinstance(f.get("folder"), dict)]
    for f in new:
        where = f["folder"]
        words = f"Please file this in {str(where.get('path') or where.get('id') or '').rpartition('/')[2]}"
        where["asked"] = words
        said.append(words)
    (home / "result.json").write_text(json.dumps(result), encoding="utf-8")
    (home / THREAD).parent.mkdir(parents=True, exist_ok=True)
    with (home / REQUEST_FILE).open("a", encoding="utf-8") as request:
        request.write("\n".join(["", *said, ""]))


def in_prepared(home: Path, data: bytes) -> list[str]:
    """What the prepared matter holds of a PDF's pages, as the older route's check found it by the PDF's bytes."""
    prepared = result_check.prepared(home)
    entries = prepared.files.items() if prepared else ()
    same = (name for name, e in entries if e.get("sha256") == hashlib.sha256(data).hexdigest())
    return next((prepared.pages(name) for name in same if prepared), [])


def of_other_bytes(home: Path, shas: Iterable[str]) -> int:
    """How many PDFs the row has readings for that are none of these files."""
    ours = {filed_key(s) for s in shas}
    return sum(p.name not in ours for p in (home / "pages").glob(f"{FILED}*"))


def _all_read(home: Path) -> None:
    """As if every page of every filed PDF had been read, and each reading named the matter's clients. A page that has
    a reading in the prepared matter was read, and the row says so: whoever does not look there is not helped."""
    held = read(home / "case-files" / "clients.json", [])
    names = [str(c.get("name") or "") for c in held if isinstance(c, dict)] if isinstance(held, list) else []
    for f in read_json(home / "result.json")["files"]:
        data = Path(f["path"]).read_bytes()
        if data[:5] != b"%PDF-":
            continue
        kept = home / "pages" / filed_key(hashlib.sha256(data).hexdigest())
        kept.mkdir(parents=True, exist_ok=True)
        had = in_prepared(home, data)
        for n in range(1, page_count(Path(f["path"])) + 1):
            if n <= len(had) and had[n - 1].strip():
                continue
            (kept / f"{n}.txt").write_text(f"This page was read. {'. '.join(names)}.", encoding="utf-8")


@dataclass(frozen=True)
class Never:
    """What the older route never wrote down, or deleted: whether this case lacks it, and the row home as if not."""

    lacks: Callable[[Case], bool]
    vary: Callable[[Path], None]


def _source(case: Case, name: str) -> Any:
    return case.document.sources.get(name) if case.document else None


def _no_folder_words(case: Case) -> bool:
    assert case.document is not None
    return REQUEST in case.document.gaps or bool(_source(case, "folders_known_by_id_alone"))


def _readings_of_others(case: Case) -> bool:
    home = case.folder / HOME
    return of_other_bytes(home, (sha for _, sha in case.stub_files)) > 0


NEVER_KEPT = {
    START_GUESSED: Never(lambda c: _source(c, STARTING) == "one_laid", _as_itself),
    ASKED: Never(_no_folder_words, _asked_there),
    READINGS: Never(_readings_of_others, _all_read),
}


def sends_back(said: Any) -> bool:
    return isinstance(said, list) and any(f.status == "broken" for f in said)


def never_kept(case: Case) -> dict[str, Never]:
    """Those of :data:`NEVER_KEPT` this case lacks; none of the control's own rows, which record them all."""
    assert case.document is not None
    return {n: v for n, v in NEVER_KEPT.items() if case.document.route == OLD and v.lacks(case)}


def alone(row: cl.Property, case: Case, home: Path, clock: Clock) -> tuple[Any, bool]:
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
    said = {r.id: alone(r, case, home, clock) for r in rows}
    for r in rows:
        what, missing = said[r.id]
        gap = FAULTS.get(what) if isinstance(what, str) else None
        if gap in gaps:
            out.setdefault(str(gap), set()).add(r.id)
        elif missing:
            out.setdefault(NO_READ, set()).add(r.id)
        elif r.reply and (unread := next((g for g in (REPLY_NAMES_ANOTHER, REPLY) if g in gaps), None)):
            out.setdefault(unread, set()).add(r.id)
    for gap in sorted(gaps & set(VARIED)):
        home = lay(gap)
        VARIED[gap](home)
        turned = {r.id for r in rows if r.check == cl.CODE and alone(r, case, home, clock)[0] != said[r.id][0]}
        if turned:
            out[gap] = turned
    back = [r for r in rows if r.check == cl.CODE and r.id not in ids(out) and sends_back(said[r.id][0])]
    for name, never in never_kept(case).items() if back else ():
        home = lay(name)
        never.vary(home)
        if cleared := {r.id for r in back if clean(alone(r, case, home, clock))}:
            out[name] = cleared
    for gap in sorted(gaps - {STARTING})[:1]:
        out.setdefault(gap, set()).add(SUPERVISOR)
    return out


def clean(got: tuple[Any, bool]) -> bool:
    """The check ran to its end and sends nothing back."""
    said, missing = got
    return isinstance(said, list) and not missing and not sends_back(said)


def ids(unshown: Unshown) -> set[str]:
    return {i for some in unshown.values() for i in some}


def without(listed: cl.Checklist, gone: Iterable[str]) -> cl.Checklist:
    """The Checklist less these checks. Its own version and sha256 stay: it is the same list, read in part."""
    left = set(gone)
    return cl.Checklist(listed.version, tuple(p for p in listed.properties if p.id not in left), listed.sha256)


def told(unshown: Unshown) -> str:
    """``not_shown:<why>=<id>,<id>;<why>=...``"""
    return "not_shown:" + ";".join(f"{why}={','.join(sorted(some))}" for why, some in sorted(unshown.items()))


__all__ = [
    "in_prepared",
    "of_other_bytes",
    "NO_ANSWER",
    "NO_READ",
    "SUPERVISOR",
    "Unshown",
    "alone",
    "clean",
    "found",
    "ids",
    "never_kept",
    "sends_back",
    "told",
    "without",
]
