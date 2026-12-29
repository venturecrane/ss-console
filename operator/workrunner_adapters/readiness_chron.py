"""A runner-only chronology whose records were cleaned, laid out again by the chronology's own code (readiness_replay).

WHY (2026-12-13, the quick run): seven chronologies were skipped ``missing_input:records``. A delivered home keeps
no inputs (seat_home ``keep_as_delivered`` removes ``inputs/``, the laid-out records with it), and a runner-only
chronology had no way to be laid out again: the relay rebuilds a lane's envelope from its ledger row, and the
chronology's ledger keeps neither its clients' names nor their dates of birth. But laying the records out needs
neither. The real sitting's lay-out (chron_layout ``lay_out``: the matter's pull, the firm's library and rules,
then chron_records ``lay_out`` of the records) needs only the matter's id, which the chronology's own ledger row
holds (``medchron_tasks.matter_id``, read only by the row's matter number). So that same code is run here, into
the replay's own scratch on the workspace, through the seat's reads (a snapshot's, under the sweep): the
records stay on the workspace, as a real sitting's do, and nothing new leaves it. The clients the runner job
reads are its own saved inputs, as before.

A revision of a delivered chronology (an update) also reads which documents the delivered one covered; its
ledger keeps that by job, not by matter, so an update is not laid out here and stays ``missing_input:records``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: How a cleaned chronology home was laid out again, in its replay row.
RELAID = "through_seat_pull"


def matter_id_of(row: Any, seat: Any) -> str:
    """The chronology's matter id from its own ledger row, by the runner row's matter number; "" when it is an
    update, names no matter, or the seat holds no row of it. Reads only."""
    from workspace_broker.medchron_ledger import MedchronLedger

    if seat is None or "matter" not in row.inputs or row.inputs.get("revise") or row.inputs.get("update"):
        return ""
    query = {"table": MedchronLedger.JOBS, "id_col": MedchronLedger.ID, "cols": ["matter_id", "matter_number"],
             "matter_number": str(row.inputs["matter"])}  # fmt: skip
    try:
        rec = seat("ledger_row", query)
    except Exception:  # noqa: BLE001 - an unreadable record is no record: the home's own gap is named instead
        return ""
    return str(rec.get("matter_id") or "") if rec.get("ok") else ""


@dataclass
class _Laying:
    """What the chronology's own lay-out reads of its sitting (chron_layout ``lay_out``), and nothing else."""

    home: Path
    seat: Any
    matter_id: str
    update: bool = False
    facts: dict[str, Any] = field(default_factory=dict)


def relay_chron(row: Any, seat: Any, out: Path, tools: Any = None) -> tuple[Path | None, str]:
    """(the laid-out inputs folder, "") for a cleaned runner-only chronology, laid out again by the chronology's own
    code into ``out``; else (None, why): no matter id, or the lay-out's own ending."""
    from workrunner_adapters import chron_layout, chron_records

    matter_id = matter_id_of(row, seat)
    if not matter_id:
        return None, "no_matter_record"
    home = out / "relaid"
    why = chron_layout.lay_out(_Laying(home, seat, matter_id), tools or chron_records.Poppler())  # type: ignore[arg-type]
    return (home / "inputs", "") if why is None else (None, str(why))


__all__ = ["RELAID", "matter_id_of", "relay_chron"]
