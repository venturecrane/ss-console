"""What SMD is told of a run: the holds kept in the lane's state, and the delivered verdict's proof block. Pure
but for ``remember``, which writes ``held.json``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import state as state_mod


def _same(h: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(h.get(k) for k in ("matter_id", "file_id", "cents", "amount", "date", "reason"))


def remember(state: Path, items: list[dict[str, Any]]) -> None:
    """Keep a run's holds in the lane's state, each once, so none is lost when its document's cursor moves on."""
    if not items:
        return
    got = state_mod.load(state / state_mod.HELD, [])
    have = got if isinstance(got, list) else []
    seen = {_same(h) for h in have if isinstance(h, dict)}
    state_mod.dump(state / state_mod.HELD, [*have, *(h for h in items if _same(h) not in seen)])


def looked(state: Path, mid: str, files: list[str]) -> None:
    """Each hold of the matter about one of ``files`` marked as looked at again."""
    got = state_mod.load(state / state_mod.HELD, []) if files else []
    holds = [h for h in got if isinstance(h, dict)] if isinstance(got, list) else []
    mine = [h for h in holds if h.get("matter_id") == mid and set(files) & set(state_mod.held_files(h))]
    if any(not h.get(state_mod.LOOKED) for h in mine):
        for h in mine:
            h[state_mod.LOOKED] = True
        state_mod.dump(state / state_mod.HELD, got)


def left_off(events: dict[str, int]) -> str:
    """``{matter number: events}`` as the hourly triage shows it (``bin/lib/work_health_proof.py``): the count
    and the matters, no client text."""
    total = sum(events.values())
    named = ", ".join(sorted(n for n, k in events.items() if n and k))
    return f"{total} event{'' if total == 1 else 's'} left off; matter{'s' if ', ' in named else ''} {named or 'not named'}"


def proof(counts: dict[str, int], events: dict[str, int] | None = None) -> dict[str, Any]:
    """The delivered verdict's proof block (``tasks.proof.gate``). ``rows``: rows written AND read back. A run that
    confirmed none delivered nothing to file (a run with no new offers is a legitimate delivery of nothing); a
    read-back that disagreed rides as an alert, so SMD is paged while the run's "not entered, please check"
    notices still go out. ``review_held``: the run found something it did not enter (``enter_outcomes``);
    ``events`` says how many on which matters, for the hourly triage."""
    rows = int(counts.get("rows_read_back") or 0)
    alerts = []
    if counts.get("events_for_smd"):
        alerts.append("review_held")
    if counts.get("rows_readback_mismatch"):
        alerts.append("readback_mismatch")
    out: dict[str, Any] = {
        "readback": "confirmed",
        "rows": rows,
        "review": "code_only",
        "review_cents": 0,
        "review_model": "",
        "alerts": alerts,
    }
    if counts.get("events_for_smd") and events:
        out["alert_details"] = {"review_held": left_off(events)}
    if rows == 0:
        out["nothing_to_file"] = True
    return out


__all__ = ["left_off", "looked", "proof", "remember"]
