"""What the seat's installed spec store says about firm rules. Read-only, stdlib only (2026-12-02).

The root spec applier writes the store (``seat_layout.SPECS``, root-owned, 0755/0644,
readable by the broker) and commits it with ``manifest.json``: every property's
body (``classes/<class>/<property>.md``) and ``wording.json`` are named there
with the sha256 of the bytes the applier wrote. A file whose digest does not
match its manifest is mid-rewrite or damaged, and is UNUSABLE: it is never read
as "the rule is absent".

A firm rule is in the store when its id (the proposal id) is an installed
adjustment of a property's body (each renders as one ``- [rule <id>] (...)``
line, ``spec_applier.applier.render_spec``) or a rule of ``wording.json``. The
body is the test that covers every rule: a rule with no document kinds is never
written to ``wording.json`` (overlay ``shared/wording_rules.py`` ``_rule``), so
its absence there says nothing.

THE CEILING. ``spec_applier.applier.MAX_ADJUSTMENTS`` is how many adjustments one
property may carry; one more refuses the whole spec document. The broker runs in
its own venv and cannot import the overlay, so :func:`adjustment_cap` reads the
number from that module's source (the seat's installed copy first, this repo's
copy otherwise) instead of restating it. ``None`` when it cannot be read.

Ids and counts only; never a rule's words.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import seat_layout

PRESENT = "present"
ABSENT = "absent"
UNUSABLE = "unusable"

WORDING_REL = "classes/work_product/wording.json"
#: Where the ceiling lives: the applier module, by its name and the constant's.
CAP_MODULE = ("spec_applier", "applier.py")
CAP_NAME = "MAX_ADJUSTMENTS"
#: One kept rule, whichever word the applier names it by: ``rule``, or ``learned`` (``spec_applier.render``).
_RULE_LINE = re.compile(r"^- \[(?:rule|learned) ([0-9a-f]{8})\] \(", re.MULTILINE)


def spec_dir() -> Path:
    """The seat's installed spec store, where the entrypoint has the applier write it."""
    return Path(seat_layout.SPECS)


def _vouched(root: Path, manifest: dict[str, Any], section: str, rel: str) -> bytes | None:
    """The file's bytes when the manifest names it with their digest, else None."""
    entry = (manifest.get(section) or {}).get(rel)
    if not isinstance(entry, dict):
        return None
    try:
        blob = (root / rel).read_bytes()
    except OSError:
        return None
    return blob if entry.get("sha256") == hashlib.sha256(blob).hexdigest() else None


def wording_rules(root: str | Path) -> tuple[list[dict[str, Any]] | None, str]:
    """The installed wording rules, or ``(None, why)`` when the store cannot be
    trusted. The kinds' reader's checks: the manifest names the file and its
    digest matches."""
    root = Path(root)
    try:
        manifest = json.loads((root / "manifest.json").read_text("utf-8"))
        (root / WORDING_REL).stat()
    except FileNotFoundError:
        return [], "no wording store yet"
    except (OSError, ValueError) as exc:
        return None, f"the wording store cannot be read: {type(exc).__name__}"
    blob = _vouched(root, manifest if isinstance(manifest, dict) else {}, "wordings", WORDING_REL)
    if blob is None:
        return None, "wording.json does not match the digest its manifest names"
    try:
        rules = json.loads(blob.decode("utf-8")).get("rules")
    except (ValueError, AttributeError):
        return None, "wording.json is not valid JSON"
    return (rules if isinstance(rules, list) else []), "ok"


@dataclass(frozen=True)
class Store:
    """``props``: ``"<class>.<property>"`` to its installed rule ids, ``None``
    for a body that is mid-rewrite. ``wording``: the ids in ``wording.json``,
    ``None`` when it cannot be trusted. ``usable`` false: nothing can be read."""

    props: dict[str, frozenset[str] | None] = field(default_factory=dict)
    wording: frozenset[str] | None = frozenset()
    usable: bool = True
    why: str = "ok"

    def presence(self, proposal_id: str, key: str = "") -> str:
        """PRESENT if any vouched file carries the id. Not found: with ``key``
        (the rule's own ``<class>.<property>``) only that body decides, so a
        different property mid-rewrite never holds the answer back (review
        2026-12-02); without it any file that could not be trusted does.
        UNUSABLE then, ABSENT otherwise."""
        sets = [*self.props.values(), self.wording]
        if any(ids is not None and proposal_id in ids for ids in sets):
            return PRESENT
        if not self.usable:
            return UNUSABLE
        if key:
            return UNUSABLE if self.props.get(key, frozenset()) is None else ABSENT
        return UNUSABLE if any(ids is None for ids in sets) else ABSENT

    def counts(self) -> dict[str, int | None]:
        """Installed adjustments per property; ``None`` for one mid-rewrite."""
        return {key: (None if ids is None else len(ids)) for key, ids in sorted(self.props.items())}


def read_store(root: str | Path | None = None) -> Store:
    """Everything the store says, read once."""
    base = Path(root) if root is not None else spec_dir()
    try:
        manifest = json.loads((base / "manifest.json").read_text("utf-8"))
    except FileNotFoundError:
        return Store(why="no spec store yet")
    except (OSError, ValueError) as exc:
        return Store(wording=None, usable=False, why=f"the manifest cannot be read: {type(exc).__name__}")
    if not isinstance(manifest, dict):
        return Store(wording=None, usable=False, why="the manifest is not an object")
    props: dict[str, frozenset[str] | None] = {}
    for rel, entry in (manifest.get("specs") or {}).items():
        if not isinstance(entry, dict):
            continue
        key = f"{entry.get('class')}.{entry.get('property')}"
        blob = _vouched(base, manifest, "specs", rel)
        props[key] = None if blob is None else frozenset(_RULE_LINE.findall(blob.decode("utf-8", "replace")))
    rules, why = wording_rules(base)
    wording = None if rules is None else frozenset(str(r.get("rule_id") or "") for r in rules if isinstance(r, dict))
    return Store(props=props, wording=wording, why=why if rules is None else "ok")


def _cap_sources() -> list[Path]:
    module, name = CAP_MODULE
    seat = sorted(Path(seat_layout.HERMES_VENV).glob(f"lib/python*/site-packages/{module}/{name}"))
    repo = Path(__file__).resolve().parents[1] / "hermes-smd-overlay" / module / name
    return [*seat, repo]


def adjustment_cap() -> int | None:
    """The applier's own ceiling, read from its source; ``None`` if unreadable."""
    for path in _cap_sources():
        try:
            tree = ast.parse(path.read_text("utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == CAP_NAME for t in node.targets):
                try:
                    value = ast.literal_eval(node.value)
                except ValueError:
                    return None
                return value if isinstance(value, int) and value > 0 else None
    return None


__all__ = [
    "ABSENT",
    "PRESENT",
    "UNUSABLE",
    "Store",
    "adjustment_cap",
    "read_store",
    "spec_dir",
    "wording_rules",
]
