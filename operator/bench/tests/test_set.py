"""The slots come from the one list of document kinds, and the bench types no kind and no property of its own."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import yaml

from bench.slots import OPERATOR, SET, SetRefused, listed_kinds, load
from control import checklist

BENCH = SET.parent
CONTRACT = OPERATOR / yaml.safe_load(SET.read_text())["kinds"]["list"]


def _set(tmp_path: Path, change: dict) -> Path:
    doc = yaml.safe_load(SET.read_text())
    doc["slots"][0] |= change
    path = tmp_path / "set.yaml"
    path.write_text(yaml.safe_dump(doc))
    return path


def test_every_listed_kind_has_its_slot_and_its_revision() -> None:
    slots = {s.slot: s for s in load()}
    kinds = listed_kinds(CONTRACT)
    assert kinds and all({k, f"{k}-rev"} <= set(slots) for k in kinds)
    assert not any(slots[k].waiting_on_kinds_list for k in kinds)


def test_a_kind_that_reaches_the_list_stops_waiting_and_the_total_does_not_move(tmp_path: Path) -> None:
    doc = yaml.safe_load(CONTRACT.read_text())
    late = [s.kind for s in load() if s.waiting_on_kinds_list]
    assert late
    grown = tmp_path / CONTRACT.relative_to(OPERATOR)
    grown.parent.mkdir(parents=True)
    grown.write_text(yaml.safe_dump({"kinds": [*doc["kinds"], *({"key": k} for k in dict.fromkeys(late))]}))
    after = load(root=tmp_path)
    assert len(after) == len(load()) and not any(s.waiting_on_kinds_list for s in after)


@pytest.mark.parametrize("change", [{"fail_looks_like": ""}, {"kind": "no_such_kind"}, {"class": "other"}, {"more": 1}])
def test_a_slot_out_of_form_is_refused(tmp_path: Path, change: dict) -> None:
    with pytest.raises(SetRefused):
        load(_set(tmp_path, change))


def _literals(source: str) -> set[str]:
    """Every string in the code but the docstrings."""
    tree = ast.parse(source)
    prose = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    return {
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in prose
    }


def _typed(source: str, names: set[str]) -> set[str]:
    said = _literals(source)
    return {n for n in names if n in said or ("_" in n and any(n in s for s in said))}


def _kind_names() -> set[str]:
    rows = yaml.safe_load(CONTRACT.read_text())["kinds"]
    return {r["key"] for r in rows} | {r["library_title"] for r in rows}


def _property_ids() -> set[str]:
    return {p.id for p in checklist.load().properties}


def test_the_bench_types_no_kind_and_no_property() -> None:
    names = _kind_names() | _property_ids()
    code = [p for p in BENCH.rglob("*.py") if "__pycache__" not in p.parts]
    assert len(code) > 5
    assert {p.name: got for p in code if (got := _typed(p.read_text(), names))} == {}
    assert not {s.property for s in load()} & _property_ids()


def test_the_scan_finds_one_that_is_typed() -> None:
    kind, prop = sorted(_kind_names())[0], sorted(_property_ids())[0]
    assert _typed(f"x = {kind!r}\ny = 'see {prop}'", {kind, prop}) == {kind, prop}
    assert _typed(f"def f():\n    '''{prop}'''", {prop}) == set()
