"""What changed in each Word file, listed by code and judged by the Checker: beside what a ready-made run made, the
client's own copy, and the copy the Checker read before a fix. A change nobody asked for is seen here or by nobody."""

import json
from pathlib import Path
from typing import Any

from workrunner_adapters import result_sweep as sweep

from eight.plumbing import files, ready_made
from eight.plumbing.thread import read_json, whole
from eight.record import Record
from eight.save import keep


def _handed(rec: Record) -> list[dict[str, Any]]:
    given = rec.result().get("files")  # one that is not there is the save's to refuse
    return [f for f in given or [] if isinstance(f, dict) and Path(str(f.get("path"))).is_file()]


def keep_read(rec: Record, step: str) -> None:
    """The files as the Checker read them, set aside once, before ``step`` starts and may change them."""
    kept = rec.home / "read" / f"{step}.json"
    if step not in rec.state["said"] and not kept.exists():
        for n, f in enumerate(given := _handed(rec)):
            keep(kept.with_suffix(f".{n}"), Path(f["path"]).read_bytes())
        whole(kept, json.dumps(given))


def listed(rec: Record, settings: dict[str, Any], step: str) -> list[tuple[str, str]]:
    """The list as the next step is given it, if there is any; ``step``: the one that left the work as it is."""
    kept, out = rec.home / "read" / f"{step}.json", list[str]()
    read = dict(enumerate(read_json(kept, [])))
    made = [p for name in ready_made.declared(settings) for p in rec.home.glob(f"{name}/*/filed/*.docx")]
    for f in _handed(rec):
        path, fid = Path(f["path"]), str(f.get("file_id") or "")
        runs = [c for p in made if (c := sweep.compared(p.read_bytes(), path.read_bytes())).kept * 2 >= c.now > 0]
        beside = {"what the ready-made run made": max(runs, key=lambda c: c.kept, default=None)}
        same = [n for n, was in read.items() if was["path"] == f["path"] or fid and was.get("file_id") == fid]
        old = same[0] if same else None
        was = {"the client's own copy": files.fetched(rec.home, fid),
               "the copy the Checker read": None if old is None else kept.with_suffix(f".{old}")}  # fmt: skip
        beside |= {what: sweep.compared(p.read_bytes(), path.read_bytes()) for what, p in was.items() if p}
        for what, c in beside.items():
            out += [f"{path}, beside {what}:", *(c.lines() or ["nothing changed"])] if c and c.was + c.now else []
        out += [f"{path}: a file the Checker has not read"] if read and read.pop(old, None) is None else []
    out += [f"{was['path']}: handed back before the fix, and not now" for was in read.values()]
    whole(at := rec.home / "read" / "changes.txt", "\n".join(out) + "\n")
    return [("What changed, listed by code", f"Read every line of {at}: {len(out)} lines.")] if out else []
