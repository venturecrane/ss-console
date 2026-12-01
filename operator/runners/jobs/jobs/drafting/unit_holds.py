"""A served set whose audit ends unrepaired is held for SMD; the other sets
still compose and deliver.

WHY (2026-11-30). One set's audit ended ``audit_unrepaired`` (one DRIFTS
finding, the repair refused for adding a fact) and that failed the whole
response job: a later set was never composed. Each served set is its own unit
(``served.plan_units``), so the hold belongs to the set:

* ``guarded`` runs one unit; an ``audit_unrepaired`` ending of a served-plan
  unit is recorded in ``HOLDS`` (its key, its label, the reason) instead of
  ending the job. Any other ending is raised as before;
* ``live`` leaves held units out of everything after in the same run (render,
  notes, review, manifest);
* ``clear``: a resume starts by dropping the holds, so the held sets are drafted
  again. Resuming is the remedy once a fix is deployed (2026-11-30 review);
* the delivered reply lists a held set as being prepared by us, drafted by SMD
  (``mark``), and the attorney notes carry one plain line for it (``note_lines``);
* SMD is paged once, by the served-set owed list (``served_owed``, job_notes.py),
  which reads each held set's reason from ``HOLDS``: no page of its own here
  (an earlier ``repair-exhausted.json`` row paged a second time, and wrongly as
  a set filed with open items);
* ``after``: when every unit is held the job ends ``audit_unrepaired``, every
  set's reason named (one set: its own reason, exactly as before).

A propounded set (``discovery_set``) or a one-document job ends as it always did.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Callable

from .outcome import DraftingFailed

HOLDS = "unit-holds.json"
CODE = "audit_unrepaired"
_LOCK = threading.Lock()


def load(data: Path) -> dict[str, dict[str, str]]:
    p = Path(data) / HOLDS
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def clear(data: Path) -> None:
    """A new run (a resume) drafts every held set again."""
    with _LOCK:
        (Path(data) / HOLDS).unlink(missing_ok=True)


def _holdable(run: Any, unit: Any) -> bool:
    """A served-plan unit of a response job: it has a served set of its own."""
    if not unit.key or run.cls != "discovery_response":
        return False
    from .response_owned import served_of

    try:
        return served_of(run, unit) is not None
    except (OSError, ValueError, KeyError, IndexError):
        return False


def guarded(run: Any, unit: Any, work: Callable[[], None]) -> None:
    """``work`` (one unit's draft, gate and render); a served set's unrepaired
    audit recorded as that set's hold instead of the job's ending."""
    try:
        work()
    except DraftingFailed as exc:
        if not (_holdable(run, unit) and str(exc).startswith(CODE + ":")):
            raise
        with _LOCK:
            held = load(run.data)
            held[unit.key] = {"label": unit.label, "reason": str(exc)}
            tmp = Path(run.data) / f".{HOLDS}.tmp"
            tmp.write_text(json.dumps(held, indent=1), encoding="utf-8")
            tmp.replace(Path(run.data) / HOLDS)
        run.log(f"  {unit.label}: held for SMD ({str(exc)[:160]}); the other sets go on")


def live(data: Path, units: list[Any]) -> list[Any]:
    """``units`` less the ones held for SMD."""
    held = load(data)
    return [u for u in units if not (u.key and u.key in held)]


def after(run: Any) -> None:
    """Raise the job's ending when every planned unit is held."""
    held = load(run.data)
    every = [u for u in (getattr(run, "_units", None) or []) if u.key]
    if not held or not every or any(u.key not in held for u in every):
        return
    rows = [held[u.key] for u in every]
    if len(rows) == 1:
        raise DraftingFailed(rows[0]["reason"])
    raise DraftingFailed(
        f"{CODE}: every served set was held for SMD: "
        + "; ".join(f"{r['label']}: {r['reason'].removeprefix(CODE + ': ')}" for r in rows)
    )


def note_lines(data: Path) -> list[str]:
    """One plain line per held set, for the attorney notes."""
    return [
        f"{r['label']}: not in this delivery. Our review of the draft left a point the repairs could not settle, "
        "so we are preparing this set and will send it separately."
        for r in load(data).values()
    ]


def why(key: str, reason: str) -> str:
    """The held set's reason for SMD's owed line and work health, counts and the audit
    file only: "its quality check could not be repaired, see <key>/audit-vN.md"."""
    m = re.search(r"see (audit-v\d+\.md)", reason or "")
    return "its quality check could not be repaired" + (f", see {key}/{m.group(1)}" if m else "")


def mark(rows: list[dict[str, Any]], plan: list[dict[str, Any]], data: Path) -> list[dict[str, Any]]:
    """The served-set rows with each held set as being prepared by SMD, its reason in
    ``held`` (SMD's owed line and work health; never the firm's reply)."""
    from .served import BEING_PREPARED, SMD

    held = load(data)
    keys = {p["served"]: p["key"] for p in plan if p.get("key") in held and isinstance(p.get("served"), int)}
    return [
        {**r, "drafted_by": SMD, "status": BEING_PREPARED, "document": None,
         "held": why(keys[i], held[keys[i]].get("reason", ""))} if i in keys else r
        for i, r in enumerate(rows)
    ]  # fmt: skip


__all__ = ["CODE", "HOLDS", "after", "clear", "guarded", "live", "load", "mark", "note_lines"]
