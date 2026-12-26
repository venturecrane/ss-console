"""What a request for a litigation list may hand back: the files its last finished run made for every list it asks for,
all of them, as they are, and nothing else: the request is on the matter lists are filed to, so other work saved on it
would be on the wrong one.

    python -m workrunner_adapters.litigation_accept <the request's folder>

The ``accept`` of the run that builds the list (eight/plumbing/ready_made.py): asked on every save and reply, with
``{row, result, files}`` on its stdin. Exit 0: passed, as every other kind of request is (``{}``: nothing to add to the
reply's record). 1: the Worker puts right what is printed. 3: it is SMD's: the run stopped, on its own checks or on a
limit, and nothing made without it may go out as the list.

It judges the files the Worker named (``result``), byte for byte as the run left them. ``files`` holds copies made for
the save, out of which hidden data was already taken, so their bytes may differ.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from eight import save
from workrunner_adapters.litigation_sitting import built, sha256

LANE = "litigation"
#: A file handed back, as two are compared: its name, its folder, its bytes, and the client's file it would replace.
Handed = tuple[str, tuple[str, ...], str, str]


def judge(home: Path, row: dict[str, Any], result: dict[str, Any]) -> tuple[int, str]:
    envelope = row.get("envelope") or {}
    if not (blocks := envelope.get("submitted")):
        if envelope.get("lane") == LANE:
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


def _folder(f: dict[str, Any]) -> tuple[str, ...]:
    """Its folder, as a save compares two (eight/save.py)."""
    return save._key(f.get("folder_name"))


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
