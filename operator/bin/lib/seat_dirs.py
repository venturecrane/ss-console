"""Which directories under ``operator/customers/`` are seats. The one rule.

A directory is a SEAT when all of these hold:

* its name does not start with ``_`` (``_template``, the one provisioning scaffold, whose presets live under
  ``_template/presets/``, is not a seat);
* its name does not start with ``.``;
* its name does not contain ``.decommissioned.`` (a retired seat is kept as a
  ``<slug>.decommissioned.<date>`` tombstone by ``bin/lib/decommission.py``
  step 08; it is a historical record, never a seat);
* it holds a ``customer.yaml``;
* its name is a valid slug (:data:`SLUG_RE`).

This module is the Python home of that rule. The TypeScript home is
``scripts/lib/seat-inventory.ts`` and the bash home is
``scripts/lib/seat-dir.sh``; ``tests/seat-inventory.test.ts`` runs all three
against one fixture tree (scaffolds, a tombstone, a dir with no customer.yaml)
and fails if they disagree. Every Python enumeration of seats goes through
:func:`seat_slugs` rather than re-deriving a filter, because the hand-written
filters drifted: one excluded only ``_template`` and counted the other two
scaffolds as seats, several counted tombstones.

Stdlib only, no package-relative imports, so every script under ``operator/bin``
can use it whatever its import style.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Optional, Union

# Canonical seat slug shape (#2285). bin/lib/fleet/ids.py re-exports this.
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,38}[a-z0-9]$")

TOMBSTONE_MARKER = ".decommissioned."

#: The authored seat file every seat directory holds.
CUSTOMER_FILE = "customer.yaml"


def customer_file(customers_dir: Union[str, Path], slug: str) -> Path:
    """The authored ``customer.yaml`` of seat ``slug`` under ``customers_dir``.

    The one place the path ``operator/customers/<slug>/customer.yaml`` is put
    together on the laptop. It names the file and reads nothing: whether a
    missing file is an error is the caller's, as it always was (decommission
    reads a tombstoned seat's absent file as None; the readiness tools exit).
    Parse it with ``bin.lib.seat_config``.
    """
    return Path(customers_dir) / slug / CUSTOMER_FILE


def skip_reason(name: str) -> Optional[str]:
    """Why a directory NAME is not a seat, or None when the name could be one.

    ``scaffold`` / ``tombstone`` / ``hidden``. A name that passes still needs a
    customer.yaml and a valid slug to be a seat (:func:`is_seat_dir`).
    """
    if name.startswith("_"):
        return "scaffold"
    if name.startswith("."):
        return "hidden"
    if TOMBSTONE_MARKER in name:
        return "tombstone"
    return None


def is_seat_dir(path: Union[str, Path]) -> bool:
    p = Path(path)
    return (
        p.is_dir()
        and skip_reason(p.name) is None
        and (p / CUSTOMER_FILE).is_file()
        and SLUG_RE.match(p.name) is not None
    )


def seat_slugs(customers_dir: Union[str, Path]) -> list[str]:
    """Every seat slug under ``customers_dir``, sorted. Empty when it is absent."""
    root = Path(customers_dir)
    if not root.is_dir():
        return []
    return sorted(name for name in os.listdir(root) if is_seat_dir(root / name))


# ``fly_app:`` with a YAML null value on its own line. seat.yaml is a flat file;
# scripts/lib/seat-inventory.ts is the strict parser, this is read as text so the
# stdlib-only callers need no PyYAML.
_NULL_APP_RE = re.compile(r"^fly_app:[ \t]*(?:null|Null|NULL|~)?[ \t]*(?:#.*)?$", re.MULTILINE)


def unprovisioned_slugs(customers_dir: Union[str, Path]) -> set[str]:
    """Seats whose ``seat.yaml`` authors ``fly_app: null``: authored, no app yet.

    Such a seat has no Machine, no mailbox credential and no release to take, so
    tooling that ACTS on a seat (``fleet release``'s rings, the daily send
    reconciler's mailbox reads) leaves it out rather than holding or failing on
    it every run. A seat.yaml that cannot be read counts as PROVISIONED: the
    seat stays in, and whatever acts on it fails loudly, never skips silently.
    """
    root = Path(customers_dir)
    out: set[str] = set()
    for slug in seat_slugs(root):
        try:
            text = (root / slug / "seat.yaml").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if _NULL_APP_RE.search(text):
            out.add(slug)
    return out


# ``paused: <reason>`` on its own line. A YAML null or an empty value is not a
# pause. scripts/lib/seat-inventory.ts holds the value to one line.
_PAUSED_RE = re.compile(r"^paused:[ \t]*(?P<value>.*?)[ \t]*$", re.MULTILINE)
_NULLS = {"", "null", "Null", "NULL", "~"}


def _paused_reason(text: str) -> Optional[str]:
    """The reason a seat.yaml text authors under ``paused:``, or None."""
    match = _PAUSED_RE.search(text)
    if not match:
        return None
    value = match.group("value")
    if value.startswith(("'", '"')):
        quote = value[0]
        end = value.rfind(quote)
        value = value[1:end] if end > 0 else value[1:]
        if quote == "'":
            value = value.replace("''", "'")
    else:
        value = value.split(" #", 1)[0].strip()
        if value in _NULLS:
            return None
        if value[:1] in ("|", ">"):
            return "paused (reason in seat.yaml)"
    return value.strip() or None


def paused_slugs(customers_dir: Union[str, Path]) -> dict[str, str]:
    """Seats whose ``seat.yaml`` authors ``paused: <reason>``: slug -> reason.

    A paused seat is stopped on purpose (its Machine is off and autostart is
    off), so a monitor that reads its ledger over the seam either fails or
    wakes it, and one that grades its heartbeat alarms on a silence somebody
    chose. Every monitor skips it and NAMES it as paused in its output, never
    silently. A seat.yaml that cannot be read counts as NOT paused: the seat
    stays in, and whatever reads it fails loudly.
    """
    root = Path(customers_dir)
    out: dict[str, str] = {}
    for slug in seat_slugs(root):
        try:
            text = (root / slug / "seat.yaml").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        reason = _paused_reason(text)
        if reason:
            out[slug] = reason
    return out


def without_paused(slugs: list[str], customers_dir: Union[str, Path], tool: str, stream=None) -> list[str]:
    """``slugs`` less the paused seats, each skipped one named on ``stream``.

    The line goes to stderr by default so a ``--json`` report stays parseable;
    a scheduled run's log carries both streams.
    """
    paused = paused_slugs(customers_dir)
    out = stream if stream is not None else sys.stderr
    kept = []
    for slug in slugs:
        if slug in paused:
            print(f"{tool}: SKIP {slug}: paused: {paused[slug]}", file=out)
        else:
            kept.append(slug)
    return kept


if __name__ == "__main__":  # parity probe for tests/seat-inventory.test.ts
    import json
    import sys

    print(json.dumps(seat_slugs(sys.argv[1])))
