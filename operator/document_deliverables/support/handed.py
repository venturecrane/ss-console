"""What a job is handed to draft and check from, laid out by one call: the firm's Document Library for its kind, its
recorded rules and the signing attorney's voice, all for the same attorney (2026-12-21).

WHY. The voice (voice_inputs.py) was built on 12-11 into the recipe route's own layout only. Drafting moved to the
workspace lead's route (row_library.py), whose layout never laid it out: 16 of the lead's job folders since 12-16
held a library record and none a voice record. What a job is handed was assembled separately at each place that lays
a job out, so a new route silently dropped a piece. Now every route lays its library through :func:`lay`, which lays
the voice beside it, and a test fails on a ``library`` or ``voice`` seat read anywhere else (tests/test_handed.py).

A voice read that never reached the seat waits, as any unread input does. One the seat answered with an error is
recorded as not read (its code in ``voice.json``) and the job goes on in the voice of its examples: no row waits for
ever on a voice the seat cannot give. Only a drafting kind (:func:`drafting`) is held to its voice by the check.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from document_deliverables.support import voice_inputs
from document_deliverables.support.sitting_end import unreached

Seat = Callable[[str, dict[str, Any]], dict[str, Any]]
#: The code of a voice the seat answered with an error: recorded, never waited on.
NOT_READ = "voice_not_read"
#: Beside a kind's ``examples/`` on the lead's route: when each attorney's voice was first laid out there.
LAID = "voice_laid.json"


@dataclass(frozen=True)
class Signer:
    """The attorney a job is laid out for: ``library``, the whose the library's files are chosen by (None: every
    attorney's); ``voice``, the attorney the voice is chosen for ({} for none: the firm's own); ``rules``, the rules
    read's own arguments for them."""

    library: dict[str, Any] | None = None
    voice: dict[str, Any] = field(default_factory=dict)
    rules: dict[str, Any] = field(default_factory=dict)


def chosen(whose: dict[str, Any] | None) -> Signer:
    """The attorney a caller already chose (seat_task's matter attorney, the lead's signer); None for none."""
    return Signer(whose, dict(whose or {}), {"whose": whose})


def of_matter(seat: Seat, matter_id: str, request: str) -> Signer:
    """The attorney of the matter, or the one the request names (op_matter_attorney), read once, for a route that lays
    out every attorney's files: the rules and the voice are theirs. None, or one the roster does not settle: the
    firm's own. Not read: the same, and the rules say they could not be read; the job goes on."""
    if not matter_id:
        return Signer()
    asked = seat("matter_attorney", {"matter_id": matter_id, "request": request})
    if not asked.get("ok"):
        return Signer(rules={"unread": True})
    whose = asked.get("whose") or {}
    return (
        Signer(voice=dict(whose), rules={"whose": whose}) if whose.get("name") and not whose.get("hold") else Signer()
    )


def drafting(kind: str) -> bool:
    """Whether ``kind`` (or a library slot's name) is one a firm's drafting job makes (seat_task.KIND_OF, the one
    list): the kinds the check holds to their signer's voice."""
    from document_deliverables.support.seat_task import KIND_OF  # the runner's driver, which imports this module

    return kind.partition(".")[0] in KIND_OF  # a slot is ``kind.variant``; no SDK read, so the seat's own check can ask


def lay(
    seat: Seat,
    kind: str,
    base_dir: Path,
    examples_dir: Path,
    signer: Signer | Callable[[], Signer],
    *,
    rules: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    others_dir: Path | None = None,
    forms_dir: Path | None = None,
    arrived: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any]:
    """The kind's library (``kind`` may be a library slot's name) in ``base_dir`` and ``examples_dir``, the caller's
    ``rules`` read (given the signer's rules arguments), and the voice beside the examples. ``{"ok", "library",
    "rules", "voice"}`` with each answer, and ``error``, the waiting ending, when a read did not reach the seat.

    ``arrived``: a poll for an example the firm was asked for. Nothing more is read until the library's answer
    satisfies it (``ok`` False and ``arrived`` False). ``signer`` may then be a callable, read only once it has; its
    library is every attorney's."""
    args: dict[str, Any] = {"kind": kind, "base_dir": str(base_dir), "examples_dir": str(examples_dir)}
    whose = signer.library if isinstance(signer, Signer) else None
    args |= {"whose": whose} if whose is not None else {}
    args |= {"others_dir": str(others_dir)} if others_dir is not None else {}
    args |= {"forms_dir": str(forms_dir)} if forms_dir is not None else {}
    library = seat("library", args)
    if arrived is not None and not (library.get("ok") and arrived(library)):
        return {"ok": False, "arrived": False, "library": library, "rules": {"ok": True}, "voice": {"ok": True}}
    who = signer if isinstance(signer, Signer) else signer()
    ruled = rules(who.rules) if rules is not None else {"ok": True}
    voice = seat("voice", {"kind": kind, "whose": who.voice, "dest": str(examples_dir)})
    if not voice.get("ok") and not unreached(voice):  # answered, and could not give it: recorded, never waited on
        voice = _not_read(Path(examples_dir), who.voice, str(voice.get("error") or NOT_READ))
    answers = (library, ruled, voice)
    ok = all(a.get("ok") for a in answers)
    why = None if ok else unreached(*answers)
    return {"ok": ok, "library": library, "rules": ruled, "voice": voice, **({"error": why} if why else {})}


def _not_read(examples_dir: Path, whose: dict[str, Any], code: str) -> dict[str, Any]:
    """The record of a voice the seat could not give: the job goes on, and its record says so."""
    record = {"": {"attorney": whose.get("key") or None, "code": NOT_READ, "not_read": code}}
    examples_dir.mkdir(parents=True, exist_ok=True)
    (examples_dir / voice_inputs.RECORD).write_text(json.dumps(record, indent=1, sort_keys=True), encoding="utf-8")
    (examples_dir / voice_inputs.TEXT).unlink(missing_ok=True)
    return {"ok": True, "not_read": code}


def stamp(folder: Path) -> None:
    """Note in ``folder/voice_laid.json`` when the voice now in ``folder/examples`` was first laid out for its
    attorney: the earlier of the time kept and now. A worker that lays it out again never makes a draft written
    from it look older than its voice (result_format.voice_findings)."""
    record = folder / "examples" / voice_inputs.RECORD
    try:
        doc = json.loads(record.read_text(encoding="utf-8"))
        keys = {str((v or {}).get("attorney") or "") for v in doc.values()}
        now = record.stat().st_mtime  # the file clock a draft's own time is read from, never the wall clock
    except (OSError, ValueError, AttributeError):
        return
    kept = laid_at(folder)
    for key in keys:
        kept[key] = min(float(kept.get(key, now)), now)
    (folder / LAID).write_text(json.dumps(kept, indent=1, sort_keys=True), encoding="utf-8")


def laid_at(folder: Path) -> dict[str, float]:
    """``folder/voice_laid.json``: each attorney key's ("" the firm's own) first time; {} when none was kept."""
    try:
        doc = json.loads((folder / LAID).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): float(v) for k, v in doc.items() if isinstance(v, (int, float))} if isinstance(doc, dict) else {}


def held(seat: Seat, kind: str, within: Path | None = None) -> dict[str, Any]:
    """The library's answer for ``kind`` (its counts), read into a scratch folder made in ``within`` and removed: no
    route can draft from it. For the readiness reads, which count what the firm's library holds."""
    scratch = Path(tempfile.mkdtemp(prefix="library-held-", dir=within))
    try:
        args = {"kind": kind, "base_dir": str(scratch / "base"), "examples_dir": str(scratch / "examples")}
        (scratch / "base").mkdir()
        (scratch / "examples").mkdir()
        return seat("library", args)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def record(examples_dir: Path) -> dict[str, str] | None:
    """The voice's code for each kind of set it was laid out for (``""`` for a kind with none), or what could not be
    read of it (``not_read``); None when no voice was laid out there."""
    try:
        doc = json.loads((Path(examples_dir) / voice_inputs.RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    return {str(st): str(v.get("not_read") or v.get("code") or "") for st, v in doc.items() if isinstance(v, dict)}


def unread(codes: dict[str, str] | None) -> list[str]:
    """The codes of :func:`record` that say part of the voice could not be read (none of the selection's own)."""
    from operator_connector_sdk.library import voice  # pyright: ignore[reportMissingImports] - the jobs venv's

    return sorted({c for c in (codes or {}).values() if c not in voice.CODES})


def told(examples_dir: Path) -> list[str]:
    """What the lead is shown of the voice laid out beside the examples: where it is and what it says."""
    codes = record(examples_dir)
    if codes is None:
        return []
    text = Path(examples_dir) / voice_inputs.TEXT
    said = text.read_text(encoding="utf-8").strip() if text.is_file() else ""
    missing = [f"THE VOICE COULD NOT BE READ IN PART ({c}): write in the voice of the examples" for c in unread(codes)]
    if not said:
        return missing or ["VOICE: the firm has no finished document of this kind; write in the voice of its examples"]
    return [f"VOICE {text}: write in it, and check the draft against it", *said.splitlines(), *missing]


def unvoiced(root: Path) -> list[str]:
    """``NOVOICE <delivered epoch> <row> <code>`` for each delivered row under ``root`` (the workspace's workrunner/)
    whose staged record filed a NEW Word document (never a note or an exhibit copy) while a drafting kind's voice was
    not laid out (``none``) or not read (its code). A record from before the voice was kept is not judged. Ids and
    codes only: what the hourly check lists (bin/lib/work_health_workspace_tasks.py)."""
    from packs.law_ca.discovery import companion
    from records_contract import exhibits

    out = []
    for done in sorted(root.glob("*/.DELIVERED")):
        try:
            staged = json.loads((done.parent / "staged" / "staged.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        files = [f for f in staged.get("files") or [] if f.get("kind") == "new"]
        word = [n for n in (str(f.get("name") or "") for f in files) if n.lower().endswith(".docx")]
        if not [n for n in word if not companion.is_note(n) and exhibits.number_of(n) is None]:
            continue
        kept = [e for e in staged.get("library") or [] if "voice" in e and drafting(str(e.get("kind") or ""))]
        codes = sorted({c for e in kept for c in (["none"] if e["voice"] is None else unread(e["voice"]))})
        if codes:
            out.append(f"NOVOICE {int(done.stat().st_mtime)} {done.parent.name} {','.join(codes)}")
    return out


def main(argv: list[str]) -> int:
    """``python -m document_deliverables.support.handed unvoiced <workrunner dir>``: print :func:`unvoiced`'s lines."""
    if len(argv) != 2 or argv[0] != "unvoiced":
        print("usage: handed unvoiced <workrunner dir>", file=sys.stderr)
        return 2
    for line in unvoiced(Path(argv[1])):
        print(line)
    return 0


__all__ = [
    "LAID",
    "NOT_READ",
    "Signer",
    "chosen",
    "drafting",
    "held",
    "laid_at",
    "lay",
    "main",
    "of_matter",
    "record",
    "stamp",
    "told",
    "unread",
    "unvoiced",
]

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
