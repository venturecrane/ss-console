"""The one property list: in form, and written nowhere else."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from control import checklist as cl
from control import switch

ROW = """
[[property]]
id = "{id}"
says = "{says}"
check = "code"
runs = "{runs}"
on_fail = "{on_fail}"
not_verified_when = []
plants = false
list = "document"
when = "main"
reply = false
worth = 0
"""


def write(tmp_path: Path, *rows: dict[str, str]) -> Path:
    base = {"id": "ink_is_blue", "says": "The ink is blue", "runs": "a.b:c", "on_fail": "hold"}
    path = tmp_path / "list.toml"
    path.write_text("version = 1\n" + "".join(ROW.format(**{**base, **r}) for r in rows), encoding="utf-8")
    return path


def test_the_shipped_list_loads_and_judges_every_way_a_reading_can_fail() -> None:
    from control import checklist_run as cr
    from control.asking import MALFORMED, UNFINISHED

    listed = cl.load()
    held = [cr.reading_failed(listed, p).property for p in (MALFORMED, UNFINISHED)]
    assert len(set(held)) == 2
    assert all(p.worth for p in listed.properties if p.check == cl.REASONING)


@pytest.mark.parametrize(
    "rows",
    [
        [{}, {}],  # one id twice
        [{"on_fail": "note"}],
        [{"runs": "a.b:c, a.b:d"}],
        [{"says": "The plover memo is blue"}],  # a kind
        [{"id": "heron_ink_blue"}],  # a firm, in the id
        [{"says": "The ink is blue as Marta wrote"}],  # a person
    ],
)
def test_a_list_not_in_form_does_not_load(tmp_path: Path, rows: list[dict[str, str]]) -> None:
    names = {"plover_memo", "heron-ink"}
    assert cl.load(write(tmp_path, {}), names).version == 1
    with pytest.raises(cl.NotInForm):
        cl.load(write(tmp_path, *rows), names)


def test_the_barred_names_are_read_from_their_own_home(tmp_path: Path) -> None:
    spaces = {"workspaces": {"heron-ink": {"workrunner": {"enabled_kinds": ["plover_memo"]}}}}
    (tmp_path / "w.json").write_text(json.dumps(spaces), encoding="utf-8")
    (tmp_path / "seats" / "egret").mkdir(parents=True)
    (tmp_path / "packs" / "reeds").mkdir(parents=True)
    got = cl.known_names(tmp_path / "w.json", tmp_path / "seats", tmp_path / "packs")
    assert got == {"heron-ink", "plover_memo", "egret", "reeds"}
    assert cl.known_names()


def _strings(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def restated(root: Path, listed: cl.Checklist) -> list[str]:
    """Every string under ``root`` that is a property's id, or holds its sentence."""
    skip = {".venv", "__pycache__", "node_modules"}
    ids, says = {p.id for p in listed.properties}, [p.says for p in listed.properties]
    out = []
    for path in sorted(root.rglob("*.py")):
        if skip.intersection(path.relative_to(root).parts):
            continue
        for text in _strings(path):
            if text in ids or any(s in text for s in says):
                out.append(f"{path.relative_to(root)}: {text[:60]}")
    return out


def test_no_property_is_restated_anywhere_else_under_operator() -> None:
    assert restated(cl.OPERATOR, cl.load()) == []


def test_a_restated_id_or_sentence_is_found(tmp_path: Path) -> None:
    one = cl.load().properties[0]
    (tmp_path / "copy.py").write_text(f"A = {one.id!r}\nB = {'so: ' + one.says!r}\n", encoding="utf-8")
    assert len(restated(tmp_path, cl.load())) == 2


def test_no_kind_firm_or_pack_name_is_typed_into_the_control() -> None:
    home, names = Path(cl.__file__).parent, cl.known_names()
    typed = {f"{p.name}: {t}" for p in home.rglob("*.py") if "tests" not in p.parts for t in _strings(p) & names}
    assert typed == set()


@pytest.mark.parametrize(("value", "on"), [(True, True), (False, False), ("true", False), (None, False)])
def test_the_switch_is_on_only_when_exactly_true(tmp_path: Path, value: object, on: bool) -> None:
    slug, spaces = tmp_path / "slug", tmp_path / "w.json"
    slug.write_text("heron\n", encoding="utf-8")
    monitor = {} if value is None else {"control": value}
    spaces.write_text(json.dumps({"workspaces": {"heron": {"monitor": monitor}}}), encoding="utf-8")
    assert switch.on(slug, spaces) is on
    assert switch.on(tmp_path / "absent", spaces) is False
