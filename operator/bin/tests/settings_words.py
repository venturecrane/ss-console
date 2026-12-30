"""A customer.yaml rewritten in the new settings words: the inverse of the contract, read from the contract.

Written on its own, not with ``shared.seat_config``, so the two can disagree."""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import yaml

OPERATOR = Path(__file__).resolve().parents[2]
CONTRACT: dict[str, Any] = yaml.safe_load((OPERATOR / "contracts" / "client-settings-names.yaml").read_text("utf-8"))
CUSTOMERS = OPERATOR / "customers"
#: Every customer.yaml in the tree, and those of seats that run today.
EVERY = sorted([*CUSTOMERS.glob("*/customer.yaml"), *CUSTOMERS.glob("_template/presets/*/customer.yaml")])
LIVE = [p for p in sorted(CUSTOMERS.glob("*/customer.yaml")) if ".decommissioned." not in p.parent.name]

Choose = Callable[[str], bool]


def places(doc: Any, at: str) -> Iterator[tuple[str, Any]]:
    """(where, node) for every node of ``doc`` that the contract path ``at`` names, whatever its shape."""
    found: list[tuple[str, Any]] = [("", doc)]
    for step in at.split("."):
        name = step.removesuffix("[]")
        found = [(f"{w}.{name}", n[name]) for w, n in found if isinstance(n, dict) and name in n]
        if name != step:
            found = [(f"{w}[{i}]", item) for w, n in found if isinstance(n, list) for i, item in enumerate(n)]
    yield from found


def _rename(node: dict[Any, Any], old: str, new: str) -> None:
    """In place, the key's position kept."""
    pairs = [(new if key == old else key, value) for key, value in node.items()]
    node.clear()
    node.update(pairs)


def _respell(doc: Any, rule: dict[str, Any], back: dict[str, str], choose: Choose) -> None:
    parent, _, last = rule["at"].rpartition(".")
    holders = places(doc, rule["at"]) if rule.get("each_value") else places(doc, parent)
    for where, node in holders:
        if not isinstance(node, dict):
            continue
        for key in list(node) if rule.get("each_value") else [last]:
            value = node.get(key)
            if isinstance(value, str) and value in back and choose(f"{where}.{key}="):
                node[key] = back[value]


def in_new_words(doc: Any, choose: Choose = lambda where: True) -> Any:
    """``doc`` (in the old words) in the new ones, at each place ``choose`` says yes to."""
    out = copy.deepcopy(doc)
    for rule in CONTRACT["values"]:
        _respell(out, rule, {old: new for new, old in rule["map"].items()}, choose)
    for rule in reversed(CONTRACT["keys"]):  # children first: a path is written with the old words above it
        for where, node in places(out, rule["at"]):
            if isinstance(node, dict) and rule["old"] in node and choose(f"{where}.{rule['old']}"):
                _rename(node, rule["old"], rule["new"])
    return out


def in_old_words(doc: Any) -> Any:
    """``doc`` in the old words, whichever it was written in (never both: the validator refuses that)."""
    out = copy.deepcopy(doc)
    for rule in CONTRACT["keys"]:  # parents first: a child's path has the old words above it
        for _, node in places(out, rule["at"]):
            if isinstance(node, dict) and rule["new"] in node:
                _rename(node, rule["new"], rule["old"])
    for rule in CONTRACT["values"]:
        _respell(out, rule, rule["map"], lambda where: True)
    for persona in _entitled(out):
        for levels in persona.values():
            for kind, older in CONTRACT["older_levels"].items():
                if isinstance(levels, dict) and str(levels.get(kind)) in older:
                    levels[kind] = older[levels[kind]]
    return out


def _entitled(doc: Any) -> list[dict[str, Any]]:
    """What each persona is permitted: ``exposure`` and ``exposure_ceiling``, in the old words."""
    return [node for _, node in places(doc, "personas[].entitlements") if isinstance(node, dict)]


def saving_at(path: Path, level: str) -> Any:
    """A real file with saving, set and limit, at ``level`` for every persona."""
    doc = read(path)
    for persona in _entitled(doc):
        for key in ("exposure", "exposure_ceiling"):
            persona[key] = {**(persona.get(key) or {}), "internal_write": level}
    return doc


def as_written(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def read(path: Path) -> Any:
    """A real file in the old words, so these tests hold before and after a client's file is renamed."""
    return in_old_words(as_written(path))


def text(doc: Any) -> str:
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)


def pair(path: Path) -> tuple[str, str]:
    """One real file twice, written the same way: in the old words, and in the new."""
    doc = read(path)
    return text(doc), text(in_new_words(doc))
