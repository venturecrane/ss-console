"""THE BAR AT CHECK: no chronology is staged that the bar did not measure (2026-12-21). result_check.run calls it.

WHY. The bar (docs/runbooks/operator/chronology-short-form.md: under 1% of key facts missing, under 1% of sentences
wrong) is measured by the chronology's own ``measure`` step, which only the recipe runs on the workspace
(row_recipe.py, ``row_tools recipe <row> chronology``). On 2026-12-21 the recipe failed, the lead wrote a chronology
freehand, and nothing in the check measured it: it was filed with 41% of sampled key facts missing.

WHICH FILES. A Word file in the firm's short form by its own structure (short_form ``problems``), on any row; on a
row with a medical chronology among its tasks (row_home ``row_kind`` of each) also a Word file made from a finished run's file: it keeps
half of that file, or half of it is that file's. Any other Word file (a cover letter beside the chronology) is left to the ordinary checks. A
file with the timeline's own heading in it (:func:`_stands`) is a chronology too, in the short form or not. One without it (an
extract, a letter that quotes entries) is held only when no other file on the request passed: beside one that did, the
Checker judges it from the list code gives. A
new version of a live chronology whose new paragraphs are at most :data:`SHARE` of the shorter of the two
is a correction of a delivered chronology and is not held to a run; a larger one is a new chronology and is.

WHAT A CHRONOLOGY TASK DELIVERS. The result must hold a chronology that passes (a file matching a MET run, or such a
correction) whenever it files anything for that task (a PDF, a letter alone, a revision that rewrote it), is a ``new_document``
with no file (the brief's way to end a chronology the recipe could not finish, so SMD hears of it and nothing is
sent), or is a reply whose text carries one (two or more of the short form's section headings). An answer with no
file and no chronology in it (which client is meant, or that it could not be done) passes.

WHAT PASSES. Each such file is the filed Word file of one finished recipe run (its ending ``done <path>``,
``recipe/recipe-<n>/filed/``) whose delivery record (``recipe/recipe-<n>/record.json``, chron_delivery
``record_of``) has a ``bar`` entry for every client and each ``met`` true, none ``checked_by_smd`` (a person's
clearance is not a measurement). The file is held to that run's, paragraph by paragraph (word_compare ``compared``):
what is new in it, which nobody measured, is at most :data:`SHARE` of the shorter of the two, and at least one of the
run's own timeline entries is still there. A paragraph is new when it was added, or shares little with the one it
replaced: an entry corrected in place is not. What was left out is never refused here: whether the request asked for it is the Checker's to
judge, from the list code gives it. One run per file: a joint matter needs one finished, measured run per client's file.

FINDINGS. ``chronology_not_measured`` (no measured run left for the file; the lead cannot fix it when no recipe run
is running and the recipe has failed again after the one retry the brief gives it, or a run on the row ended cleared
or not met), ``chronology_not_the_measured`` (the file is not a measured run's output, or more than :data:`SHARE`
of it is new). Skipped under ``replay`` (a past document has no run). In a rehearsal (row_recipe ``refused``)
each is a note: the recipe never runs there.
No name, matter or document is typed in anywhere here.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Sequence
from typing import Any, Protocol

from document_deliverables.plumbing.firm import by_task
from packs.law_ca.chronology import short_form
from records_contract import word_compare as wc
from document_deliverables.support.result_drafts import word
from document_deliverables.support.row_home import File, chronology_record, row_kind

NOT_MEASURED, NOT_THE_MEASURED = CODES = ("chronology_not_measured", "chronology_not_the_measured")
#: The kind a medical chronology row is (row_home ``LANE_KINDS``, chron_layout ``LIBRARY_KIND``).
CHRONOLOGY_KIND = "medical_chronology"
#: The share of the paragraphs handed back that may be new, corrected entries apart; a revision of a delivered chronology within it
#: is a correction, not a new chronology.
SHARE = 0.10
TIMELINE = short_form._key("Treatment Timeline")
SAY = {
    NOT_MEASURED: "The chronology must come from the measured run: start it with your ready-made run tool, and hand back "
    "its file, correcting entries only in place. One written another way is not saved.",
    NOT_THE_MEASURED: "Stage the recipe's own file (recipe/recipe-<n>/filed/) with your corrections in place, at most a "
    "tenth of its paragraphs new; a chronology written another way is not measured.",
}


class Staged(Protocol):
    src: str
    name: str
    data: bytes
    file_id: str
    base: bytes | None
    task: str  # the row's task it is for; "" when the result names none


@dataclass
class Run:
    """One finished recipe run: its folder, its filed Word file and whether its record shows the bar met."""

    folder: str
    data: bytes
    met: bool


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _met(folder: Path) -> bool:
    """Whether the run's delivery record has a bar entry for every client and each MET, none cleared by a person."""
    try:
        record = json.loads((folder / "record.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    bars = record.get("bar") if isinstance(record, dict) else None
    return (
        bool(bars)
        and isinstance(bars, list)
        and all(isinstance(b, dict) and b.get("met") is True and b.get("checked_by_smd") is not True for b in bars)
    )


def endings(home: Path) -> list[tuple[Path, str]]:
    """(folder, ending) of every recipe run that ended, oldest first."""
    from document_deliverables.support.row_recipe import ENDING, FOLDER, KIND

    found = [(p, _text(p / ENDING)) for p in (home / FOLDER).glob(f"{KIND}-*") if (p / ENDING).is_file()]
    return sorted(found, key=lambda x: int(x[0].name.split("-")[1]) if x[0].name.split("-")[1].isdigit() else 0)


def runs(home: Path) -> list[Run]:
    """Every finished run's filed Word file, the one its ending names, read from the run's own folder."""
    out = []
    for folder, end in endings(home):
        if not end.startswith("done "):
            continue
        filed = folder / "filed" / Path(end[5:].strip()).name
        if filed.is_file():
            out.append(Run(folder.name, filed.read_bytes(), _met(folder)))
    return out


def _fixable(home: Path) -> bool:
    """Whether the lead can still bring a measured run. Not when a run on the row ended cleared by a person or not
    met (a rerun returns that run), and not when the latest run can no longer be resumed (the route's own
    ``failed:step_in:``). Every other ending (a failed step, a deadline, a seat that did not answer, a name the
    lead mistyped, a refusal) leaves the recipe to be run again: ops-supervisor's own repeat page stops a loop."""
    from document_deliverables.support import side_run
    from document_deliverables.support.row_recipe import KIND

    if (side_run.holder(home) or ("",))[0] == KIND:
        return True
    if any(not r.met for r in runs(home)):
        return False
    ended = endings(home)
    return not (ended and ended[-1][1].startswith("failed:step_in:"))


def short(data: bytes | None) -> bool:
    """Whether a Word file is in the firm's short form by its own structure (short_form ``problems``)."""
    return data is not None and not short_form.problems(data)


def _best(f: Staged, measured: list[Run]) -> tuple[Run, wc.Compared] | None:
    """The run the file keeps most of, then the one it corrects most of; None with no run."""
    return max(((r, wc.compared(r.data, f.data)) for r in measured), key=lambda x: (x[1].kept, x[1].came), default=None)


def _stands(data: bytes) -> bool:
    """Whether a Word file is a chronology of its own: in the short form, or under a heading of the timeline's name."""
    return short(data) or any(short_form._key(p.text) == TIMELINE for p in wc.paragraphs(data) or [])


def _timeline(data: bytes) -> set[tuple[str, int]]:
    """Which paragraphs of a short form are its timeline's entries: those from that heading to the next section's."""
    heads, out, inside = {short_form._key(h) for h, _ in short_form.SECTIONS}, set[tuple[str, int]](), False
    for p in wc.paragraphs(data) or []:
        if (key := short_form._key(p.text)) in heads:
            inside = key == TIMELINE
        elif inside and p.text.strip():
            out.add((p.part, p.n))
    return out


def _made_from(got: wc.Compared, base: bytes) -> bool:
    """Whether what is new in the file, which nobody measured, is at most :data:`SHARE` of it, and it is not a few entries
    of its own under the headings of ``base``, which alone would make that share."""
    entries = _timeline(base)
    own = not got.new or not entries or bool(entries - {(p.part, p.n) for p in got.gone})
    return got.kept > 0 and got.new <= SHARE * min(got.was, got.now) and own


def _small_revision(f: Staged) -> bool:
    """A new version of a live chronology with at most :data:`SHARE` of it new: a correction."""
    if not (f.file_id and f.base is not None and (short(f.base) or short(f.data))):
        return False
    return _made_from(wc.compared(f.base, f.data), f.base)


def _in_reply(message: str) -> bool:
    """Whether a reply's text carries a chronology: two or more of the short form's own section headings as lines."""
    lines = {short_form._key(x) for x in message.splitlines() if x.strip()}
    return sum(short_form._key(h) in lines for h, _ in short_form.SECTIONS) >= 2


def check(
    home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Staged], *, replay: bool = False
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, bytes], bool]:
    """(findings, notes, each matched file's run bytes by its ``src``: the base its corrections are swept against,
    whether the bar was skipped)."""
    from document_deliverables.support.row_recipe import refused

    if replay:
        return [], [], {}, True
    kinds = {task: row_kind(alone) for task, alone in by_task(row).items()}
    on_row = CHRONOLOGY_KIND in kinds.values()
    done = runs(home)
    measured = [r for r in done if r.met]
    out: list[dict[str, Any]] = []
    passed, held = False, list[tuple[bool, int, int, Staged]]()
    for f in (f for f in files if word(f.name)):
        if _small_revision(f):
            passed = True
            continue
        best = _best(f, done)
        # A chronology by its shape, or a file made from a run's, a part of it too; any other Word file
        # (a cover letter beside the chronology) is left to the ordinary checks.
        # One with a timeline of its own is held too where the task is the chronology's, whoever wrote it.
        theirs = kinds.get(f.task, CHRONOLOGY_KIND) == CHRONOLOGY_KIND and _stands(f.data)
        if short(f.data) or (on_row and (theirs or best is not None and best[1].made_from)):
            held.append((not _stands(f.data), -(best[1].kept if best else 0), len(held), f))
    lost: list[dict[str, Any]] = []  # of those only part of a run: findings when nothing else passed
    used: set[str] = set()
    bases: dict[str, bytes] = {}
    for part, _kept, _n, f in sorted(held):  # one of its own takes its run first, then what keeps the most of one
        found = lost if part else out
        best = _best(f, [r for r in measured if r.folder not in used])
        if best is None:
            found.append({"code": NOT_MEASURED, "file": f.name})
            continue
        run, got = best
        if not _made_from(got, run.data):
            found.append({"code": NOT_THE_MEASURED, "file": f.name})
            continue
        used.add(run.folder)
        bases[f.src] = run.data
        passed = True
    out += [] if passed else lost
    # A chronology task's work delivers a measured chronology: any result that files something for it (a PDF, a letter
    # alone, a revision that rewrote it), a new_document with nothing, or a reply carrying one in its text. An
    # answer with no file (which client, or that it could not be finished) delivers none and passes, and so does
    # other tasks' work alone.
    gave_up = not files and result.get("form") == "new_document"
    delivers = (
        # A file that names no task of the row's (SMD's own hand finish) may be the chronology's, and is held to it.
        any(kinds.get(f.task, CHRONOLOGY_KIND) == CHRONOLOGY_KIND for f in files)
        or gave_up
        or _in_reply(str(result.get("message") or ""))
    )
    if on_row and delivers and not passed and not out:
        out.append({"code": NOT_MEASURED})
    # A new_document with no file is the lead's own word that it cannot finish (the brief's ending): SMD's at once.
    fixable = _fixable(home) and not gave_up
    out = [{**x, "say": SAY[x["code"]], "fixable": fixable or x["code"] != NOT_MEASURED} for x in out]
    if refused(home):  # a rehearsal: the recipe never runs there, so the lead's judgment stands
        return [], [{k: v for k, v in x.items() if k != "fixable"} for x in out], {}, False
    return out, [], bases, False


def main(argv: list[str] | None = None) -> int:
    """The bar as a program, for a save that is not result_check's (document_deliverables/coordinator/ready_made.py ``accept``): the row's
    home as its argument, ``{row, result, files}`` on its stdin. Exit 0: passed, the chronology's debit printed as JSON.
    1: the lead fixes what is printed; 3: it is SMD's. A crash prints nothing, which is no judgment."""
    (where,), asked = argv if argv is not None else sys.argv[1:], json.load(sys.stdin)
    home, row = Path(where), asked["row"]
    files = [
        File(f["path"], Path(f["path"]).read_bytes(), f["name"], file_id=f["file_id"],
             base=Path(f["base"]).read_bytes() if f["base"] else None, task=f.get("task") or "")
        for f in asked["files"]
    ]  # fmt: skip
    found, _notes, bases, _skipped = check(home, row, asked["result"], files)
    # A run's own file is debited whichever task it was handed back for, and a file that names none is any task's.
    alone_of, named = by_task(row), {f.task for f in files}
    filed = [alone for t, alone in alone_of.items() if bases or t in named or named - set(alone_of)]
    debit = {} if found else next((d for alone in filed if (d := chronology_record(home, alone))), {})
    if isinstance(debit, str):
        found = [{"code": debit, "say": "the pages read of the matter could not be told.", "fixable": False}]
    for f in found:
        print(f"WRONG: not saved, {f['code']} {f.get('file', '')}: {f['say']}")
    if found:
        return 1 if all(f["fixable"] for f in found) else 3
    print(json.dumps(debit))
    return 0


__all__ = ["CODES", "NOT_MEASURED", "NOT_THE_MEASURED", "SHARE", "check", "main", "runs", "short"]

if __name__ == "__main__":
    raise SystemExit(main())
