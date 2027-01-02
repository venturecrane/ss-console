"""What a request may hand back for the litigation lists it asks for: the files the last finished run made for each, all
of them, as they are. On a request the seat keeps as one piece of work, nothing else beside them: it is on the matter
lists are filed to, so other work saved on it would be on the wrong one. Where the request holds tasks, other tasks' files
are not judged here, and a list that stopped holds none of them back.

    python -m document_deliverables.support.litigation_accept <the request's folder>

The ``accept`` of the run that builds the list (document_deliverables/coordinator/ready_made.py): asked on every save and reply, with
``{row, result, files}`` on its stdin. Exit 0: passed, with ``built`` naming the tasks whose files are the run's own, which
alone may go to a matter the agents do not read (document_deliverables/coordinator/finish.py). 1: the Worker puts right what is printed. 3: it is SMD's: the run stopped, on its own checks or on a
limit, and nothing made without it may go out as the list; among tasks, only when there is no other to answer.

It judges the files the Worker named (``result``), byte for byte as the run left them. ``files`` holds copies made for
the save, out of which hidden data was already taken, so their bytes may differ.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from document_deliverables.delivery import save
from document_deliverables.support.litigation_sitting import built, lists_of, sha256
from workspace_broker import handed

WORK_KIND = "litigation"
#: A file handed back, as two are compared: its name, its folder, its bytes, and the client's file it would replace.
Handed = tuple[str, tuple[str, ...], str, str]


def judge(home: Path, row: dict[str, Any], result: dict[str, Any]) -> tuple[int, str]:
    envelope = row.get("envelope") or {}
    if handed.TASKS in envelope:
        return _among_tasks(home, envelope[handed.TASKS], result)
    if not (blocks := envelope.get("submitted")):
        if envelope.get("work_kind") == WORK_KIND:
            return 3, "Nothing was saved or sent: a litigation list was asked for, and the seat settled none to build."
        return 0, "{}"
    known = built(home)
    mine = [known[b["id"]] for b in blocks if b["id"] in known]
    if stopped := [m["say"] for m in mine if m["ended"] != "finished"]:
        return 3, f"The list was not made. {' '.join(stopped)}"
    if len(mine) < len(blocks):
        return 1, "WRONG: not saved: a litigation list this request asks for comes from its ready-made run: start it."
    made = Counter((f["name"], _folder(f), f["sha256"], "") for m in mine for f in m["files"])
    if Counter(map(_handed, result.get("files") or [])) != made:
        said = " ".join(m["say"] for m in mine)
        return 1, f"WRONG: not saved: what is handed back is not what the run made, all of it and nothing else. {said}"
    on = str(row.get("matter_id") or "").lower()  # as the seat keeps the lists' own
    if any(b["envelope"]["file_to_matter_id"] != on for b in blocks):
        return 3, "Nothing was saved or sent: the request is on another matter than the one its lists are filed to."
    return 0, "{}"


def _among_tasks(home: Path, tasks: list[dict[str, Any]], result: dict[str, Any]) -> tuple[int, str]:
    lists, known = lists_of({"tasks": tasks}), built(home)
    if any(t["envelope"] and t["id"] not in known for t in lists):
        return 1, "WRONG: not saved: a litigation list this request asks for comes from its ready-made run: start it."
    none = {"ended": "", "say": "The seat settled none to build.", "files": []}
    ended = {t["id"]: known.get(t["id"], none) for t in lists}
    made = {t: m["files"] for t, m in ended.items() if m["ended"] == "finished"}
    if not made and lists and len(lists) == len(tasks):
        return 3, f"The list was not made. {' '.join(m['say'] for m in ended.values())}"
    alone = tasks[0]["id"] if len(tasks) == 1 else ""  # the one task a file or paper need not name
    named = [(f.get("task") or alone, f) for f in result.get("files") or []]
    given = Counter((t, _handed(f)) for t, f in named if t in ended)
    if given != Counter((t, (f["name"], _folder(f), f["sha256"], "")) for t, files in made.items() for f in files):
        said = " ".join(f"Task {t}: {m['say']}" for t, m in ended.items())
        return 1, f"WRONG: not saved: a list is handed back only as its run made it, all of it. {said}"
    if any((a.get("task") or alone) in ended for a in result.get("attach") or []):
        return 1, "WRONG: not saved: a paper is never a litigation list: give it the task that asks for papers."
    return 0, json.dumps({"built": list(made)})


def _folder(f: dict[str, Any]) -> tuple[str, ...]:
    """Its folder, as a save compares two (document_deliverables/delivery/save.py)."""
    return save.folder_key(f.get("folder_name"))


def _handed(f: dict[str, Any]) -> Handed:
    path = Path(str(f["path"]))
    return str(f.get("name") or path.name), _folder(f), sha256(path), str(f.get("file_id") or "")


def main(argv: list[str] | None = None) -> int:
    (home,), asked = argv if argv is not None else sys.argv[1:], json.load(sys.stdin)
    code, line = judge(Path(home), asked["row"], asked["result"])
    print(line)
    return code


__all__ = ["judge", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
