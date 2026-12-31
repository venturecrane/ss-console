"""The library keeper's store on the firm's ops workspace, its switch, and the lines triage reads (2026-12-21).

THE STORE (``<workrunner>/library-keeper/``; the dry run's is ``<workrunner>/library-keeper-dry/``, never the
real one). It HOLDS CLIENT FILE NAMES, in the listing cache, and nothing else of a document:

* ``listing/<matter id>.json``: the matter's Word files as listed (``seat_stock.listing``), its status and when
  it was listed;
* ``matters.json``: the firm's matters and the Document Library's matter and folder ids, read once a pass;
* ``verdicts.json``: per file id and version, what judging said (a code, the Operator's-or-not verdict and, for
  a pick, its ids, digest, kind, set type, attorney and size);
* ``record.json``: the seat's write record's document rows read so far (ids, methods, digests) and its cursor;
* ``submitted.json``: each file the keeper submitted and the library's answer, and the passes a waiting one was
  looked for in the ledger;
* ``tries.json``: per file id and version, how many times it was submitted (at most two, ever);
* ``fails.json``: per file id and version, how many runs its download failed;
* ``defects.json``: per file id and version, how many submissions the library refused by their shape;
* ``listfails.json``: per matter id, how many runs running its listing failed, or the pass it was given up in;
* ``sources.json``: per file id the keeper submitted, the matter it came from (the library's ledger does not
  name it), kept after the ledger shows the file: the held re-check reads it;
* ``pass.json``: when the pass began, when one last completed, its code and counts, the held examples
  judged the Operator's (``bad``) and how many held examples could not be checked (``unchecked``).

Purge a matter with ``python -m document_deliverables.support.stock_keeper purge --matter <id> <workrunner>`` and prove it
gone with ``probe --matter <id> <workrunner>``, which exits nonzero while any file of either folder names it.
Decommission removes both folders (``rm -rf``). .claude/rules/removal-layers.md lists this store.

Pure file work and the switch: no seat call, nothing imported that a health reading would wait on.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REAL, DRY = "library-keeper", "library-keeper-dry"
#: The switch, in a workspace's ``workrunner`` entry of ops-machine/workspaces.json.
SWITCH = "stock_keeper"
#: Every code a pass ends with (``pass.json`` ``code``, ``STOCKRUN``'s second field).
CODES = (
    "ok",  # the pass completed
    "running",  # a pass is under way, to resume on the next run
    "not_run",  # the switch is on and no run has written its state yet
    "off",  # the switch is off
    "roster_unreadable",  # the roster could not be read: never "nobody"
    "ledger_unreadable",  # the library's ledger could not be read
    "examples_not_enforced",  # the seat does not accept examples yet (its switch is off)
    "owner_shared",  # the Operator's file owner could not be told apart; the write record and the marks decide
    "owner_mixed",  # the files the Operator created have more than one owner; the record and the marks decide
    "library_unreadable",  # the Document Library is authored and its folder could not be found: nothing stocked
    "submit_defect",  # the library refused the keeper's request by its shape (a defect in our code), not a paper
    "no_record",  # no write record on the seat yet: files it could have told apart were judged by owner alone
    "seat_unreachable",  # a seat call needed to go on failed this run
    "seat_older",  # the seat's code does not answer the keeper's calls yet
)
_TOKEN = re.compile(r"^[a-z0-9_.]{1,80}$")
_FILE_ID = re.compile(r"^[0-9A-Za-z_.:-]{1,80}$")


def home(workrunner: Path, dry: bool = False) -> Path:
    return Path(workrunner) / (DRY if dry else REAL)


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, value: Any) -> None:
    """Atomic, owner-only: a kill between writes leaves the last whole file."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(value, fh, sort_keys=True, separators=(",", ":"))
    os.replace(tmp, path)


@contextmanager
def locked(root: Path) -> Iterator[bool]:
    """True while this process holds the store's lock; False when another run holds it."""
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    fh = open(root / ".lock", "a+")  # held for the block, closed below
    try:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True
    finally:
        fh.close()


def switched_on(repo: Path, seat_app: str) -> bool:
    """This workspace's switch (workspaces.json ``workrunner.stock_keeper: true``); absent or false is off."""
    from document_deliverables.support.firm_answer import workrunner_switch

    return workrunner_switch(repo, seat_app, SWITCH)


# -- health ------------------------------------------------------------------------------------------


def _safe(value: object, pattern: re.Pattern[str]) -> str:
    text = str(value or "")
    return text if pattern.match(text) else "unknown"


def health_lines(workrunner: Path, on: bool) -> list[str]:
    """The lines triage reads (module doc of stock_keeper): ``STOCKRUN``, each ``STOCKUNRULED <slot> <reason>``
    (a library slot the keeper has no rule for, ``own_papers.unruled``), each ``STOCKSEATBEHIND <kind>`` (a kind
    the last complete pass could not judge on the seat's older image), each ``STOCKBAD``, ``STOCKUNCHECKED``,
    ``STOCKUNLISTED`` (matters whose listing was given up this pass), then ``STOCKLISTED``."""
    if not on:
        return ["STOCKRUN 0 off", "STOCKLISTED"]
    state = read_json(home(workrunner) / "pass.json", {})
    state = state if isinstance(state, dict) else {}
    done = state.get("complete_at")
    epoch = int(done) if isinstance(done, (int, float)) and done > 0 else 0
    code = _safe(state.get("code") or ("running" if state.get("started") else "not_run"), _TOKEN)
    lines = [f"STOCKRUN {epoch} {code}"]
    for kind, why in _unruled().items():  # a slot the keeper has no rule for, with the reason the code gives
        lines.append(f"STOCKUNRULED {_safe(kind, _TOKEN)} {_safe(why, _TOKEN)}")
    for kind in state.get("behind") or []:  # a kind the seat's own image does not know yet: stocked after its release
        lines.append(f"STOCKSEATBEHIND {_safe(kind, _TOKEN)}")
    reader = read_json(home(workrunner) / "reader.json", {})  # the reader pass's last ending (stock_reader.py)
    if isinstance(reader, dict) and reader.get("last"):
        lines.append("STOCKREADER " + " ".join(_safe(w, _TOKEN) for w in str(reader["last"]).split()[1:10]))
    count = read_json(home(workrunner) / "kinds-report.json", {})  # the kinds the firm files (stock_sample.py)
    if isinstance(count, dict) and isinstance(count.get("kinds"), dict):
        from document_deliverables.support.stock_sample import triage_line

        lines.append(triage_line(count))
    named = read_json(home(workrunner) / "kinds.json", {})  # kinds the firm's papers named this day: a count only,
    new = sum(1 for kind in (named.values() if isinstance(named, dict) else [])  # a reader coined their keys
              if isinstance(kind, dict) and float(kind.get("at") or 0) > time.time() - 86400)  # fmt: skip
    if new:
        lines.append(f"STOCKKIND new {new}")
    for bad in state.get("bad") or []:
        bad = bad if isinstance(bad, dict) else {}
        kind, fid = _safe(bad.get("kind"), _TOKEN), _safe(bad.get("file_id"), _FILE_ID)
        lines.append(f"STOCKBAD {kind} {fid} {_safe(bad.get('code'), _TOKEN)}")
    return [*lines, f"STOCKUNCHECKED {_count(state.get('unchecked'))}",
            f"STOCKUNLISTED {_count(state.get('unlisted_given_up'))}", "STOCKLISTED"]  # fmt: skip


def _unruled() -> dict[str, str]:
    from tasks.firmbase import own_papers

    return own_papers.unruled()


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


# -- purge and probe ---------------------------------------------------------------------------------


def _names(value: Any, matter: str) -> bool:
    return matter in json.dumps(value)


def _purge_file(path: Path, matter: str) -> None:
    """Drop every entry of one store file that names the matter, by the file's shape."""
    doc = read_json(path, None)
    if doc is None:
        return
    if path.name == "record.json" and isinstance(doc, dict):
        doc["rows"] = [r for r in doc.get("rows") or [] if not _names(r, matter)]
    elif path.name == "matters.json" and isinstance(doc, dict):
        doc["matters"] = [m for m in doc.get("matters") or [] if not _names(m, matter)]
        if _names(doc.get("library"), matter):
            doc["library"] = {}
    elif isinstance(doc, dict):
        doc = {k: v for k, v in doc.items() if not _names(v, matter) and matter not in k}
    write_json(path, doc)


def purge(workrunner: Path, matter: str) -> int:
    """Remove the matter from both folders: its listing, and every entry that names it. The count of files touched."""
    n = 0
    for root in (home(workrunner), home(workrunner, dry=True)):
        listed = root / "listing" / f"{matter}.json"
        if listed.exists():
            listed.unlink()
            n += 1
        for path in sorted(root.glob("*.json")) if root.is_dir() else []:
            if matter in path.read_text(encoding="utf-8", errors="replace"):
                _purge_file(path, matter)
                n += 1
    return n


def probe(workrunner: Path, matter: str) -> list[str]:
    """Every file of either folder that still names the matter (empty: it is gone)."""
    found = []
    for root in (home(workrunner), home(workrunner, dry=True)):
        for path in sorted(root.rglob("*")) if root.is_dir() else []:
            if path.is_file() and (matter in path.name or matter.encode() in path.read_bytes()):
                found.append(str(path.relative_to(workrunner)))
    return found


def remove_all(workrunner: Path) -> None:
    """Decommission: both folders gone."""
    for root in (home(workrunner), home(workrunner, dry=True)):
        shutil.rmtree(root, ignore_errors=True)


__all__ = [
    "CODES",
    "DRY",
    "REAL",
    "SWITCH",
    "health_lines",
    "home",
    "locked",
    "probe",
    "purge",
    "read_json",
    "remove_all",
    "switched_on",
    "write_json",
]
