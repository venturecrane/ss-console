"""SMD keeps one of a firm's own served court forms in its document library.

WHY (2026-12-13). The firm serves the court's form interrogatories (DISC-001) in
nearly every matter where it serves discovery, on its own fillable copy of the
court's form, with the boxes its own sets check for that kind of case. A new set
follows the firm's own served sets, so each one is kept in the firm's Document
Library folder and named in the accepted-file ledger
(``shared/library_ledger.py``) as a ``court_form`` entry. The workspace tool
files the firm's served copy into its Document Library folder and leaves, in a
directory, the copy and what it knows about it; this, as root, checks both and
writes them to the vault the way every library file is written: the copy FIRST,
the previous ledger, the ledger LAST, then the wait for the seat's spec applier
(``core/caretaker/firm_library.py``), which lays the copy down by its digest.

THE DIRECTORY::

    court-form.pdf     the copy, exactly the bytes in the Document Library folder
    court-form.json    {form, revision, attorney, case_class, answering_kind,
                        file_id, version, source_file_id, sha256}

``file_id`` and ``version`` are the copy IN THE FIRM'S DOCUMENT LIBRARY folder,
the file the ledger names; ``source_file_id`` is the matter file it was copied
from, kept as provenance only. ``sha256`` is the copy's digest as the tool
computed it.

REFUSED, AND NOTHING WRITTEN, when: the sidecar is not exactly that shape; the
form or its revision is not one this code knows (:data:`KNOWN_FORMS`: an older
revision is kept as evidence of the firm's checked boxes only, never filled); the case
class or the answering party's kind is not one the ledger holds; the library
file is the matter file itself (it has not been filed into the library); the
bytes are not a whole PDF, are empty or are over the seat's copy ceiling; the
bytes do not hash to the sidecar's ``sha256``; or the ledger cannot hold the
entry. It does NOT read the form's boxes or caption: the workspace tool does,
and refuses a copy that is not fillable or whose reads disagree, before it
writes the directory.

A court form is not a base and replaces nothing: several are kept for one slot,
in order, and the very copy already kept changes nothing. ``--retire`` takes one
out of use by its ledger id (``<file_id>@<version>``) through the same retirement
step as any library entry (``establish_intake.library_retire``): dry run first,
then ``--confirm`` with the dry run's digest.

ORDER (2026-12-13). This code must be on a seat before any court_form entry is
written to its vault: a seat on an older image keeps an entry of a contract it
does not know and installs its copy, but nothing on it reads one.

Usage, as root with the intake's environment::

    python -m establish_intake.library_form --dir DIR [--check-only]
    python -m establish_intake.library_form --retire --id FILE_ID@VERSION --by NAME --why TEXT [--confirm DIGEST]

Prints one JSON object: codes and counts only, never a word of the form.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.caretaker import firm_library as lib

from establish_intake import library_accept as A
from establish_intake import library_retire as R
from establish_intake.intake import (
    STATUS_ACCEPTED_PENDING,
    STATUS_ERROR,
    STATUS_INSTALLED,
    STATUS_REJECTED,
)
from establish_intake.library_stock import SMD_STOCKED
from shared import library_ledger as L

COPY = "court-form.pdf"
SIDECAR = "court-form.json"
KIND = "discovery_set"
#: The court forms, and the revisions of each, this code keeps. DISC-001 at the
#: current revision, the court's blank the runner fills
#: (``runners/tasks/tools/forms/disc001-rev-2024-01-01.pdf``), and at Rev. January 1,
#: 2008, the revision most of the firm's own past sets were served on. A kept 2008
#: copy is BOX EVIDENCE ONLY: the forms package reads which boxes it checks and maps
#: them to the current revision's numbers. It is never a fill blank; a new set is
#: filled only on the current revision.
KNOWN_FORMS: dict[str, tuple[str, ...]] = {"DISC-001": ("2024-01-01", "2008-01-01")}
SIDECAR_KEYS = frozenset(
    {
        "form",
        "revision",
        "attorney",
        "case_class",
        "answering_kind",
        "file_id",
        "version",
        "source_file_id",
        "sha256",
    }
)
_PDF_MAGIC = b"%PDF-"
_PDF_END = b"%%EOF"
#: Where a PDF's end marker must sit: within this many bytes of the end.
_END_WINDOW = 1024


class FormRefused(ValueError):
    """The directory does not hold a court form this command can keep."""


def read_dir(directory: Path) -> tuple[dict[str, Any], bytes]:
    """The sidecar and the copy's bytes. Raises ``FormRefused``."""
    try:
        side = json.loads((directory / SIDECAR).read_text("utf-8"))
        data = (directory / COPY).read_bytes()
    except (OSError, ValueError) as exc:
        raise FormRefused(f"the court form cannot be read ({type(exc).__name__})") from exc
    return side, data


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def sidecar_problems(side: Any) -> list[str]:
    """Why the sidecar is not one this command keeps; empty when it is one."""
    if not isinstance(side, dict) or set(side) != SIDECAR_KEYS:
        return [f"{SIDECAR} must carry exactly {sorted(SIDECAR_KEYS)}"]
    out = [
        f"{SIDECAR}: {k} is empty"
        for k in ("form", "revision", "file_id", "version", "source_file_id")
        if not _text(side[k])
    ]
    if out:
        return out
    if side["form"] not in KNOWN_FORMS:
        out.append(f"form {side['form']!r} is not one this code keeps ({sorted(KNOWN_FORMS)})")
    elif side["revision"] not in KNOWN_FORMS[side["form"]]:
        out.append(
            f"revision {side['revision']!r} of {side['form']} is not one this code keeps "
            f"({list(KNOWN_FORMS[side['form']])})"
        )
    if side["attorney"] is not None and not _text(side["attorney"]):
        out.append(f"{SIDECAR}: attorney must be null or an attorney key")
    if side["case_class"] not in L.CASE_CLASSES:
        out.append(f"case class {side['case_class']!r} is not one of {list(L.CASE_CLASSES)}")
    if side["answering_kind"] is not None and side["answering_kind"] not in L.ANSWERING_KINDS:
        out.append(
            f"answering party kind {side['answering_kind']!r} is not null or one of "
            f"{list(L.ANSWERING_KINDS)}"
        )
    if side["file_id"].strip() == side["source_file_id"].strip():
        out.append(
            "the library file is the matter file: file the copy into the firm's "
            "Document Library folder and name that file"
        )
    if not isinstance(side["sha256"], str):
        out.append(f"{SIDECAR}: sha256 is not a string")
    return out


def copy_problems(data: bytes, claimed: Any) -> list[str]:
    """Why the bytes are not a whole PDF that hashes to ``claimed``; empty when they are."""
    if not data:
        return ["the court form is empty"]
    out: list[str] = []
    if len(data) > lib.MAX_COPY_BYTES:
        out.append(f"the court form is {len(data)} bytes, over the seat's {lib.MAX_COPY_BYTES}")
    if not data.startswith(_PDF_MAGIC) or _PDF_END not in data[-_END_WINDOW:]:
        out.append("the court form is not a whole PDF")
    if hashlib.sha256(data).hexdigest() != claimed:
        out.append(f"{COPY} does not hash to the sidecar's sha256")
    return out


def entry_of(side: dict[str, Any], data: bytes, now: str) -> L.Entry:
    """The ledger entry the sidecar and the copy describe (checked by the ledger on accept)."""
    return L.Entry(
        kind=KIND,
        attorney=side["attorney"].strip() if isinstance(side["attorney"], str) else None,
        file_id=side["file_id"].strip(),
        version=side["version"].strip(),
        sha256=hashlib.sha256(data).hexdigest(),
        contract=L.COURT_FORM,
        accepted_by=f"{SMD_STOCKED}:{side['source_file_id'].strip()}",
        accepted_at=now,
        court_form={
            "form": side["form"],
            "revision": side["revision"],
            "case_class": side["case_class"],
            "answering_kind": side["answering_kind"],
            "source_file_id": side["source_file_id"].strip(),
        },
    )


def _write(vault: A.Vault, entry: L.Entry, data: bytes, current: bytes | None, new: bytes) -> str:
    """The copy, the previous generation, the ledger, in that order; '' or the fault."""
    try:
        A._put(vault, lib.copy_key(vault.slug, entry.sha256), data, "application/pdf")  # noqa: SLF001 - the writer's own put
        if current is not None:
            A._put(vault, lib.previous_ledger_key(vault.slug), current, "application/json")  # noqa: SLF001
        A._put(vault, lib.ledger_key(vault.slug), new, "application/json")  # noqa: SLF001
    except Exception as exc:  # noqa: BLE001 - any vault fault answers, never raises
        return f"the vault write failed: {exc}"
    return ""


def keep(directory: Path, vault: A.Vault, *, check_only: bool, now: str) -> dict[str, Any]:
    """Check, then (unless ``check_only``) write the copy and the new ledger; the answer as JSON."""
    side, data = read_dir(directory)
    problems = sidecar_problems(side)
    if problems:
        return {"status": STATUS_REJECTED, "reasons": problems}
    problems = copy_problems(data, side["sha256"])
    if problems:
        return {"status": STATUS_REJECTED, "reasons": problems}
    entry = entry_of(side, data, now)
    current, ledger, fault = A._current_ledger(vault)  # noqa: SLF001 - the writer's own read
    if ledger is None:
        return {"status": STATUS_ERROR, "reasons": [fault]}
    try:
        new = L.accept(ledger, entry)
    except L.AcceptanceInvalid as exc:
        return {"status": STATUS_REJECTED, "reasons": [str(exc)]}
    unchanged = new == ledger and current is not None
    if check_only:
        return {"status": "checked", "reasons": [], "unchanged": unchanged}
    if unchanged:
        done = A._converged(vault, hashlib.sha256(current or b"").hexdigest())  # noqa: SLF001
        return {
            "status": STATUS_INSTALLED if done else STATUS_ACCEPTED_PENDING,
            "reasons": ["this court form is already kept; nothing changed"],
            "unchanged": True,
        }
    new_raw = L.dump_ledger(new)
    fault = _write(vault, entry, data, current, new_raw)
    if fault:
        return {"status": STATUS_ERROR, "reasons": [fault]}
    done = A._converged(vault, hashlib.sha256(new_raw).hexdigest())  # noqa: SLF001
    return {
        "status": STATUS_INSTALLED if done else STATUS_ACCEPTED_PENDING,
        "reasons": []
        if done
        else ["the seat has not installed it yet; it applies on the applier's next poll"],
        "unchanged": False,
    }


def retire(
    vault: A.Vault, eid: str, *, by: str, why: str, confirm: str | None, at: str
) -> dict[str, Any]:
    """Take the court form ``eid`` out of use (dry run unless ``confirm``); the answer as JSON.
    Refused for an id that names no court form, so this never retires another kind's file."""
    _current, ledger, fault = A._current_ledger(vault)  # noqa: SLF001 - the writer's own read
    if ledger is None:
        return {"status": STATUS_ERROR, "reasons": [fault]}
    named = [
        e for e in (*ledger.entries, *ledger.superseded) if e.kind == KIND and R.entry_id(e) == eid
    ]
    if not named or not all(e.is_court_form for e in named):
        return {"status": STATUS_REJECTED, "reasons": [f"{eid} is not a kept court form"]}
    return R.run(vault, KIND, eid, by=by, why=why, confirm=confirm, at=at)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m establish_intake.library_form")
    ap.add_argument("--dir", type=Path, help="the directory the workspace tool wrote")
    ap.add_argument("--check-only", action="store_true", help="run every check, write nothing")
    ap.add_argument("--retire", action="store_true", help="take a kept court form out of use")
    ap.add_argument("--id", help="with --retire: the entry's ledger id, FILE_ID@VERSION")
    ap.add_argument("--by", help="with --retire: who at SMD retires it")
    ap.add_argument("--why", help="with --retire: why, in a few words (no client text)")
    ap.add_argument("--confirm", default=None, help="with --retire: the dry run's digest")
    a = ap.parse_args(argv)
    if a.retire == bool(a.dir) or (a.retire and not (a.id and a.by and a.why)):
        ap.error("give --dir, or --retire with --id, --by and --why")
    from establish_intake import library_stock

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    vault = library_stock._vault()  # noqa: SLF001 - the intake's own R2 wiring, not a copy of it
    try:
        if a.retire:
            out = retire(vault, a.id, by=a.by, why=a.why, confirm=a.confirm, at=now)
        else:
            out = keep(a.dir, vault, check_only=a.check_only, now=now)
    except (FormRefused, L.LedgerInvalid) as exc:
        out = {"status": STATUS_REJECTED, "reasons": [str(exc)]}
    print(json.dumps(out, indent=2, sort_keys=True))
    ok = ("checked", "dry_run", "unchanged", STATUS_INSTALLED, STATUS_ACCEPTED_PENDING)
    return 0 if out.get("status") in ok else 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = [
    "COPY",
    "KIND",
    "KNOWN_FORMS",
    "SIDECAR",
    "SIDECAR_KEYS",
    "FormRefused",
    "copy_problems",
    "entry_of",
    "keep",
    "main",
    "read_dir",
    "retire",
    "sidecar_problems",
]
