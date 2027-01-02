"""The papers of the matter's file that the one reply carries, as the Worker names them under ``attach``. What may go is
the seat's to say, here before the reply is kept and again as it is sent: no rule of it is written here."""

from pathlib import Path
from typing import Any

from document_deliverables.matter_file import files
from document_deliverables.plumbing import Row, Seat
from document_deliverables.seat import ops
from document_deliverables.delivery.save import asked

ELSE = "If you cannot put that right, leave it out, say so in the reply and where it sits in the file."


def task_of(on: dict[str, str], f: dict[str, Any], what: str, wrong: list[str]) -> str:
    """The task a file or paper is for, as it names it or the request's only one: its matter comes from the row's."""
    task = "" if "" in on else str(f.get("task") or (next(iter(on)) if len(on) == 1 else ""))
    if task not in on:
        wrong.append(f"{what} names no task of this request: give as its `task` one of {', '.join(on)}.")
    elif not on[task]:
        wrong.append("no matter is set: find it with `cases`, then set it with `matter`.")
    return task


def readied(home: Path, seat: Seat, row: Row, given: Any, wrong: list[str]) -> list[dict[str, str]]:
    """Each paper at the sha256 of the copy fetched, for the reply's record; a line in ``wrong`` for each that cannot go."""
    if not given:
        return []
    if "attach" not in row.supports:  # an older seat, or a person it may not send papers to
        wrong.append(f"the Operator cannot attach papers to this reply. {ELSE}")
        return []
    papers, on = [], {t["id"]: t["matter_id"] or "" for t in row.raw["tasks"]}
    for a in given if isinstance(given, list) else [given]:
        fid = str(a.get("file_id") or "") if isinstance(a, dict) else ""
        if copy := files.fetched(home, fid):
            paper = {"file_id": fid, "pages": str(a.get("pages") or ""), "sha256": files._sha(copy)}
            papers.append({**paper, "task": task_of(on, a, copy.name, wrong)})
        else:
            wrong.append(f"{fid or 'a paper with no file_id'} cannot be attached: `fetch` it first, by its id. {ELSE}")
    got: ops.Answer = ops.handed_attach(seat, owed_id=row.owed_id, attach=papers) if papers else {"ok": True}
    if not (refused := got.get("refused")):
        asked(got)
    for no in refused or []:
        copy = files.fetched(home, str(no.get("file_id") or ""))
        wrong.append(f"{copy.name if copy else 'the papers'} cannot be attached: {no.get('say')}. {ELSE}")
    return papers
