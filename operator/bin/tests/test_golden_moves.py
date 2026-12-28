"""A row that changes its name is held to the answers it gave under the old one (``golden_moves``), through the
integrity job's own verdict on a planted caller table."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from bin.goldens.integrity_families import FAMILIES
from bin.lib.golden_moves import row_diffs

FAMILY = next(f for f in FAMILIES if f.rows)
NAME = Path(FAMILY.pattern).stem
AT = "concepts.yaml.rows"


def _row(where: str, **answers: str) -> dict[str, Any]:
    return {
        "tree": where,
        "kind": "function",
        "calls": [f"load({where})"],
        "status": "executable",
        "behaviour": answers,
    }


OLD = {"a.py::read": _row("a", good="dict 1", empty="none"), "b.py::keep": _row("b", good="int 1", empty="int 0")}


def _verdict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, new: dict[str, Any], entries: list[str]) -> list[str]:
    """What the job says of a change that leaves ``new`` and allows ``entries``."""
    path = Path(__file__).resolve().parents[1] / "goldens" / "golden-integrity.py"
    spec = importlib.util.spec_from_file_location("golden_integrity_moves", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = tmp_path / "out"
    trees = {tmp_path / "base" / FAMILY.root: OLD, out / FAMILY.out: OLD, tmp_path / "pr" / FAMILY.root: new}
    for root, rows in trees.items():
        root.mkdir(parents=True)
        (root / f"{NAME}.json").write_text(json.dumps({"concepts": {"yaml": {"rows": rows}}}))
    allowed = tmp_path / "pr" / FAMILY.allowed
    allowed.parent.mkdir(parents=True, exist_ok=True)
    allowed.write_text(json.dumps({"_why": "x", NAME: entries}))
    monkeypatch.setattr(mod, "OPERATOR", tmp_path / "pr")
    return mod.check_family(FAMILY, tmp_path / "base", tmp_path / "work", out)[0]


def _moved(**answers: str) -> dict[str, Any]:
    return {"b.py::keep": OLD["b.py::keep"], "c.py::read_it": _row("c", **answers)}


PAIR = f"{AT}.a.py::read -> c.py::read_it"
PLAIN = [f"{AT}.a.py::read", f"{AT}.c.py::read_it"]


def test_a_move_that_keeps_its_answers_passes_once_the_pair_is_named(tmp_path, monkeypatch) -> None:
    assert _verdict(tmp_path, monkeypatch, _moved(good="dict 1", empty="none"), [PAIR]) == []


@pytest.mark.parametrize("entries", [[], PLAIN, [PLAIN[1]]])
def test_a_move_whose_pair_is_not_named_fails_and_is_told_the_pair(tmp_path, monkeypatch, entries) -> None:
    said = _verdict(tmp_path, monkeypatch, _moved(good="dict 1", empty="none"), entries)
    assert any(PAIR in line for line in said), said


@pytest.mark.parametrize("entries", [[], PLAIN, [PAIR], [PAIR, *PLAIN]])
def test_a_move_that_changes_an_answer_fails_however_its_two_rows_are_allowed(tmp_path, monkeypatch, entries) -> None:
    said = _verdict(tmp_path, monkeypatch, _moved(good="dict 1", empty="dict 0"), entries)
    assert any("behaviour.empty" in line for line in said), said


def test_readers_folded_into_one_are_each_held_to_it(tmp_path, monkeypatch) -> None:
    one = {"c.py::read_it": _row("c", good="dict 1", empty="none")}
    pairs = [PAIR, f"{AT}.b.py::keep -> c.py::read_it"]
    said = _verdict(tmp_path, monkeypatch, one, pairs)
    assert any(f"{pairs[1]}.behaviour.good" in line for line in said), said
    assert not any(f"{PAIR}.behaviour" in line for line in said), said


FOLDED = [PAIR, f"{AT}.b.py::keep -> c.py::read_it"]


def test_an_entry_for_the_new_row_excuses_neither_old_one(tmp_path, monkeypatch) -> None:
    one = {"c.py::read_it": _row("c", good="dict 1", empty="none")}
    named = [f"{FOLDED[1]}.behaviour.{i}" for i in ("good", "empty")]
    assert _verdict(tmp_path / "named", monkeypatch, one, [*FOLDED, *named]) == []
    new_only = [f"{AT}.c.py::read_it.behaviour.{i}" for i in ("good", "empty")]
    assert _verdict(tmp_path / "new-only", monkeypatch, one, [*FOLDED, *new_only])


def test_a_fold_that_answers_like_none_of_its_old_rows_is_no_pair(tmp_path, monkeypatch) -> None:
    neither = {"c.py::read_it": _row("c", good="dict 1", empty="str 7")}
    entries = [*FOLDED, *(f"{pair}.behaviour.{i}" for pair in FOLDED for i in ("good", "empty"))]
    said = _verdict(tmp_path, monkeypatch, neither, entries)
    assert any("<none> (nearest c.py::read_it: behaviour.empty)" in line for line in said), said


def test_an_unpaired_move_spells_out_every_path_that_differs(tmp_path, monkeypatch) -> None:
    kinds = [f"input-{n}" for n in range(9)]
    old, new = (
        {f: _row(f, **dict.fromkeys(kinds, said))} for f, said in (("a.py::read", "none"), ("c.py::r", "int 1"))
    )
    (path, _) = row_diffs({"rows": old}, {"rows": new}, "rows", [])
    assert all(f"behaviour.{kind}" in path for kind in kinds), path


def test_a_pair_whose_old_row_is_still_there_is_stale(tmp_path, monkeypatch) -> None:
    new = {**OLD, "c.py::read_it": _row("c", good="dict 1", empty="none")}
    said = _verdict(tmp_path, monkeypatch, new, [PAIR, PLAIN[1]])
    assert any("stale" in line and PAIR in line for line in said), said


def test_rows_only_gone_or_only_new_are_named_plainly() -> None:
    old, new = {"rows": OLD}, {"rows": {"b.py::keep": OLD["b.py::keep"]}}
    assert row_diffs(old, new, "rows", []) == ["rows.a.py::read"]
    assert row_diffs(new, old, "rows", []) == ["rows.a.py::read"]
    assert row_diffs(new, old, "rows", [], only_losses=True) == []


def test_a_row_truly_gone_while_another_came_says_what_came_closest() -> None:
    new = {"rows": {"b.py::keep": OLD["b.py::keep"], "z.py::other": _row("z", good="str 9", empty="none")}}
    assert row_diffs({"rows": OLD}, new, "rows", []) == [
        "rows.a.py::read -> <none> (nearest z.py::other: behaviour.good)",
        "rows.z.py::other",
    ]
