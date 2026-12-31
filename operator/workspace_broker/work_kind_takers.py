"""Whether the firm's workspace takes a kind of job on this seat (2026-12-07).

THE SEAT'S SWITCH, READ HERE TOO. A kind the firm's own workspace finishes (the work
runner, ``operator/document_deliverables/runs``) is switched on for a seat by closing the seat's
own route for it: its lane-proof is revoked with ``taken_by: workrunner``, in the
authored ``lane-proofs.yaml`` or as the last ``jobs lane-proof revoke --taken-by
workrunner`` event in ``lane-proofs.runtime.json``. The runner's gate
(``runners/tasks/tasks/work_kind_proof.py``, ``Proofs.revocation``) then holds a job of
that kind unrun, and the request card says the workspace takes it
(``hermes-smd-overlay/shared/work_kind_proofs.py``). The broker reads the same two
root-owned files the same way, so a rule that hands a request to SMD by hand can
hand it to the workspace instead when that kind is the workspace's
(``drafting_route``). The workspace claims a kind only when the seat's entry in
``ops-machine/workspaces.json`` lists it in ``workrunner.enabled_kinds``
(``document_deliverables/pickup/candidates.py``): a second switch, kept in step with this
one by ``ops-machine/tests/test_workrunner_kinds_built.py``, which fails
on a kind closed here and not claimed there, or claimed there and not closed here.

The rule, as ``work_kind_proof.Proofs.revocation`` reads it: an authored revocation
decides first (``taken_by`` as authored); otherwise the key's LAST runtime event,
when it is ``revoked``, decides. Read-only and never raises: a missing or
unreadable file takes nothing, so every rule stays as it was.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from records_contract import both_names

from . import seat_layout

#: The directory both files are in, and the name that moves it (the overlay's and the runner's own).
DIR_ENV = "SMD_KIND_PROOFS_DIR"
AUTHORED_NAME = "lane-proofs.yaml"
RUNTIME_NAME = "lane-proofs.runtime.json"
#: The one taker a revocation may name (``work_kind_proof.TAKERS``).
DOCUMENT_DELIVERABLES = "workrunner"


def _dir() -> Path:
    return Path(os.environ.get(DIR_ENV, "").strip() or seat_layout.TASKS_RUN)


def _authored(base: Path, key: str) -> str | None:
    """The authored revocation's ``taken_by`` for ``key`` ("" when it names none), or None when the
    authored file does not revoke it or cannot be read."""
    path = base / AUTHORED_NAME
    try:
        import yaml

        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 - an unreadable seed takes nothing, and every rule stays as it was
        return None
    revoked = doc.get("revoked") if isinstance(doc, dict) else None
    for item in revoked if isinstance(revoked, list) else []:
        if isinstance(item, dict) and str(item.get("key") or "") == key:
            return str(item.get("taken_by") or "")
    return None


def _runtime(base: Path, key: str) -> dict[str, Any] | None:
    """The key's last runtime event, or None."""
    try:
        doc = json.loads((base / RUNTIME_NAME).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - an unreadable event file takes nothing, and every rule stays as it was
        return None
    events = doc.get("events") if isinstance(doc, dict) else None
    last = None
    for event in events if isinstance(events, list) else []:
        if (
            isinstance(event, dict)
            and str(event.get("key") or "") == key
            and event.get("event") in ("proven", "revoked")
        ):
            last = event
    return last


def taken_by_workspace(key: str) -> bool:
    """True when this seat's route for ``key`` is closed because the firm's workspace takes it."""
    base = _dir()
    authored = _authored(base, key)
    if authored is not None:
        return authored == DOCUMENT_DELIVERABLES
    last = _runtime(base, key)
    return bool(last and last.get("event") == "revoked" and last.get("taken_by") == DOCUMENT_DELIVERABLES)


def authored_list(key: str) -> list[str]:
    """A top-level list in the seat's authored ``lane-proofs.yaml`` (the hand-over switch,
    ``handover_reasons``, workspace_broker/handover.py), as strings; [] when absent or unreadable."""
    try:
        import yaml

        doc = yaml.safe_load((_dir() / AUTHORED_NAME).read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 - an unreadable seed switches nothing on
        return []
    found = both_names.switch(doc, key) if isinstance(doc, dict) else None
    return [str(v) for v in found if isinstance(v, str)] if isinstance(found, list) else []


__all__ = ["AUTHORED_NAME", "DIR_ENV", "RUNTIME_NAME", "DOCUMENT_DELIVERABLES", "authored_list", "taken_by_workspace"]
