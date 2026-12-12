"""tools/page.py in a drafting run's inputs: one page of the job's own matter, by its file and page number.

    python3 tools/page.py "<file>" <page>

Laid out beside the prepared set (documents/prepared.py) and run by the agent through its no-network python.
It reads only what code prepared for this job: the page's text from text/, or, for a page with no text,
where its picture is in scans/ (a PDF the agent opens with its Read tool at that page). Standard library only:
the walled agent's python has nothing of ours installed.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HEAD = re.compile(r"^=== (?P<file>.+) \| page (?P<page>\d+) ===$", re.M)


def page(root: Path, file: str, number: int) -> str:
    """What the tool prints for one page: its text, where its picture is, or why there is neither."""
    try:
        index = json.loads((root / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "No prepared index is here: this job's matter could not be read."
    entry = next((e for e in index.get("files") or [] if e.get("file") == file), None)
    if entry is None:
        return f"No file named {file!r} is on this matter. index.json lists every file."
    if not 1 <= number <= int(entry.get("pages") or 0):
        return f"{file} has {entry.get('pages') or 0} pages; there is no page {number}."
    if number in entry.get("text") or []:
        text = (root / "text" / f"{file}.txt").read_text(encoding="utf-8")
        marks = list(HEAD.finditer(text))
        for i, m in enumerate(marks):
            if m["file"] == file and int(m["page"]) == number:
                end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
                return text[m.start() : end].rstrip("\n")
    where = (entry.get("scans") or {}).get(str(number))
    if where:
        return f"Page {number} of {file} has no text. Its picture is page {where[1]} of {where[0]}: open that file with the Read tool at that page."
    return f"Page {number} of {file} has no text, and code could not cut its picture."


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[1].isdigit():
        print('usage: python3 tools/page.py "<file>" <page>')
        return 2
    print(page(Path(__file__).resolve().parent.parent, argv[0], int(argv[1])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
