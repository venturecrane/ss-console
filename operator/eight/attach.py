"""The papers of the matter's file that the one reply carries, as the Worker names them under ``attach``. What may go is
the seat's to say, here before the reply is kept and again as it is sent: no rule of it is written here."""

from pathlib import Path
from typing import Any

from eight.plumbing import Row, Seat, files, ops
from eight.save import asked

ELSE = "If you cannot put that right, leave it out, say so in the reply and where it sits in the file."


def task_of(row: Row, f: dict[str, Any], what: str, wrong: list[str]) -> dict[str, str]:
    """The task a file or paper is for, as it names it or the request's only one, and its matter, from the row."""
    on = {t["id"]: t["matter_id"] or "" for t in row.raw["tasks"]}
    task = "" if "" in on else str(f.get("task") or (next(iter(on)) if len(on) == 1 else ""))
    if task not in on:
        wrong.append(f"{what} names no task of this request: give as its `task` one of {', '.join(on)}.")
    elif not on[task]:
        wrong.append(f"{what}: {files.NO_MATTER}")
    return {"task": task, "matter_id": on.get(task, "")}


def readied(home: Path, seat: Seat, row: Row, given: Any, wrong: list[str]) -> list[dict[str, str]]:
    """Each paper at the sha256 of the copy fetched, for the reply's record; a line in ``wrong`` for each that cannot go."""
    if not given:
        return []
    if "attach" not in row.supports:  # an older seat, or a person it may not send papers to
        wrong.append(f"the Operator cannot attach papers to this reply. {ELSE}")
        return []
    papers, called = [], dict[str, str]()
    for a in given if isinstance(given, list) else [given]:
        fid = str(a.get("file_id") or "") if isinstance(a, dict) else ""
        of = task_of(row, a if fid else {}, fid or "a paper with no file_id", wrong)
        if copy := files.fetched(files.at(home, row.raw, of["matter_id"]), fid):
            paper = {"file_id": fid, "pages": str(a.get("pages") or ""), "sha256": files._sha(copy)}
            papers.append({**paper, "task": of["task"]})
            called[fid] = copy.name
        else:
            wrong.append(f"{fid or 'a paper with no file_id'} cannot be attached: `fetch` it for its task. {ELSE}")
    got: ops.Answer = ops.handover_attach(seat, owed_id=row.owed_id, attach=papers) if papers else {"ok": True}
    if not (refused := got.get("refused")):
        asked(got)
    for no in refused or []:
        wrong.append(f"{called.get(str(no.get('file_id')), 'the papers')} cannot be attached: {no.get('say')}. {ELSE}")
    return papers
