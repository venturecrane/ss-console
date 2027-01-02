"""SMD retires an example or base from a firm's document library by its ledger id.

WHY (2026-12-08). A library item could be added and replaced but never taken out of use: three
old-format chronology examples stayed in a firm's library, and a kind could follow them. Retiring
moves the entry out of use in the accepted-file ledger (``shared/library_ledger.py``): it goes to
``superseded`` carrying ``retired`` (who, when, why), and no reader returns it again
(``Ledger.entry_for`` and ``Ledger.examples_for`` read only the entries in use). The file stays on
the matter, and its copy in the vault stays where it is; only the ledger changes.

* An EXAMPLE or a COURT FORM (a firm's served court form, ``library_form``) in use is retired
  outright: neither is a base, so no kind is left without one.
* A BASE in use is never retired on its own: a kind would then have no base. Accept its
  replacement first (``establish_intake.library_stock`` or the firm's own acceptance), which moves
  it out of use; a superseded base may then be marked retired.
* Retiring what is already retired changes nothing (exit 0, ``unchanged``).

The ledger id is ``<file_id>@<version>`` within its kind, as the dry run and the ledger list it.

Usage, as root with the intake's environment, dry run first::

    python -m establish_intake.library_retire --kind KIND --id FILE_ID@VERSION --by NAME --why TEXT
    python -m establish_intake.library_retire ... --confirm DIGEST

The dry run prints the entry and a digest of the plan (the ledger as read, the entry, who and why);
the confirm writes only when the same plan gives the same digest, so a ledger changed in between is
refused. Writes go the way an acceptance's do: the previous ledger kept, the new ledger read back,
then the wait for the seat's spec applier (``library_accept``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from core.caretaker import firm_library as lib

from establish_intake import library_accept as A
from establish_intake.intake import STATUS_ACCEPTED_PENDING, STATUS_INSTALLED, STATUS_REJECTED
from shared import library_ledger as L


class RetireInvalid(ValueError):
    """A retirement the ledger cannot make; nothing changed."""


def entry_id(entry: L.Entry) -> str:
    """An entry's ledger id within its kind: ``<file_id>@<version>``."""
    return f"{entry.file_id}@{entry.version}"


def retire(ledger: L.Ledger, kind: str, eid: str, *, by: str, at: str, why: str) -> L.Ledger:
    """The ledger with entry ``eid`` of ``kind`` out of use. Pure: ``ledger`` is not changed.

    An example in use moves to ``superseded`` carrying ``retired``; a superseded entry not yet retired
    is marked retired where it is; one already retired returns the ledger unchanged. Raises
    ``RetireInvalid`` for a base in use, an id the kind does not hold or that names two entries, and
    an empty who or why or a time that is not ISO 8601 UTC."""
    mark = {"by": by.strip(), "at": at, "why": why.strip()}
    problems = L.retired_problems("retirement", mark, True)
    if problems:
        raise RetireInvalid("; ".join(problems))
    live = [e for e in ledger.entries if e.kind == kind and entry_id(e) == eid]
    old = [e for e in ledger.superseded if e.kind == kind and entry_id(e) == eid]
    if len(live) > 1 or (not live and len(old) > 1):
        raise RetireInvalid(f"{eid} names more than one entry of {kind}; nothing was retired")
    if live:
        entry = live[0]
        if entry.is_base:
            raise RetireInvalid(
                f"{eid} is the base in use for {kind}: accept its replacement first, "
                "which moves it out of use; nothing was retired"
            )
        kept = tuple(e for e in ledger.entries if e is not entry)
        gone = replace(entry, retired=mark)
        return replace(ledger, entries=kept, superseded=ledger.superseded + (gone,))
    if not old:
        raise RetireInvalid(f"{kind} holds no entry {eid}; nothing was retired")
    if old[0].retired is not None:
        return ledger
    marked = tuple(replace(e, retired=mark) if e is old[0] else e for e in ledger.superseded)
    return replace(ledger, superseded=marked)


def digest_of(current: bytes | None, kind: str, eid: str, by: str, why: str) -> str:
    """The plan's digest: the ledger as read, the entry, who and why (never the time)."""
    raw = json.dumps(
        {
            "ledger": hashlib.sha256(current or b"").hexdigest(),
            "kind": kind,
            "id": eid,
            "by": by.strip(),
            "why": why.strip(),
        },
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def plan(vault: A.Vault, kind: str, eid: str, by: str, why: str, at: str) -> dict[str, Any]:
    """The retirement as it would be written: the entry, the new ledger, the digest. Raises
    ``RetireInvalid``; a ledger that cannot be read is one."""
    current, ledger, fault = A._current_ledger(vault)  # noqa: SLF001 - the writer's own read
    if ledger is None:
        raise RetireInvalid(fault)
    new = retire(ledger, kind, eid, by=by, at=at, why=why)
    return {
        "current": current,
        "new": new,
        "unchanged": new == ledger,
        "digest": digest_of(current, kind, eid, by, why),
    }


def run(
    vault: A.Vault, kind: str, eid: str, *, by: str, why: str, confirm: str | None, at: str
) -> dict[str, Any]:
    """The dry run (``confirm`` None) or the write; the answer as JSON."""
    try:
        p = plan(vault, kind, eid, by, why, at)
    except RetireInvalid as exc:
        return {"status": STATUS_REJECTED, "reasons": [str(exc)]}
    if p["unchanged"]:
        return {
            "status": "unchanged",
            "reasons": [f"{eid} of {kind} is already retired; nothing changed"],
        }
    if confirm is None:
        return {
            "status": "dry_run",
            "kind": kind,
            "id": eid,
            "by": by.strip(),
            "why": why.strip(),
            "digest": p["digest"],
        }
    if confirm != p["digest"]:
        return {
            "status": STATUS_REJECTED,
            "reasons": ["the digest does not match this plan; run the dry run again"],
        }
    new_raw = L.dump_ledger(p["new"])
    try:
        if p["current"] is not None:
            A._put(vault, lib.previous_ledger_key(vault.slug), p["current"], "application/json")  # noqa: SLF001
        A._put(vault, lib.ledger_key(vault.slug), new_raw, "application/json")  # noqa: SLF001
    except Exception as exc:  # noqa: BLE001 - any vault fault answers, never raises
        return {"status": "error", "reasons": [f"the vault write failed: {exc}"]}
    done = A._converged(vault, hashlib.sha256(new_raw).hexdigest())  # noqa: SLF001
    return {
        "status": STATUS_INSTALLED if done else STATUS_ACCEPTED_PENDING,
        "kind": kind,
        "id": eid,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m establish_intake.library_retire")
    ap.add_argument("--kind", required=True, help="the document kind (its ledger slot)")
    ap.add_argument("--id", required=True, help="the entry's ledger id, FILE_ID@VERSION")
    ap.add_argument("--by", required=True, help="who at SMD retires it")
    ap.add_argument("--why", required=True, help="why, in a few words (no client text)")
    ap.add_argument("--confirm", default=None, help="the dry run's digest")
    a = ap.parse_args(argv)
    from establish_intake import library_stock

    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = run(library_stock._vault(), a.kind, a.id, by=a.by, why=a.why, confirm=a.confirm, at=at)  # noqa: SLF001
    print(json.dumps(out, indent=2, sort_keys=True))
    return (
        0
        if out["status"] in ("dry_run", "unchanged", STATUS_INSTALLED, STATUS_ACCEPTED_PENDING)
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["RetireInvalid", "digest_of", "entry_id", "main", "plan", "retire", "run"]
