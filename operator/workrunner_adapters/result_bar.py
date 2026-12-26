"""THE BAR AT CHECK: no chronology is staged that the bar did not measure (2026-12-21). result_check.run calls it.

WHY. The bar (docs/runbooks/operator/chronology-short-form.md: under 1% of key facts missing, under 1% of sentences
wrong) is measured by the chronology's own ``measure`` step, which only the recipe runs on the workspace
(row_recipe.py, ``row_tools recipe <row> chronology``). On 2026-12-21 the recipe failed, the lead wrote a chronology
freehand, and nothing in the check measured it: it was filed with 41% of sampled key facts missing.

WHICH FILES. A Word file in the firm's short form by its own structure (short_form ``problems``), on any row; on a
row with a medical chronology among its tasks (handover_job ``row_kind`` of each) also a Word file that keeps half the paragraphs of
a finished run's file. Any other Word file (a cover letter beside the chronology) is left to the ordinary checks. A
new version of a live chronology whose changed, added and removed paragraphs are at most :data:`SHARE` of the live
file's is a correction of a delivered chronology and is not held to a run; a larger one is a new chronology and is.

WHAT A CHRONOLOGY TASK DELIVERS. The result must hold a chronology that passes (a file matching a MET run, or such a
correction) whenever it files anything for that task (a PDF, a letter alone, a revision that rewrote it), is a ``new_document``
with no file (the brief's way to end a chronology the recipe could not finish, so SMD hears of it and nothing is
sent), or is a reply whose text carries one (two or more of the short form's section headings). An answer with no
file and no chronology in it (which client is meant, or that it could not be done) passes.

WHAT PASSES. Each such file is the filed Word file of one finished recipe run (its ending ``done <path>``,
``recipe/recipe-<n>/filed/``) whose delivery record (``recipe/recipe-<n>/record.json``, chron_delivery
``record_of``) has a ``bar`` entry for every client and each ``met`` true, none ``checked_by_smd`` (a person's
clearance is not a measurement). The file keeps that run's paragraphs, compared paragraph for paragraph (the same
words as result_check's paragraph diff, result_sweep ``paragraphs``): the lead's corrections, changed and added
paragraphs, at most :data:`SHARE` of the run's, go through result_check's sweep of changed paragraphs with the run's
file as their base; a paragraph of the run's file left out is refused. One run per file: a joint matter needs one
finished, measured run per client's file.

ANOTHER MATTER. A recipe run reads the row's own matter alone (eight/plumbing/cost.py ``elsewhere``). So a chronology for
a task on another matter, and anything else handed back for a chronology's task there, is refused
(``chronology_other_matter``): it is left out, and the reply says so. Without this a run's file of one client's records
could be saved on another's matter. A small correction of a chronology there needs no run and passes, its pages charged
to that matter from what was read of it; but one delivery charges one matter, so it is refused beside a chronology's
work on a different one.

FINDINGS. ``chronology_not_measured`` (no measured run left for the file; the lead cannot fix it when no recipe run
is running and the recipe has failed again after the one retry the brief gives it, or a run on the row ended cleared
or not met), ``chronology_not_the_measured`` (the file is not a measured run's output, or changes more than
:data:`SHARE` of it), ``chronology_entry_removed`` (a paragraph of the run's file left out). Skipped under ``replay``
(a past document has no run). In a rehearsal (row_recipe ``refused``) each is a note: the recipe never runs there.
No name, matter or document is typed in anywhere here.
"""

from __future__ import annotations

import difflib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Sequence
from typing import Any, Protocol

from eight.plumbing.cost import by_task, elsewhere
from packs.law_ca.chronology import short_form
from workrunner_adapters import result_sweep as rs
from workrunner_adapters.result_drafts import word

NOT_MEASURED, NOT_THE_MEASURED, ENTRY_REMOVED, OTHER_MATTER = (
    "chronology_not_measured",
    "chronology_not_the_measured",
    "chronology_entry_removed",
    "chronology_other_matter",
)
CODES = (NOT_MEASURED, NOT_THE_MEASURED, ENTRY_REMOVED, OTHER_MATTER)
#: The kind a medical chronology row is (handover_job ``LANE_KINDS``, chron_layout ``LIBRARY_KIND``).
CHRONOLOGY_KIND = "medical_chronology"
#: The share of a measured file's paragraphs a lead may change or add; a revision of a delivered chronology within it
#: is a correction, not a new chronology.
SHARE = 0.10
SAY = {
    NOT_MEASURED: "The chronology must come from the measured run: start it with your ready-made run tool, and hand back "
    "its file, correcting entries only in place. One written another way is not saved.",
    NOT_THE_MEASURED: "Stage the recipe's own file (recipe/recipe-<n>/filed/) with your corrections, at most a tenth of "
    "its paragraphs changed or added; a chronology written another way is not measured.",
    ENTRY_REMOVED: "Keep every paragraph of the recipe's file: correct an entry in place, never leave one out.",
    OTHER_MATTER: "The ready-made run reads only the request's own matter, and one reply can carry the "
    "chronology of one matter. Leave this file out, say plainly in the reply that it was not made, and name it in `left`.",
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


def _flat_paras(data: bytes | None) -> list[str]:
    """The file's paragraphs a reader sees, in order, by their words: the empty ones are layout."""
    return [
        f"{p.part}|{words}" for p in rs.paragraphs(data or b"") or [] if (words := " ".join(p.text.split()).lower())
    ]


def _diff(base: list[str], now: list[str]) -> tuple[int, int, int]:
    """(paragraphs of ``base`` kept as they are, paragraphs of ``now`` changed or added, paragraphs of ``base`` left
    out)."""
    kept = changed = removed = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, base, now, autojunk=False).get_opcodes():
        if tag == "equal":
            kept += i2 - i1
        elif tag == "replace":
            changed, removed = changed + (j2 - j1), removed + max(0, (i2 - i1) - (j2 - j1))
        elif tag == "insert":
            changed += j2 - j1
        else:
            removed += i2 - i1
    return kept, changed, removed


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
    from workrunner_adapters.row_recipe import ENDING, FOLDER, KIND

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
    lead mistyped, a refusal) leaves the recipe to be run again: ops-monitor's own repeat page stops a loop."""
    from workrunner_adapters import side_run
    from workrunner_adapters.row_recipe import KIND

    if (side_run.holder(home) or ("",))[0] == KIND:
        return True
    if any(not r.met for r in runs(home)):
        return False
    ended = endings(home)
    return not (ended and ended[-1][1].startswith("failed:step_in:"))


def short(data: bytes | None) -> bool:
    """Whether a Word file is in the firm's short form by its own structure (short_form ``problems``)."""
    return data is not None and not short_form.problems(data)


def _best(f: Staged, measured: list[Run]) -> tuple[Run, int, int, int] | None:
    """The run the file keeps most paragraphs of, with (kept, changed or added, left out); None with no run."""
    now = _flat_paras(f.data)
    return max(((r, *_diff(_flat_paras(r.data), now)) for r in measured), key=lambda x: x[1], default=None)


def _small_revision(f: Staged) -> bool:
    """A new version of a live chronology changing at most :data:`SHARE` of its paragraphs: a correction."""
    if not (f.file_id and f.base is not None and (short(f.base) or short(f.data))):
        return False
    base = _flat_paras(f.base)
    _, changed, removed = _diff(base, _flat_paras(f.data))
    return changed + removed <= SHARE * max(len(base), 1)


def _in_reply(message: str) -> bool:
    """Whether a reply's text carries a chronology: two or more of the short form's own section headings as lines."""
    lines = {short_form._key(x) for x in message.splitlines() if x.strip()}
    return sum(short_form._key(h) in lines for h, _ in short_form.SECTIONS) >= 2


def check(
    home: Path, row: dict[str, Any], result: dict[str, Any], files: Sequence[Staged], *, replay: bool = False
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, bytes], bool]:
    """(findings, notes, each matched file's run bytes by its ``src``: the base its corrections are swept against,
    whether the bar was skipped)."""
    from workrunner_adapters.handover_job import row_kind
    from workrunner_adapters.row_recipe import refused

    if replay:
        return [], [], {}, True
    kinds = {task: row_kind(alone) for task, alone in by_task(row).items()}
    on_row = CHRONOLOGY_KIND in kinds.values()
    done = runs(home)
    measured = [r for r in done if r.met]
    out: list[dict[str, Any]] = []
    passed, held, far = False, [], elsewhere(row)
    corrected: list[Staged] = []  # chronologies on another matter
    for f in files:
        theirs = f.task in far and kinds[f.task] == CHRONOLOGY_KIND
        if word(f.name) and _small_revision(f):
            passed = passed or f.task not in far
            corrected += [f] if theirs else []
            continue
        if theirs:
            out.append({"code": OTHER_MATTER, "file": f.name})
            continue
        if not word(f.name):
            continue
        best = _best(f, done)
        # A chronology by its shape, or a file made from a run's (half its paragraphs kept); any other Word file
        # (a cover letter beside the chronology) is left to the ordinary checks.
        if short(f.data) or (on_row and best is not None and best[1] * 2 >= len(_flat_paras(best[0].data))):
            if f.task in far:
                out.append({"code": OTHER_MATTER, "file": f.name})
            else:
                held.append(f)
    # The seat charges a delivery's pages to one matter: this one's when any of its own chronology is here.
    here = any(kinds.get(f.task, CHRONOLOGY_KIND) == CHRONOLOGY_KIND and f.task not in far for f in files)
    on = {t["id"]: t.get("matter_id") for t in row.get("tasks") or []}
    out += [
        {"code": OTHER_MATTER, "file": f.name} for f in corrected if held or here or on[f.task] != on[corrected[0].task]
    ]
    used: set[str] = set()
    bases: dict[str, bytes] = {}
    for f in held:
        best = _best(f, [r for r in measured if r.folder not in used])
        if best is None:
            out.append({"code": NOT_MEASURED, "file": f.name})
            continue
        run, kept, changed, removed = best
        if not kept or changed > SHARE * max(len(_flat_paras(run.data)), 1):
            out.append({"code": NOT_THE_MEASURED, "file": f.name})
            continue
        used.add(run.folder)
        if removed:
            out.append({"code": ENTRY_REMOVED, "file": f.name, "reference": run.folder})
            continue
        bases[f.src] = run.data
        passed = True
    # A chronology task's work delivers a measured chronology: any result that files something for it (a PDF, a letter
    # alone, a revision that rewrote it), a new_document with nothing, or a reply carrying one in its text. An
    # answer with no file (which client, or that it could not be finished) delivers none and passes, and so does
    # other tasks' work alone.
    gave_up = not files and result.get("form") == "new_document"
    # ``here``: a file that names no task of the row's (SMD's own hand finish) may be the chronology's, and is held to it.
    delivers = here or gave_up or _in_reply(str(result.get("message") or ""))
    if on_row and delivers and not passed and not out:
        out.append({"code": NOT_MEASURED})
    # A new_document with no file is the lead's own word that it cannot finish (the brief's ending): SMD's at once.
    fixable = _fixable(home) and not gave_up
    out = [{**x, "say": SAY[x["code"]], "fixable": fixable or x["code"] != NOT_MEASURED} for x in out]
    if refused(home):  # a rehearsal: the recipe never runs there, so the lead's judgment stands
        return [], [{k: v for k, v in x.items() if k != "fixable"} for x in out], {}, False
    return out, [], bases, False


def main(argv: list[str] | None = None) -> int:
    """The bar as a program, for a save that is not result_check's (eight/plumbing/ready_made.py ``accept``): the row's
    home as its argument, ``{row, result, files}`` on its stdin. Exit 0: passed, the chronology's debit printed as JSON.
    1: the lead fixes what is printed; 3: it is SMD's. A crash prints nothing, which is no judgment."""
    from eight.plumbing.files import at
    from workrunner_adapters.handover_job import chronology_record
    from workrunner_adapters.result_check import File

    (where,), asked = argv if argv is not None else sys.argv[1:], json.load(sys.stdin)
    home, row = Path(where), asked["row"]
    files = [
        File(f["path"], Path(f["path"]).read_bytes(), f["name"], file_id=f["file_id"],
             base=Path(f["base"]).read_bytes() if f["base"] else None, task=f.get("task") or "")
        for f in asked["files"]
    ]  # fmt: skip
    found, _notes, bases, _skipped = check(home, row, asked["result"], files)
    # A run's own file is debited whichever task it was handed back for, and a file that names none is any task's.
    # One corrected on another matter is debited from what was read of that matter.
    alone_of, named, far = by_task(row), {f.task for f in files}, elsewhere(row)
    on = {t["id"]: at(home, row, t.get("matter_id") or "") for t in row.get("tasks") or []}
    any_of = bases or named - set(alone_of)
    filed = [(on.get(t, home), a) for t, a in alone_of.items() if t in named or (any_of and t not in far)]
    debit = {} if found else next((d for where, a in filed if (d := chronology_record(where, a))), {})
    if isinstance(debit, str):
        found = [{"code": debit, "say": "the pages read of the matter could not be told.", "fixable": False}]
    for f in found:
        print(f"WRONG: not saved, {f['code']} {f.get('file', '')}: {f['say']}")
    if found:
        return 1 if all(f["fixable"] for f in found) else 3
    print(json.dumps(debit))
    return 0


__all__ = ["CODES", "ENTRY_REMOVED", "NOT_MEASURED", "NOT_THE_MEASURED", "SHARE", "check", "main", "runs", "short"]

if __name__ == "__main__":
    raise SystemExit(main())
