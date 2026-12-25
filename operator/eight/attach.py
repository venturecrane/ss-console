"""The papers of the matter's file that the one reply carries, as the Worker names them under ``attach``. What may go is
the seat's to say, here before the reply is kept and again as it is sent: no rule of it is written here."""

from pathlib import Path
from typing import Any

from eight.plumbing import Row, Seat, files, ops
from eight.save import asked

ELSE = "If you cannot put that right, leave it out, say so in the reply and where it sits in the file."


def readied(home: Path, seat: Seat, row: Row, given: Any, wrong: list[str]) -> list[dict[str, str]]:
    """Each paper at the sha256 of the copy fetched, for the reply's record; a line in ``wrong`` for each that cannot go."""
    if not given:
        return []
    if "attach" not in row.supports:  # an older seat, or a person it may not send papers to
        wrong.append(f"the Operator cannot attach papers to this reply. {ELSE}")
        return []
    papers = []
    for a in given if isinstance(given, list) else [given]:
        a = a if isinstance(a, dict) else {}
        fid = str(a.get("file_id") or "")
        if copy := files.fetched(home, fid):
            papers.append({"file_id": fid, "pages": str(a.get("pages") or ""), "sha256": files._sha(copy)})
        else:
            wrong.append(f"{fid or 'a paper with no file_id'} cannot be attached: `fetch` it first, by its id. {ELSE}")
    got: ops.Answer = ops.handover_attach(seat, owed_id=row.owed_id, attach=papers) if papers else {"ok": True}
    if not (refused := got.get("refused")):
        asked(got)
    for no in refused or []:
        copy = files.fetched(home, str(no.get("file_id") or ""))
        wrong.append(f"{copy.name if copy else 'the papers'} cannot be attached: {no.get('say')}. {ELSE}")
    return papers
