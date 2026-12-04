"""A served set whose audit ends unrepaired is held for SMD; the other sets
still compose and deliver.

WHY (2026-11-30). One set's audit ended ``audit_unrepaired`` (one DRIFTS
finding, the repair refused for adding a fact) and that failed the whole
response job: a later set was never composed. Each served set is its own unit
(``served.plan_units``), so the hold belongs to the set:

* ``guarded`` runs one unit; an ``audit_unrepaired`` ending of a served-plan
  unit is recorded in ``HOLDS`` (its key, its label, the reason) instead of
  ending the job. Any other ending is raised as before;
* ``live`` leaves held units out of everything after (render, notes, review,
  manifest), so a resume never drafts them again;
* the delivered reply lists a held set as being prepared by us, drafted by SMD
  (``mark``), and the attorney notes carry one plain line for it (``note_lines``);
* SMD is paged once for the job, as for a set filed with open items
  (``repair_budget.EXHAUSTED``);
* ``after``: when every unit is held the job ends ``audit_unrepaired``, every
  set's reason named (one set: its own reason, exactly as before).

A propounded set (``discovery_set``) or a one-document job ends as it always did.

2026-12-03: a served set whose rendered draft departs from the firm's own
finished papers on a habit the firm's file holds (``paper/conform.refusals``)
is held the same way: its ending is a format refusal made only of firm-paper
findings (``FIRM_PAPER``), so one set's departure holds that set and not the
whole job. A format refusal naming anything else ends the job as before.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Callable

from .format_check import REFUSED
from .outcome import DraftingFailed
from .paper.conform import PREFIX

HOLDS = "unit-holds.json"
CODE = "audit_unrepaired"
#: A format refusal whose first finding is the firm's paper. ``finish._render_unit``
#: adds those findings last, so the refusal starts with one only when it names nothing else.
FIRM_PAPER = REFUSED + PREFIX
_WHY = "held for SMD; the other sets went on"
_LOCK = threading.Lock()


def load(data: Path) -> dict[str, dict[str, str]]:
    p = Path(data) / HOLDS
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def _holdable(run: Any, unit: Any) -> bool:
    return bool(unit.key) and run.cls == "discovery_response"


def guarded(run: Any, unit: Any, work: Callable[[], None]) -> None:
    """``work`` (one unit's draft, gate and render); a served set's unrepaired
    audit, or its departure from the firm's paper, recorded as that set's hold
    instead of the job's ending."""
    try:
        work()
    except DraftingFailed as exc:
        if not (_holdable(run, unit) and str(exc).startswith((CODE + ":", FIRM_PAPER))):
            raise
        with _LOCK:
            held = load(run.data)
            held[unit.key] = {"label": unit.label, "reason": str(exc)}
            tmp = Path(run.data) / f".{HOLDS}.tmp"
            tmp.write_text(json.dumps(held, indent=1), encoding="utf-8")
            tmp.replace(Path(run.data) / HOLDS)
        _page(run, unit, str(exc))
        run.log(f"  {unit.label}: held for SMD ({str(exc)[:160]}); the other sets go on")


def _page(run: Any, unit: Any, reason: str) -> None:
    """The held set in the job's ``repair-exhausted.json``: the daemon pages SMD
    once for the job (``repair_budget.alert_exhausted``), counts and kinds only."""
    from . import repair_budget as rb

    m = re.search(r"(\d+) audit finding\(s\) \(([^)]*)\)", reason)
    row = {
        "job_id": str(run.job.job_id),
        "set": unit.label,
        # Each finding kind's name, however the reason words its places ("DRIFTS at No. 2").
        "kinds": [
            *(dict.fromkeys(re.findall(r"\b[A-Z][A-Z_]{2,}\b", m.group(2))) if m else []),
            *([PREFIX] if reason.startswith(FIRM_PAPER) else []),
            "held for SMD",
        ],
        "count": int(m.group(1)) if m else 1,
        "why": _WHY,
    }
    with rb._LOCK:
        p = Path(run.data) / rb.EXHAUSTED
        rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
        rb._write(p, [r for r in rec if r.get("set") != unit.label] + [row])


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
    from . import repair_budget as rb

    with rb._LOCK:  # the failure pages SMD itself: no second page for the same sets
        p = Path(run.data) / rb.EXHAUSTED
        rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
        if any(r.get("why") == _WHY for r in rec):
            rb._write(p, [r for r in rec if r.get("why") != _WHY])
    if len(rows) == 1:
        raise DraftingFailed(rows[0]["reason"])
    # The sets' own reason code when they share one (a firm-paper hold is a
    # format refusal), else the audit's, as before.
    codes = {r["reason"].partition(":")[0] for r in rows}
    code = codes.pop() if len(codes) == 1 else CODE
    raise DraftingFailed(
        f"{code}: every served set was held for SMD: "
        + "; ".join(f"{r['label']}: {r['reason'].removeprefix(code + ': ')}" for r in rows)
    )


def note_lines(data: Path) -> list[str]:
    """One plain line per held set, for the attorney notes; none while the
    firm is not told of holds (``served_holds.TELL_FIRM``)."""
    from .served_holds import TELL_FIRM

    if not TELL_FIRM:
        return []
    return [
        f"{r['label']}: not in this delivery. Our review of the draft left a point the repairs could not settle, "
        "so we are preparing this set and will send it separately."
        for r in load(data).values()
    ]


def mark(rows: list[dict[str, Any]], plan: list[dict[str, Any]], data: Path) -> list[dict[str, Any]]:
    """The served-set rows with each held set as being prepared by SMD."""
    from .served import BEING_PREPARED, SMD
    from .served_holds import firm_row

    held = load(data)
    idx = {p["served"] for p in plan if p.get("key") in held and isinstance(p.get("served"), int)}
    return [
        {**r, "drafted_by": SMD, "status": BEING_PREPARED, "document": None, **firm_row(True)} if i in idx else r
        for i, r in enumerate(rows)
    ]


__all__ = ["CODE", "HOLDS", "after", "guarded", "live", "load", "mark", "note_lines"]
