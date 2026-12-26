"""What a request for a litigation list may hand back: the files its last finished run made, all of them, as they are.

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
from pathlib import Path
from typing import Any

from workrunner_adapters.litigation_sitting import BUILT, sha256


def judge(home: Path, row: dict[str, Any], result: dict[str, Any]) -> tuple[int, str]:
    if not isinstance((row.get("envelope") or {}).get("submitted"), dict):
        return 0, "{}"  # not a request for a list
    given = result.get("files") or []
    if not (home / BUILT).is_file():
        if given:
            return 1, "WRONG: not saved: the list comes from its ready-made run alone, and none was started."
        return 0, "{}"
    built = json.loads((home / BUILT).read_text(encoding="utf-8"))
    if built["ended"] != "finished":
        return 3, f"The list was not made. {built['say']}"
    if sorted(map(_handed, given)) != sorted((f["name"], f["folder_name"], f["sha256"], "") for f in built["files"]):
        return 1, f"WRONG: not saved: what is handed back is not what the run made. {built['say']}"
    return 0, "{}"


def _handed(f: dict[str, Any]) -> tuple[str, str, str, str]:
    path = Path(str(f["path"]))
    return str(f.get("name") or path.name), str(f.get("folder_name") or ""), sha256(path), str(f.get("file_id") or "")


def main(argv: list[str] | None = None) -> int:
    (home,), asked = argv if argv is not None else sys.argv[1:], json.load(sys.stdin)
    code, line = judge(Path(home), asked["row"], asked["result"])
    print(line)
    return code


__all__ = ["judge", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
