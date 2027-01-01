"""What a seat is for: the capabilities a seat authors, and the one predicate that says so.

WHY THIS EXISTS (ADR 0100, 2026-10-31). Every seat ran the same image and the image
started everything in it: the runner, every kind's boot fetches and checks, every
kind's gateway tools, the Smokeball webhook routes. On the 1 GB seats that left 15-60
MB free, and captain-mark stopped heartbeating for 24 minutes. Nothing asked what the
seat was for, because nothing could: there was no single answer to ask.

THE MODEL. There is one Operator. A seat is the core every Operator has plus the
capabilities its engagement authored. Authored is DERIVED from config the seat
already carries, never a separate flag that can disagree with it:

* a kind of work is authored when a persona enables the kind's skill;
* a connector capability is authored when the seat binds that connector backend.

Nothing here reads ``vertical`` or a customer slug. A seat that
needs a kind says so by enabling its skill, whatever business it is in.

ONE SOURCE. Boot (``entrypoint.sh``), the gateway plugins, translate, the self-test
and the release controller all ask this module, so what runs, what is offered to
the model and what is checked cannot drift apart. Shell callers use the CLI::

    python -I -m shared.capabilities work-kinds <customer.yaml>        # authored lanes, one per line
    python -I -m shared.capabilities connector <name> <customer.yaml>  # exit 0 iff authored

The image installs ``shared`` in the Hermes venv, so this runs before the overlay
is on any path. The file is read with the one shared reader (``shared.seat_config``).

READ FAILURES. Boot adopts only a customer.yaml the on-box validator accepted
(entrypoint.sh, before any work of a kind starts), so an unreadable file here means something
is badly wrong. The readers return "nothing authored" and say why on stderr; callers
that must not lose a capability on a transient read (the skills prune) check
:func:`read` themselves and keep what they have.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from shared import seat_config

#: Kind of work -> the skill whose being enabled authors it. The runner's own constants
#: (jobs/*_work_kind.py ``SKILL``) must agree; tests/test_capabilities.py pins them.
WORK_KINDS: dict[str, str] = {
    "medchron": "medical-chronology-maintainer",
    "demand": "demand-letter-drafter",
    "drafting": "document-drafter",
    "litigation": "litigation-status",
    "negotiation": "negotiation-watch",
    "note": "smd-note",
    "records": "matter-records",
}

#: Connector capability -> the ``connectors.<name>.backend`` values that author it.
CONNECTOR_BACKENDS: dict[str, frozenset[str]] = {
    "smokeball": frozenset({"mcp:smokeball"}),
}


def read(path: str | Path) -> dict[str, Any] | None:
    """The parsed customer.yaml, in the words every reader asks for, or None when it cannot be read as a mapping."""
    try:
        doc = seat_config.load(path, encoding="utf-8", on_missing="raise")
    except Exception as exc:  # noqa: BLE001 - every failure means the same thing here
        print(f"capabilities: cannot read {path}: {exc}", file=sys.stderr)
        return None
    return doc if isinstance(doc, dict) else None


def enabled_skills(doc: dict[str, Any] | None) -> set[str]:
    """Skill names any persona enables (``enabled`` absent counts as enabled)."""
    names: set[str] = set()
    for persona in (doc or {}).get("personas") or []:
        if not isinstance(persona, dict):
            continue
        for skill in persona.get("skills") or []:
            if (
                isinstance(skill, dict)
                and skill.get("enabled") is not False
                and isinstance(skill.get("name"), str)
            ):
                names.add(skill["name"].strip())
    return names


def authored_work_kinds(doc: dict[str, Any] | None) -> list[str]:
    """The kinds of work this seat authors, in :data:`WORK_KINDS` order."""
    skills = enabled_skills(doc)
    return [work_kind for work_kind, skill in WORK_KINDS.items() if skill in skills]


def authors_work_kind(doc: dict[str, Any] | None, work_kind: str) -> bool:
    return work_kind in authored_work_kinds(doc)


def authors_connector(doc: dict[str, Any] | None, name: str) -> bool:
    """True iff an enabled connector binds one of ``name``'s backends."""
    backends = CONNECTOR_BACKENDS.get(name)
    if not backends:
        raise KeyError(f"unknown connector capability {name!r}")
    connectors = (doc or {}).get("connectors") or {}
    if not isinstance(connectors, dict):
        return False
    return any(
        isinstance(c, dict) and c.get("enabled") is not False and c.get("backend") in backends
        for c in connectors.values()
    )


def _main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "work-kinds":
        doc = read(argv[1])
        if doc is None:
            # Cannot evaluate is not "no kinds of work": boot then starts every kind of work and the
            # self-test runs every kind check (a client must not lose one to a bad read).
            return 3
        for work_kind in authored_work_kinds(doc):
            print(work_kind)
        return 0
    if len(argv) == 3 and argv[0] == "connector":
        return 0 if authors_connector(read(argv[2]), argv[1]) else 1
    print(
        "usage: python -m shared.capabilities work-kinds <customer.yaml> | connector <name> <customer.yaml>",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
