"""The bench's slots, read from set.yaml, with the document kinds taken from their one list."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

OPERATOR = Path(__file__).resolve().parents[1]
SET = Path(__file__).resolve().parent / "set.yaml"
CLASSES = ("control", "read", "draft")
FIELDS = frozenset({"slot", "kind", "class", "property", "expect", "fail_looks_like", "case", "source_row"})


class SetRefused(ValueError):
    """set.yaml does not say what it must: nothing is run."""


@dataclass(frozen=True)
class Slot:
    slot: str
    kind: str | None
    klass: str
    property: str | None
    expect: dict[str, Any]
    fail_looks_like: str
    case: str | None = None
    source_row: str | None = None
    waiting_on_kinds_list: bool = False


def _slot(raw: dict[str, Any], waiting: bool = False) -> Slot:
    name = raw.get("slot")
    if set(raw) != FIELDS or not name:
        raise SetRefused(f"slot {name}: its fields are exactly {sorted(FIELDS)}")
    if raw["class"] not in CLASSES:
        raise SetRefused(f"slot {name}: class is one of {CLASSES}")
    if not str(raw["fail_looks_like"] or "").strip():
        raise SetRefused(f"slot {name}: fail_looks_like is required")
    if (raw["class"] == "control") != bool(raw["property"]):
        raise SetRefused(f"slot {name}: a control slot names the rule it proves, and only a control slot does")
    return Slot(
        slot=str(name),
        kind=raw["kind"],
        klass=raw["class"],
        property=raw["property"],
        expect=dict(raw["expect"] or {}),
        fail_looks_like=str(raw["fail_looks_like"]),
        case=raw["case"],
        source_row=raw["source_row"],
        waiting_on_kinds_list=waiting,
    )


def listed_kinds(path: Path) -> list[str]:
    return [str(k["key"]) for k in yaml.safe_load(path.read_text(encoding="utf-8"))["kinds"]]


def load(path: Path = SET, root: Path = OPERATOR) -> list[Slot]:
    """Every slot: each kind's by the rule, then the ones written out. ``root``: what the kinds list is under."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    rule = doc["kinds"]
    listed = listed_kinds(root / rule["list"])
    waiting = [k for k in rule["waiting"] if k not in listed]
    out = [
        _slot({k: v for k, v in made.items() if k != "suffix"} | {"slot": kind + made["suffix"], "kind": kind}, late)
        for kind, late in [(k, False) for k in listed] + [(k, True) for k in waiting]
        for made in rule["slots"]
    ]
    for raw in doc["slots"]:
        if raw.get("kind") not in (None, *listed, *waiting):
            raise SetRefused(f"slot {raw.get('slot')}: its kind is in no list")
        out.append(_slot(raw, raw.get("kind") in waiting))
    names = [s.slot for s in out]
    if twice := sorted({n for n in names if names.count(n) > 1}):
        raise SetRefused(f"named twice: {twice}")
    return out


__all__ = ["CLASSES", "OPERATOR", "SET", "SetRefused", "Slot", "listed_kinds", "load"]
