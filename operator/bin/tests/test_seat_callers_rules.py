"""The two rules the caller table stands on: a reader is found by what its call IS, however that is spelled, and a row
that shows nothing its reader found fails the capture."""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(OPERATOR))

from bin.lib.seat_callers.capture import capture, unproven  # noqa: E402 - imported only once sys.path holds the operator tree
from bin.lib.seat_callers.discover import discover  # noqa: E402 - imported only once sys.path holds the operator tree
from bin.lib.seat_callers.inputs import good_text  # noqa: E402 - imported only once sys.path holds the operator tree
from bin.lib.seat_callers.provenance import parsing_functions, reader_functions  # noqa: E402 - imported only once sys.path holds the operator tree
from bin.lib.seat_callers.sites import OVERRIDES, _connector_pull  # noqa: E402 - imported only once sys.path holds the operator tree


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    for cmd in (["init", "--quiet"], ["add", "-A", "."]):
        subprocess.run(["git", *cmd], cwd=tmp_path, check=True)  # noqa: S603 - fixed git argv in a temp dir
    return tmp_path


def _found(tmp_path: Path, files: dict[str, str]) -> set[str]:
    return {s.name for s in discover(_tree(tmp_path, files)) if s.concept == "customer-yaml"}


# ------------------------------------------------------------ rule: a reader is found by what its call is


@pytest.mark.parametrize(
    ("imports", "call"),
    [
        ("from bin.lib.seat_config import load", "load(where)"),
        ("from bin.lib.seat_config import load as settings_of", "settings_of(where)"),
        ("import bin.lib.seat_config as sc", "sc.load(where)"),
        ("from bin.lib import seat_config as sc", "sc.parse(open(where))"),
        ("from bin.lib import seat_config", "seat_config.uses_new_names(open(where).read())"),
        ("from yaml import safe_load as x", "x(open(where))"),
        ("import yaml as y", "y.load(open(where), Loader=y.SafeLoader)"),
        ("from functools import partial\nimport yaml", "partial(yaml.load, Loader=yaml.SafeLoader)(open(where))"),
        ("import yaml\n\nparse = yaml.safe_load", "parse(open(where))"),
    ],
)
def test_a_parse_is_found_however_it_is_spelled(tmp_path: Path, imports: str, call: str) -> None:
    text = f'{imports}\n\n\ndef reads():\n    where = "/opt/data/customer.yaml"\n    return {call}\n'
    assert _found(tmp_path, {"operator/tools/a.py": text}) == {"operator/tools/a.py::reads"}


def test_the_same_spellings_over_another_file_are_no_reader(tmp_path: Path) -> None:
    text = 'from yaml import safe_load as x\n\n\ndef reads():\n    return x(open("/opt/data/rings.yaml"))\n'
    assert _found(tmp_path, {"operator/tools/a.py": text}) == set()


HANDED_ON = {
    "operator/pack/__init__.py": "from .build import Builder\n",
    "operator/pack/build.py": """
from dataclasses import dataclass
from typing import Any


@dataclass
class Builder:
    where: str
    loader: Any

    def settings(self):
        return self._turn(open(self.where).read())

    def _turn(self, text):
        return self.loader(text)
""",
    "operator/pack/use.py": """
import yaml

from pack import Builder

CUSTOMER_YAML = "/opt/data/customer.yaml"


def packet():
    return Builder(where=CUSTOMER_YAML, loader=yaml.safe_load).settings()


def unrelated():
    return Builder(where=CUSTOMER_YAML, loader=None)
""",
}


@pytest.mark.parametrize("package", ["from pack import", "from . import"])
def test_a_parser_handed_on_is_followed_to_where_it_is_applied_and_to_who_chose_it(
    tmp_path: Path, package: str
) -> None:
    """Through a class's field and a name its package re-exports: both the function that applies it and the one that
    chose it are rows, because an edit to either changes what is read."""
    files = {rel: text.replace("from pack import", package) for rel, text in HANDED_ON.items()}
    assert _found(tmp_path, files) == {
        "operator/pack/build.py::Builder._turn",
        "operator/pack/use.py::packet",
    }


def test_the_shared_readers_parsers_are_read_from_its_source() -> None:
    parses, handed = reader_functions()
    assert {"load", "parse", "uses_new_names"} <= parses and "canonical" in handed
    planted = "import yaml\ndef one(s):\n    return yaml.safe_load(s)\ndef two(s):\n    return one(s)\ndef three(d):\n    return d\ndef _own(s):\n    return one(s)\n"
    assert parsing_functions(planted) == ({"one", "two"}, {"three"})


# ------------------------------------------------------------ rule: every row shows an answer that came from the file


HEAD = 'import yaml\n\nCUSTOMER_YAML = "/opt/data/customer.yaml"\n\n\n'
SEAT = "operator/customers/a-seat/customer.yaml"
READ = "yaml.safe_load(open(CUSTOMER_YAML))"


@pytest.mark.parametrize(
    ("body", "why"),
    [
        (f"def f(what_nobody_names):\n    return {READ}\n", "not executable"),
        (f"def f():\n    {READ}\n    raise RuntimeError\n", "the same failure on every real client file"),
        (f"def f():\n    {READ}\n    raise SystemExit(2)\n", "the same failure on every real client file"),
        (f"def f():\n    {READ}\n    return 0\n", "the good file is answered as"),
        (
            f'def f():\n    return sorted(({READ} or {{}}).get("nobody_authors_this") or [])\n',
            "the good file is answered as",
        ),
        (f'def f():\n    return ({READ} or {{}}).get("customer_id")\n', None),
    ],
    ids=["cannot-run", "always-raises", "always-exits", "always-the-same", "a-setting-not-authored", "reads-a-setting"],
)
def test_a_row_that_shows_nothing_is_caught(tmp_path: Path, body: str, why: str | None) -> None:
    said = unproven(capture(_tree(tmp_path, {"operator/tools/a.py": HEAD + body, SEAT: good_text()})))
    assert (len(said) == 1 and why in said[0]) if why else said == []


@pytest.mark.parametrize(
    ("file", "function", "before", "after", "changed"),
    [
        ("enrollment_verbs.py", "_admins", "scope.get('admins') or []", "(scope.get('admins') or [])[:1]", {"good"}),
        ("enrollment_verbs.py", "_admins", "except Exception:", "except OSError:", {"undecodable"}),
        ("enrollment_verbs.py", "_role", "seat.get('role')", "seat.get('part')", {"good"}),
        ("drafting_intake.py", "operator_library_number", "return number.strip()", "return number", {"good"}),
    ],
)
def test_an_edit_to_a_reader_changes_its_row(
    tmp_path: Path, file: str, function: str, before: str, after: str, changed: set[str]
) -> None:
    rows = []
    for name in ("as-is", "edited"):
        broker = tmp_path / name / "operator" / "workspace_broker"
        shutil.copytree(OPERATOR / "workspace_broker", broker, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        tree = ast.parse((broker / file).read_text(encoding="utf-8"))
        body = ast.unparse(tree)
        if name == "edited":
            reader = ast.unparse(next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == function))
            edited = reader.replace(before, after)
            assert edited != reader
            body = body.replace(reader, edited)
        (broker / file).write_text(body, encoding="utf-8")
        rel = f"operator/workspace_broker/{file}"
        table = capture(_tree(tmp_path / name, {}), only=rel)
        rows.append(table["customer-yaml"]["rows"][f"{rel}::{function}"]["behaviour"])
    assert changed <= {i for i in rows[0] if rows[0][i] != rows[1][i]}


def test_the_script_refuses_to_write_a_table_with_such_a_row(tmp_path: Path, monkeypatch, capsys) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("capture_script", OPERATOR / "bin" / "capture-seat-config-callers.py")
    assert spec and spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    row = {"status": "not-executable", "reason": "x", "behaviour": {}}
    table = {"customer-yaml": {"census": "x", "rows": {"a.py::f": row}}}
    monkeypatch.setattr(script, "TABLE", tmp_path / "table.json")
    monkeypatch.setattr(script, "capture", lambda *_a, **_k: table)
    assert script.main(["--write"]) == 1
    assert "a.py::f" in capsys.readouterr().out and not (tmp_path / "table.json").exists()


# ------------------------------------------------------------ rule: which side effect was refused is no answer


TWO_REFUSALS = """
import os, subprocess


def main():
    if not os.environ.get("CUSTOMER_SLUG"):
        open("/opt/data/note.json", "w")
    subprocess.run(["true"])
"""


def test_a_row_of_nothing_but_refused_side_effects_is_caught(tmp_path: Path) -> None:
    said = unproven(capture(_tree(tmp_path, {"operator/tools/a.py": TWO_REFUSALS})))
    assert len(said) == 1 and "attempts a side effect on every input: subprocess, write" in said[0]


GATES = sorted(name for name, entry in OVERRIDES.items() if entry.get("kwargs") is _connector_pull)


def _slug_check_ignored(main: ast.FunctionDef) -> None:
    next(n for n in main.body if isinstance(n, ast.If)).test = ast.Constant(value=False)


def _pull_ignored(main: ast.FunctionDef) -> None:
    next(n for n in ast.walk(main) if isinstance(n, ast.List)).elts = []


def _edited(text: str, edit: Callable[[ast.FunctionDef], None]) -> str:
    tree = ast.parse(text)
    edit(next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"))
    return ast.unparse(tree)


@pytest.mark.parametrize(
    ("edit", "changed"),
    [(_slug_check_ignored, {"unset", "empty"}), (_pull_ignored, {"valid", "whitespace", "padded", "both"})],
)
@pytest.mark.parametrize("gate", GATES)
def test_an_edit_to_a_gate_s_main_changes_its_row(
    tmp_path: Path, gate: str, edit: Callable[[ast.FunctionDef], None], changed: set[str]
) -> None:
    file = gate.split("::")[0]
    siblings = [p for p in (OPERATOR.parent / file).parent.glob("*.py") if not p.name.startswith("test_")]
    files = {f"{Path(file).parent}/{p.name}": p.read_text(encoding="utf-8") for p in siblings}
    rows = []
    for name, body in (("as-is", files[file]), ("edited", _edited(files[file], edit))):
        repo = _tree(tmp_path / name, {**files, file: body})
        rows.append(capture(repo, only=file)["slug"]["rows"][gate]["behaviour"])
    assert {i for i in rows[0] if rows[0][i] != rows[1][i]} == changed
