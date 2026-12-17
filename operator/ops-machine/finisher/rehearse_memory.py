"""Rehearsal only, never the product: run the lead on a past request with the notes that hold its answer hidden, and
read back which notes the lead opened.

    python3 rehearse_memory.py hide <memory dir> <hide list> <dest dir> <lead-settings.json>
    python3 rehearse_memory.py opened <memory dir> <transcript.jsonl>

``hide`` copies the memory folder to ``dest dir`` without the note files the hide list names, and without the index
lines it gives; the list is a file kept outside the repo (note names carry client references), one entry a line: a
note's file name, or a line of MEMORY.md to drop. It writes ``dest dir``/../lead-settings.json, the lead's settings
with ``autoMemoryDirectory`` set to the copy, and prints its path: run bin/ops-monitor with OPS_LEAD_SETTINGS set to
it. ``opened`` prints each note file the lead read (its Read calls in the transcript) and their count.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

INDEX = "MEMORY.md"


def hide(memory: Path, hide_list: Path, dest: Path, settings: Path) -> Path:
    entries = [x.strip() for x in hide_list.read_text(encoding="utf-8").splitlines() if x.strip()]
    names = {Path(x).name for x in entries if x.endswith(".md") and "/" not in x and " " not in x}
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for f in memory.iterdir():
        if f.is_file() and f.name not in names and f.name != INDEX:
            shutil.copy2(f, dest / f.name)
    index = (memory / INDEX).read_text(encoding="utf-8").splitlines() if (memory / INDEX).exists() else []
    lines = set(entries)
    kept = [x for x in index if x.strip() not in lines and not any(f"({n})" in x for n in names)]
    (dest / INDEX).write_text("\n".join(kept) + "\n", encoding="utf-8")
    out = dest.parent / "lead-settings.json"
    out.write_text(json.dumps(json.loads(settings.read_text()) | {"autoMemoryDirectory": str(dest)}, indent=2) + "\n")
    return out


def opened(memory: Path, transcript: Path) -> list[str]:
    root = str(memory.resolve())
    seen: list[str] = []
    for line in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            msg = json.loads(line).get("message") or {}
        except ValueError:
            continue
        for block in msg.get("content") or [] if isinstance(msg, dict) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Read":
                path = str((block.get("input") or {}).get("file_path") or "")
                if path.startswith(root) and Path(path).name not in seen:
                    seen.append(Path(path).name)
    return seen


def main(argv: list[str]) -> int:
    if len(argv) == 5 and argv[0] == "hide":
        print(hide(Path(argv[1]), Path(argv[2]), Path(argv[3]), Path(argv[4])))
        return 0
    if len(argv) == 3 and argv[0] == "opened":
        got = opened(Path(argv[1]), Path(argv[2]))
        print("\n".join(got + [f"OPENED {len(got)}"]))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
