"""What delivery took out of an old row and can still be read from what the workspace kept, for bench/save.py.

THE PROFILE LINES are the rules the row's lead was laid: ``library/<kind>/rules.txt`` (workrunner_adapters/firm_rules.py
writes it), the part that is that kind's own. Rules under its other heads, another kind's and those nobody can say
whose they are, were told to the lead apart and are not taken. A row laid no rules has no lines, and that is a fact. A
``rules.txt`` that says it was not read whole is a gap.

THE REQUEST is in no file of the workspace once its row is delivered. The card the monitor wrote (``~/inbox``) holds
none of the client's words, by its writer (ops-machine/bin/ops-workrunner-run ``hand_work_task``). But the row's lead
opened ``inputs/request/request.txt`` and ``thread.txt``, and its own session keeps what it was shown
(``~/.claude/projects/*/<sid>.jsonl``, the sid in ``~/state/monitor/lead-<conversation>/sid``). A file is taken from
there only when it was that very row's and was read whole, and the request only when both files were: half a thread
read as all of it would find work wrong that is right.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from bench.saved_row import REQUEST, THREAD, Row, read, words
from workrunner_adapters.firm_rules import HEAD, OTHER_KINDS, OWNER_UNKNOWN

#: How firm_rules.for_lead opens a file whose stores were not read whole.
_UNREAD = "NOT ALL OF THE FIRM'S RULES COULD BE READ"
_RULE = re.compile(r"\d+\. (?:\[[a-z]+\] ?)?(.*)")
_CLAUSE = re.compile(r"\d+[a-z]+\. (.+)")
#: Only a rule stated by one attorney says when (firm_rules ``_place``).
_STATED = re.compile(r"\(stated ([^()]+)\)$")


# -- the profile lines -----------------------------------------------------------------------------------------


def _own_rules(text: str) -> list[str]:
    """The rules of the file's own kind, each on one line with its clauses."""
    for head in (OTHER_KINDS, OWNER_UNKNOWN):
        text = text.partition(head)[0]
    out: list[str] = []
    for line in map(str.strip, text.partition(HEAD.strip())[2].splitlines()):
        if found := _RULE.fullmatch(line):
            out.append(found[1].strip())
        elif (found := _CLAUSE.fullmatch(line)) and out:
            out[-1] = f"{out[-1]} {found[1].strip()}".strip()
    return [r for r in out if r]


def _signer(folder: Path) -> str | None:
    who = (read(folder / "examples" / "choice.json", {}) or {}).get("attorney")
    return str(who.get("name") or "") or None if isinstance(who, dict) else None


def profile(row: Row) -> list[dict[str, Any]] | None:
    """``inputs/profile.json`` of an old row (control/corrections ``Line``); None when its rules were not read whole.
    ``stated_on`` is "" where the rule did not say: it is not known, and the checks do not read it."""
    out: dict[str, dict[str, Any]] = {}
    for kind in row.shelf_kinds:
        folder = row.home / "library" / kind
        text = words(folder / "rules.txt")
        if text.lstrip().startswith(_UNREAD):
            return None
        for rule in _own_rules(text):
            stated = _STATED.search(rule)
            line = {"number": len(out) + 1, "entry_id": hashlib.sha256(rule.encode()).hexdigest()[:16], "text": rule,
                    "person": _signer(folder) if stated else None, "stated_on": stated[1] if stated else ""}  # fmt: skip
            out.setdefault(rule, line)
    return list(out.values())


# -- the request, from its lead's session ----------------------------------------------------------------------


def _sessions(home: Path, monitor: Path, projects: Path) -> list[Path]:
    """The transcripts of the row's lead and of its workers, zipped ones too (bin/ops-workspace-tidy)."""
    key = re.sub(r"[^a-z0-9:]", "", words(home / "conversation")) or home.name  # as bin/ops-monitor conv_of
    sid = words(monitor / f"lead-{key}" / "sid").strip()
    if not re.fullmatch(r"[0-9a-f-]{8,64}", sid):
        return []
    found = [projects.glob(f"*/{sid}{sub}.jsonl{gz}") for sub in ("", "/subagents/*") for gz in ("", ".gz")]
    return [p for some in found for p in sorted(some) if p.is_file() and not p.is_symlink()]


def _shown(path: Path) -> Iterator[tuple[str, str]]:
    """(path, text) of every file the session was shown whole by one read."""
    try:
        with (gzip.open if path.suffix == ".gz" else open)(path, "rt", encoding="utf-8", errors="replace") as lines:
            for line in lines:
                if '"filePath"' not in line:
                    continue
                try:
                    said = json.loads(line).get("toolUseResult")
                except (ValueError, AttributeError):
                    continue
                file = said.get("file") if isinstance(said, dict) else None
                if not isinstance(file, dict) or not isinstance(file.get("content"), str):
                    continue
                first, shown, there = (file.get(k) for k in ("startLine", "numLines", "totalLines"))
                if first == 1 and isinstance(shown, int) and isinstance(there, int) and shown >= there:
                    yield str(file.get("filePath")), file["content"]
    except (OSError, EOFError):
        return


def request(row: Row, monitor: Path, projects: Path) -> dict[Path, str] | None:
    """The row's own request and thread as its lead was shown them, the last time each was; None unless both were."""
    found: dict[Path, str] = {}
    for session in _sessions(row.home, monitor, projects):
        for said, text in _shown(session):
            for rel in (REQUEST, THREAD):
                if Path(said).parts[-4:] == (row.home.name, *rel.parts):
                    found[rel] = text
    return found if len(found) == 2 and found[REQUEST].strip() else None


__all__ = ["profile", "request"]
