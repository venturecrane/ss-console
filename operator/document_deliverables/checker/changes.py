"""What code lists and the Checker judges: what changed in each Word file, beside what a ready-made run made and the
client's own copy, or after a fix beside the copy the Checker read; each fetched paper with pages nobody read; and each
total that code cannot vouch for."""

import json
import re
from pathlib import Path
from typing import Any

from records_contract import left_out
from records_contract.money import total_wrong
from records_contract.word_compare import compared, made_from, text_of
from document_deliverables.matter_file.papers import hidden

from document_deliverables.coordinator.asks import RIGHT, verdict
from document_deliverables.library import reading
from document_deliverables.matter_file import files
from document_deliverables.plumbing import CASE_FILES
from document_deliverables.coordinator import ready_made
from document_deliverables.coordinator.thread import read_json, whole
from document_deliverables.coordinator.record import Record
from document_deliverables.delivery.save import keep

#: The Checker's line on one rule for one paper (asks.py ``RULE``): its id, a mark, and where it looked.
MARKED = re.compile(r"^[^\w\n]*(?:\d+[.)][^\w\n]*)?(?:(?:WRONG|COULD BE BETTER)[^\w\n]+)?RULE[^\w\n]+(\w+)[^\w\n]+"
                    r"(FOLLOWED|NOT FOLLOWED|DOES NOT APPLY)\b[^\w\n]*\w", re.M)  # fmt: skip


def parts(rec: Record, step: str) -> list[str]:
    """The step's words, each message by itself."""
    return rec.state.get("parts", {}).get(step) or [rec.state["said"][step]]


def says(rec: Record, step: str) -> bool | None:
    """Whether the step's one message passes the work: not where it lists a finding WRONG (at a check of a fix it may be
    quoting), marks a stated rule NOT FOLLOWED or ends so. None: no verdict, which the look at rules alone may leave out."""
    said, first = rec.state["said"][step], not step.startswith("confirm")
    if (first and re.search(r"^(?:[\s>*`_#+•-]|\d+[.)])*WRONG\b", said, re.M)) or rules(rec, [said])[1]:
        return False
    return {"verdict: wrong": False, RIGHT: True}.get(verdict(said), step.startswith("rules") or None)


def rules(rec: Record, said: list[str]) -> tuple[list[str], list[str]]:
    """Of the rules laid out for the work: those with fewer lines, in any one message, than papers of a kind they were laid
    for, or with none where no paper's kind was laid, and those a person stated that any line marks NOT FOLLOWED."""
    chose = [(c, c.get("kind") == reading.slot(f.get("kind"))) for f in _handed(rec) for c in rec.chosen([f])]
    chose = chose or [(c, False) for c in rec.chosen([])]  # an answer with no document is held to what was laid
    laid = {r: how for c, _own in chose for r, how in (c.get("rules") or {}).items()}
    owed = [r for c, own in chose if own for r in c.get("rules") or {}] if any(own for _c, own in chose) else [*laid]
    marks = [[(rid.casefold(), mark) for rid, mark in MARKED.findall(m)] for m in said]
    broken = [r for r, how in laid.items() if how == "stated" and any((r, "NOT FOLLOWED") in m for m in marks)]
    return [r for r in laid if max(sum(r == rid for rid, _mark in m) for m in marks) < owed.count(r)], broken


def _handed(rec: Record) -> list[dict[str, Any]]:
    given = rec.result().get("files")  # one that is not there is the save's to refuse
    return [f for f in given or [] if isinstance(f, dict) and Path(str(f.get("path"))).is_file()]


def keep_read(rec: Record, step: str) -> None:
    """The work as the Checker read it, set aside once, before ``step`` starts and may change it."""
    kept = rec.home / "read" / f"{step}.json"
    if step not in rec.state["said"] and not kept.exists():
        for n, f in enumerate(given := _handed(rec)):
            keep(kept.with_suffix(f".{n}"), Path(f["path"]).read_bytes())
        whole(kept, json.dumps({"files": given, "totals": _totals(rec), "unread": files.not_read(rec.home)}))


def listed(rec: Record, settings: dict[str, Any], step: str) -> list[tuple[str, str]]:
    """The list as the next step is given it, if there is any; ``step``: the one that left the work as it is."""
    kept, out = rec.home / "read" / f"{step}.json", list[str]()
    read = read_json(kept, {})  # after a fix: what the Checker has judged is not put to it again
    left = dict(enumerate(read.get("files", [])))
    made = [p for name in ready_made.declared(settings) for p in rec.home.glob(f"{name}/*/filed/*.docx") if not read]
    # Handed back as the fetched copy itself, it is put beside the client's own words again after the fix.
    again = {Path(was["path"]).resolve() for was in left.values()}
    theirs = list((rec.home / files.AS_FETCHED).glob("*"))
    theirs = [p for p in theirs if not read or (rec.home / CASE_FILES / p.name).resolve() in again]
    spare = set(made)
    for f in _handed(rec):
        path, fid = Path(f["path"]), str(f.get("file_id") or "")
        runs = made_from(now := path.read_bytes(), made)
        spare -= {p for c, p in runs if p == runs[0][1] or c.kept * 2 >= c.was}  # an earlier try of the same run too
        near = [p for c, p in made_from(now, theirs) if c.came * 2 >= max(c.was, c.now)]  # not a caption alone
        own = [p for p in theirs if fid and p.name.startswith(f"{fid} ")] or near
        same = [n for n, was in left.items() if was["path"] == f["path"] or fid and was.get("file_id") == fid]
        beside = [("what the ready-made run made", p) for _c, p in runs[:1]]
        beside += [("the client's own copy", p) for p in own]
        beside += [("the copy the Checker read", kept.with_suffix(f".{n}")) for n in same[:1] if left.pop(n)]
        for what, p in beside:
            if lines := compared(p.read_bytes(), now).listed():
                out += [f"{path}, beside {what} ({p}): {lines[0]}", *lines[1:]]
        out += [] if read else left_out.owed(f, rec.home, rec.work)
        out += [f"{path}: a file the Checker has not read"] if read and not same else []
        out += hidden.listed(rec.home, path, kept.with_suffix(f".{same[0]}") if same else None)
    out += [f"{was['path']}: handed back before the fix, and not now" for was in left.values()]
    out += [f"{p}: made by a ready-made run, and not handed back" for p in sorted(spare)]
    acts = re.findall(r"\[act [^\]]+\]", str(rec.result().get("acts_done")))
    out += [f"ACT marked done by the Worker, its line will not be sent: {tag}" for tag in acts]
    judged = {files.paper_of(x) for x in read.get("unread", [])}  # by its paper: the fix may have read a page
    out += [x for x in files.not_read(rec.home) if files.paper_of(x) not in judged]
    stood = read.get("totals", [])
    out += [x + " Unchanged by the fix: still WRONG if you found it WRONG." * (x in stood) for x in _totals(rec)]
    whole(at := rec.home / "read" / "changes.txt", text := "\n".join(out) + "\n")
    return [("What code lists for you", f"Read every line of {at}: {text.count(chr(10))} lines.")] if out else []


def _totals(rec: Record) -> list[str]:
    """Each total the Worker lists that does not come to its parts, or is not found where it is said to be."""
    given, out = rec.result().get("totals") or [], list[str]()
    papers = dict[str, str]()
    for f in _handed(rec):
        papers |= dict.fromkeys((Path(str(f.get("name"))).stem, Path(f["path"]).stem, f["path"]), f["path"])
    for t in given if isinstance(given, list) else [given]:
        at = t if isinstance(t, dict) else {"total": t}
        where = str(at.get("where") or "")
        if paper := papers.get(where) or papers.get(Path(where).stem):  # only a document handed back, never a draft
            words = text_of(Path(paper).read_bytes()) or None  # no Word file: its parts alone are added up
        else:
            words = str(rec.result().get("message")) if "reply" in where.lower() else ""
        if no := total_wrong(at.get("total"), at.get("parts"), words):
            out.append(f"TOTAL {at.get('total')} in {where or 'no place'}: {no}.")
    return out
