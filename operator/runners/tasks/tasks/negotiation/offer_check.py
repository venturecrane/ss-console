"""What SMD is told of a run: the holds kept in the kind's state, and the delivered verdict's proof block. Pure
but for ``remember``, which writes ``held.json``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import look, state as state_mod


def _same(h: dict[str, Any]) -> tuple[Any, ...]:
    """What makes two holds one. As fine as what ``had`` tells apart: a hold dropped here is told on every run.
    A hold that names no tab (a paper with no text, or one saved before holds named it) is not a match for every tab:
    that would drop the second plaintiff's."""
    about = ("tab", "side", "kind", "cents", "amount", "date", "row")
    return tuple(h.get(k) for k in ("matter_id", "file_id", "reason", *about))


def remember(state: Path, items: list[dict[str, Any]]) -> None:
    """Keep a run's holds in the kind's state, each once, so none is lost when its document's cursor moves on."""
    if not items:
        return
    got = state_mod.load(state / state_mod.HELD, [])
    have = got if isinstance(got, list) else []
    seen = {_same(h) for h in have if isinstance(h, dict)}
    state_mod.dump(state / state_mod.HELD, [*have, *(h for h in items if _same(h) not in seen)])


def left_off(events: dict[str, int], papers: int = 0) -> str:
    """``{matter number: events}`` as the hourly triage shows it (``bin/lib/work_health_proof.py``): the count
    and the matters, no client text. ``papers``: how many of them are papers that could not be read, said apart."""
    total = sum(events.values()) - papers
    named = ", ".join(sorted(n for n, k in events.items() if n and k))
    said = f"{total} event{'' if total == 1 else 's'} left off; matter{'s' if ', ' in named else ''} {named or 'not named'}"
    return f"{said}; {papers} paper{'' if papers == 1 else 's'} could not be read in full" if papers else said


def waiting(emails: int, matters: int) -> str:
    """New emails no run has asked about for ``look.WAITS`` runs, as the triage shows them: their count alone."""
    return (
        f"{emails} new email{'' if emails == 1 else 's'} on {matters} matter{'' if matters == 1 else 's'} left waiting "
        f"{look.WAITS} checks for a first look (waiting email{'' if emails == 1 else 's'}, not held offer{'' if emails == 1 else 's'})"
    )


def proof(counts: dict[str, int], events: dict[str, int] | None = None) -> dict[str, Any]:
    """The delivered verdict's proof block (``tasks.proof.gate``). ``rows``: rows written AND read back. A run that
    confirmed none delivered nothing to file (a run with no new offers is a legitimate delivery of nothing); a
    read-back that disagreed rides as an alert, so SMD is paged while the run's "not entered, please check"
    notices still go out. ``review_held``: the run found something it did not enter (``enter_outcomes``);
    ``events`` says how many on which matters, for the hourly triage. It carries the new emails left waiting too, said
    first and for what they are (``waiting``): a code of their own would be one the seats' pages do not know."""
    rows = int(counts.get("rows_read_back") or 0)
    alerts, late = [], int(counts.get("looks_waiting") or 0)
    said = [waiting(late, int(counts.get("matters_waiting") or 1))] if late else []
    if counts.get("events_for_smd") and events:
        said.append(left_off(events, int(counts.get("papers_for_smd") or 0)))
    if counts.get("events_for_smd") or late:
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
    if said:
        out["alert_details"] = {"review_held": "; ".join(said)}
    if rows == 0:
        out["nothing_to_file"] = True
    return out


__all__ = ["left_off", "proof", "remember", "waiting"]
