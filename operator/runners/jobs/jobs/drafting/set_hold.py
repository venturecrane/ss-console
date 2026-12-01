"""A served response set whose repairs end ``audit_unrepaired`` is held for SMD; the other sets deliver.

WHY (2026-11-30, a response job with three served sets). The second set's
audit ended ``audit_unrepaired`` and failed the whole job, so the third set
was never composed and the attorney got nothing. Now, in a response job, such
a set is HELD: it drops out of everything after the drafting loop (``kept``:
render, notes, review, manifest, filing), its served row reads "being prepared
by us" with ``drafted_by`` smd (``mark``), so the existing ``served_owed`` page
and ``deliver_by_smd --set`` close it, and the attorney notes say it comes
separately (``notes``). Nothing else changes:

* only a served set the Operator drafts is holdable (a plan row with a served
  index, not an amended set's challenged numbers); a propounded set and a
  one-document job end exactly as before;
* a job whose every set is held ends ``audit_unrepaired`` as before: one set,
  its own message; several, each named with its reason (``settle``);
* only ``audit_unrepaired`` is held: a spend cap, a limit or any other ending
  still ends the job;
* the record (``HOLDS``) is cleared when the drafting loop starts, so a job
  resumed after a failure drafts its held sets again.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from . import amended
from .outcome import DraftingFailed

HOLDS = "set-holds.json"
CODE = "audit_unrepaired"
SMD = "smd"
#: ``repair_budget.Plan.over``: the job's shared repair dollars, not this set's own text.
_JOB_CAP = "repair cap spent"
_LOCK = threading.Lock()


def held(data: Path) -> dict[str, dict[str, str]]:
    p = data / HOLDS
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def clear(data: Path) -> None:
    (data / HOLDS).unlink(missing_ok=True)


def kept(data: Path, units: list[Any]) -> list[Any]:
    """``units`` less the held ones."""
    h = held(data)
    return [u for u in units if u.key not in h] if h else units


def holdable(run: Any, u: Any) -> bool:
    row = next((p for p in run._state().get("units") or [] if p.get("key") == u.key), None)
    return bool(u.key and row and isinstance(row.get("served"), int) and not row.get("numbers")) and not (
        amended.is_unit(u.label)
    )


def reason(said: str) -> str:
    """Counts and kinds only, as the failure said them; the job's spent repair budget named as such."""
    why = said.split(": ", 1)[-1]
    return f"the job's repair budget was spent before its findings were repaired ({why})" if _JOB_CAP in why else why


def one(run: Any, u: Any, digest: str) -> None:
    """``run._one(u)``; an ``audit_unrepaired`` ending of a holdable set is recorded, not raised."""
    try:
        run._one(u, digest)
    except DraftingFailed as exc:
        said = str(exc)
        if not said.startswith(CODE + ":") or not holdable(run, u):
            raise
        with _LOCK:
            h = held(run.data)
            h[u.key] = {"set": u.label, "reason": reason(said), "said": said}
            tmp = run.data / f".{HOLDS}.tmp"
            tmp.write_text(json.dumps(h, indent=1), encoding="utf-8")
            tmp.replace(run.data / HOLDS)
        run.log(f"  {u.label}: held for SMD ({reason(said)}); the other sets go on")


def settle(run: Any) -> None:
    """Every set held: the job ends ``audit_unrepaired``, one set's own message, or each set and its reason."""
    if run.units():
        return
    rows = list(held(run.data).values())
    if len(rows) == 1:
        raise DraftingFailed(rows[0]["said"])
    raise DraftingFailed(f"{CODE}: every set held: " + "; ".join(f"{r['set']}: {r['reason']}" for r in rows))


def mark(rows: list[dict[str, Any]], plan: list[dict[str, Any]], data: Path) -> list[dict[str, Any]]:
    """The served rows (served order) with each held set drafted by SMD, being prepared by us."""
    h = held(data)
    idx = {p["served"] for p in plan if p.get("key") in h and isinstance(p.get("served"), int)}
    return [{**r, "drafted_by": SMD} if i in idx else r for i, r in enumerate(rows)]


def notes(data: Path) -> list[str]:
    """One line per held set for the attorney notes."""
    return [f"{r['set']}: this set is not in this delivery; we will send it separately" for r in held(data).values()]


__all__ = ["HOLDS", "clear", "held", "holdable", "kept", "mark", "notes", "one", "settle"]
