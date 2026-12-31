"""The kinds of job proven on this seat, as the request cards read them.

The seat's lane-proof gate lives in ss-console's jobs runner
(``operator/runners/tasks/tasks/work_kind_proof.py``): the root daemon holds a
job whose kind is not proven, and notes ``task_for_workspace: <key>`` on its ledger
row. This module is the READ side the gate's heartbeat leg needs to page SMD
(``request_cards``): the same two root-owned files, read the same way.

* ``kind-proofs.yaml``          the authored seed and revocations, from the vault;
* ``kind-proofs.runtime.json``  events ``jobs lane-proof accept|revoke`` appends.

A key is proven when the authored file does not revoke it and either its last
runtime event is ``proven`` or it has none and the authored file proves it.
Both repos pin that rule to the same cases
(``tests/contract/lane_proofs_cases.json``, mirrored byte for byte with
ss-console's ``operator/contracts/work-kind-proofs-cases.json``).

Read-only, never raises: an unreadable file is a ``problem`` and proves
nothing, so a hold still pages (as ``unreadable``) and an in-turn ask is not
paged off a record the gate could not read.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from records_contract import both_names

from shared import seat_layout

DEFAULT_DIR = seat_layout.TASKS_RUN
DIR_ENV = "SMD_KIND_PROOFS_DIR"
AUTHORED_NAME = "kind-proofs.yaml"
RUNTIME_NAME = "kind-proofs.runtime.json"
HOLD_PREFIX = "task_for_workspace:"
#: The same note on a row written before 2026-12-30.
OLDER_HOLD_PREFIX = "lane_unproven:"
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}(?:\.[a-z0-9_]{1,40})?$")


@dataclass
class Proofs:
    proven: dict[str, dict[str, Any]] = field(default_factory=dict)
    revoked: set[str] = field(default_factory=set)
    problems: list[str] = field(default_factory=list)
    #: Why and when each key's proof was revoked: the authored file's ``revoked``
    #: entries, and every key whose LAST runtime event is ``revoked`` (``jobs
    #: lane-proof revoke``). Before 2026-12-07 a runtime revocation read as
    #: ``never_proven``, and a job waiting on a lane SMD had closed on purpose (the
    #: work runner in the firm's workspace takes that kind) paged team@ as a new kind
    #: of ask, with a proof run to make.
    closed: dict[str, dict[str, str]] = field(default_factory=dict)

    def is_proven(self, key: str) -> bool:
        return key in self.proven and key not in self.revoked

    def skill_proven(self, skill: str) -> bool:
        """An in-turn skill is proven when it, or any of its job kinds, is."""
        return any(
            self.is_proven(k) for k in self.proven if k == skill or k.startswith(skill + ".")
        )

    def why(self, key: str) -> str:
        """The card's closed reason vocabulary."""
        if key in self.revoked or key in self.closed:
            return "revoked"
        return "unreadable" if self.problems else "never_proven"

    def card_why(self, key: str) -> dict[str, str]:
        """A held job's card fields: ``why``, and a revoked key's ``revocation``."""
        return {"why": self.why(key), **self.revocation(key)}

    def revocation(self, key: str) -> dict[str, str]:
        """``{"revoked_why", "revoked_at"}`` for a revoked key (each "" when not
        recorded), or {}: what the card says about a route that was closed."""
        got = self.closed.get(key)
        if got is None:
            return {}
        out = {"revoked_why": got.get("why", "")[:300], "revoked_at": got.get("at", "")[:40]}
        return {**out, **({"revoked_taken_by": got["taken_by"]} if got.get("taken_by") else {})}


#: Who may take a kind whose seat route is closed (a revocation's ``taken_by``,
#: ss-console ``tasks/work_kind_proof.TAKERS``): only then does the card say who takes it.
TAKERS = frozenset({"workrunner"})


def _closed(entry: dict) -> dict[str, str]:
    """A revocation as the card reads it: why, when, and who takes the kind now."""
    taken = entry.get("taken_by")
    return {
        "why": str(entry.get("why") or ""),
        "at": str(entry.get("at") or ""),
        "taken_by": str(taken) if taken in TAKERS else "",
    }


def _parse(text: str) -> tuple[dict, dict, list]:
    """The authored document, its ``lanes`` and its ``revoked``, as the gate reads
    them; ValueError (or a YAML error) when it cannot read them."""
    import yaml

    doc = yaml.safe_load(text) or {}
    if not isinstance(doc, dict):
        raise ValueError("shape")
    work_kinds, revoked = doc.get("lanes") or {}, doc.get("revoked") or []
    if not isinstance(work_kinds, dict) or not isinstance(revoked, list):
        raise ValueError("shape")
    return doc, work_kinds, revoked


def authored_problems(data: bytes) -> list[str]:
    """Why these bytes cannot be ADOPTED as the seat's ``kind-proofs.yaml``, or []
    when they can (the root adopter, ``config_applier.work_kind_proofs``, keeps the
    copy it has on any). The full check, ``python -m tasks.work_kind_proof``, runs
    before anything is published; this is the seat's guard against a torn or
    garbled fetch, read the way the gate reads the file, and stricter in one
    respect: a document with no ``lanes`` key or not ``schema: 1`` is refused,
    because reading it would un-prove every lane at once."""
    try:
        doc, _work_kinds, _revoked = _parse(data.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - every unreadable shape is one refusal
        return [f"{AUTHORED_NAME} unreadable: {type(exc).__name__}"]
    problems = [] if doc.get("schema") == 1 else ["schema must be 1"]
    return problems + ([] if "lanes" in doc else ["no lanes mapping"])


def _authored(path: Path, out: Proofs) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        out.problems.append(f"{AUTHORED_NAME} absent")
        return {}
    try:
        _doc, work_kinds, revoked = _parse(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - see the module note
        out.problems.append(f"{AUTHORED_NAME} unreadable: {type(exc).__name__}")
        return {}
    for item in revoked:
        key = str(item.get("key") or "") if isinstance(item, dict) else ""
        if KEY_RE.match(key):
            out.revoked.add(key)
            out.closed[key] = _closed(item)
    return {str(k): dict(v or {}) for k, v in work_kinds.items() if KEY_RE.match(str(k))}


def proofs_dir(directory: str | Path | None = None) -> Path:
    """The directory the gate reads both files from: ``directory``, else
    ``$SMD_KIND_PROOFS_DIR``, else the jobs run dir (a bind mount of the seat's
    jobs tree, so a file written here is the one every reader sees)."""
    return Path(directory or os.environ.get(DIR_ENV) or DEFAULT_DIR)


def load(directory: str | Path | None = None) -> Proofs:
    base = proofs_dir(directory)
    out = Proofs()
    proven = _authored(base / AUTHORED_NAME, out)
    runtime = base / RUNTIME_NAME
    try:
        doc = (
            json.loads(runtime.read_text(encoding="utf-8")) if runtime.is_file() else {"events": []}
        )
        events = doc.get("events") if isinstance(doc, dict) else None
        if not isinstance(events, list):
            raise ValueError("no events list")
    except Exception as exc:  # noqa: BLE001 - see the module note
        out.problems.append(f"{RUNTIME_NAME} unreadable: {type(exc).__name__}")
        return out
    for e in events:
        key = str(e.get("key") or "") if isinstance(e, dict) else ""
        if not KEY_RE.match(key):
            continue
        if e.get("event") == "proven":
            proven[key] = dict(e)
            if key not in out.revoked:
                out.closed.pop(key, None)
        elif e.get("event") == "revoked":
            proven.pop(key, None)
            out.closed[key] = _closed(e)
    out.proven = proven
    return out


def held_key(reason: object) -> str | None:
    """The lane key a ledger row's hold note names, or None."""
    if not isinstance(reason, str) or not reason.startswith((HOLD_PREFIX, OLDER_HOLD_PREFIX)):
        return None
    key = reason.partition(":")[2].strip()
    return key if KEY_RE.match(key) else None


def hands_over_requests(directory: str | Path | None = None) -> bool:
    """Whether this seat hands a firm person's job requests to the firm's workspace: ``request`` in the authored
    file's ``handed_reasons``, read as ss-console's broker reads it (``workspace_broker/handover.py``
    ``switched_on``). False when absent or unreadable: the seat then answers as it did before the switch."""
    try:
        doc, _work_kinds, _revoked = _parse(
            (proofs_dir(directory) / AUTHORED_NAME).read_text(encoding="utf-8")
        )
    except Exception:  # noqa: BLE001 - an unreadable file switches nothing on
        return False
    found = both_names.switch(doc, "handover_reasons")
    return isinstance(found, list) and "request" in found


def switch_said(path: Path) -> str:
    """What one authored file says of the hand-over switch, by either name of its keys: the boot moves the file to its
    new name and compares the two (``entrypoint-work-kinds.sh``)."""
    if not path.is_file():
        return "absent"
    try:
        doc, _work_kinds, _revoked = _parse(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - said, and compared, like any other answer
        return "unreadable"
    said = {new: both_names.switch(doc, known) for new, known in both_names.SWITCHES.items()}
    return " ".join(
        f"{k}={','.join(map(str, v)) if isinstance(v, list) else v}" for k, v in said.items()
    )


__all__ = [
    "DIR_ENV",
    "HOLD_PREFIX",
    "KEY_RE",
    "Proofs",
    "authored_problems",
    "hands_over_requests",
    "held_key",
    "load",
    "proofs_dir",
    "switch_said",
]


if __name__ == "__main__":
    print(switch_said(Path(sys.argv[1])))
