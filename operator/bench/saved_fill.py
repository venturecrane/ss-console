"""What delivery took out of an old row and can still be read from what the workspace kept, for bench/save.py.

THE PROFILE LINES are the rules the row's lead was laid: ``library/<kind>/rules.txt`` (workrunner_adapters/firm_rules.py
writes it), the part that is that kind's own. Rules under its other heads, another kind's and those nobody can say
whose they are, were told to the lead apart and are not taken. A row laid no rules has no lines, and that is a fact. A
``rules.txt`` that says it was not read whole is a gap.

THE REQUEST is in no file of the workspace once its row is delivered. The card the monitor wrote (``~/inbox``) holds
none of the client's words, by its writer (ops-machine/bin/ops-workrunner-run ``hand_work_task``). But the row's lead
opened ``inputs/request/request.txt`` and ``thread.txt`` (``row_tools thread`` prints ids and times, and no text), by
the Read tool or by a command, and its own session keeps what it was shown
(``~/.claude/projects/*/<sid>.jsonl``, the sid in ``~/state/monitor/lead-<conversation>/sid``). A file is taken from
there only when it was that very row's and was read whole, and the request only when both files were: half a thread
read as all of it would find work wrong that is right.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import shlex
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bench.saved_row import REQUEST, THREAD, Row, read, words
from control.items.code_inputs import LEAST_QUOTED, flat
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


#: How far the way to the request went, for whoever reads why a case has none.
NO_SID, NO_SESSION, NOT_WHOLE, FOUND = (
    "no_sid_file", "sid_file_but_no_session", "session_but_no_whole_read", "found",
)  # fmt: skip
#: A command's output from this length on may have been cut before the session kept it.
_CUT_AT = 30_000


@dataclass
class Recovery:
    step: str
    texts: dict[Path, str] = field(default_factory=dict)  # only when both were read whole
    #: What the sessions did with the two files: ``whole``, ``part``, and ``shell``, a command that named one.
    seen: Counter[str] = field(default_factory=Counter)


def _sid(home: Path, monitor: Path) -> str:
    """The session of the row's lead: its conversation's (bin/ops-monitor ``conv_of``), else the lead that has the row
    among its own (``rows``), for a row whose conversation was named again after."""
    key = re.sub(r"[^a-z0-9:]", "", words(home / "conversation")) or home.name
    leads = [monitor / f"lead-{key}"]
    leads += [p.parent for p in sorted(monitor.glob("lead-*/rows")) if home.name in words(p).split()]
    said = (words(lead / "sid").strip() for lead in leads)
    return next((s for s in said if re.fullmatch(r"[0-9a-f-]{8,64}", s)), "")


def _sessions(sid: str, projects: Path) -> list[Path]:
    """The transcripts of a lead and of its workers, zipped ones too (bin/ops-workspace-tidy)."""
    found = [projects.glob(f"*/{sid}{sub}.jsonl{gz}") for sub in ("", "/subagents/*") for gz in ("", ".gz")]
    return [p for some in found for p in sorted(some) if p.is_file() and not p.is_symlink()]


def _lines(path: Path) -> Iterator[dict[str, Any]]:
    try:
        with (gzip.open if path.suffix == ".gz" else open)(path, "rt", encoding="utf-8", errors="replace") as lines:
            for line in lines:
                if '"toolUseResult"' not in line and '"tool_use"' not in line:
                    continue
                try:
                    said = json.loads(line)
                except ValueError:
                    continue
                if isinstance(said, dict):
                    yield said
    except (OSError, EOFError):
        return


def _blocks(said: dict[str, Any]) -> list[dict[str, Any]]:
    message = said.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _which(said: str, row: str) -> Path | None:
    return next((rel for rel in (REQUEST, THREAD) if Path(said).parts[-4:] == (row, *rel.parts)), None)


def _by_read(result: dict[str, Any], row: str, got: Recovery) -> None:
    """One file, as the Read tool showed it."""
    file = result.get("file")
    if not isinstance(file, dict) or not isinstance(file.get("content"), str):
        return
    rel = _which(str(file.get("filePath")), row)
    if rel is None:
        return
    first, shown, there = (file.get(k) for k in ("startLine", "numLines", "totalLines"))
    whole = first == 1 and isinstance(shown, int) and isinstance(there, int) and shown >= there
    got.seen["whole" if whole else "part"] += 1
    if whole:
        got.texts[rel] = file["content"]


def _by_shell(command: str, result: dict[str, Any], row: str, got: Recovery) -> None:
    """One file, printed by a ``cat`` of it alone. Any other command may have shown a part of it, or more."""
    got.seen["shell"] += 1
    try:
        said = shlex.split(command)
    except ValueError:
        return
    rel = _which(said[1], row) if len(said) == 2 and said[0] == "cat" else None
    text = result.get("stdout")
    cut = result.get("interrupted") or any("persisted" in k for k in result)
    if rel is not None and isinstance(text, str) and not cut and len(text) < _CUT_AT:
        got.seen["whole"] += 1
        got.texts[rel] = text


def _read(session: Path, row: str, got: Recovery) -> None:
    commands: dict[str, str] = {}
    for said in _lines(session):
        for b in _blocks(said):
            command = b["input"].get("command") if isinstance(b.get("input"), dict) else None
            if isinstance(command, str) and row in command and any(r.name in command for r in (REQUEST, THREAD)):
                commands[str(b.get("id"))] = command
        result = said.get("toolUseResult")
        if not isinstance(result, dict):
            continue
        _by_read(result, row, got)
        for b in _blocks(said):
            if (command := commands.get(str(b.get("tool_use_id")))) is not None:
                _by_shell(command, result, row, got)


def request(home: Path, monitor: Path, projects: Path) -> Recovery:
    """The row's own request and thread as its lead was shown them, the last time each was, or how far it got."""
    sid = _sid(home, monitor)
    if not sid:
        return Recovery(NO_SID)
    sessions = _sessions(sid, projects)
    if not sessions:
        return Recovery(NO_SESSION)
    got = Recovery(FOUND)
    for session in sessions:
        _read(session, home.name, got)
    if len(got.texts) == 2 and got.texts[REQUEST].strip():
        return got
    return Recovery(NOT_WHOLE, seen=got.seen)


# -- where the thread said a file goes -------------------------------------------------------------------------


def asked(files: Iterable[dict[str, Any]], said: Iterable[str]) -> None:
    """A new file's folder with the thread's own words that name it, as the control's lead records them
    (control/items/code_result.py ``folder``). The older route's lead was never asked for them."""
    lines = [line.strip() for text in said for line in text.splitlines()]
    for f in files:
        where = f.get("folder")
        leaf = flat(str((where or {}).get("path") or "").rstrip("/").rpartition("/")[2])
        if not isinstance(where, dict) or not leaf or where.get("asked"):
            continue
        naming = (x for x in lines if f" {leaf} " in f" {flat(x)} " and len(flat(x).split()) >= LEAST_QUOTED)
        if (line := next(naming, None)) is not None:
            where["asked"] = line


__all__ = ["FOUND", "NOT_WHOLE", "NO_SESSION", "NO_SID", "Recovery", "asked", "profile", "request"]
