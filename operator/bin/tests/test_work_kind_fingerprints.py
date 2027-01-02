"""bin/lib/work_kind_fingerprints.py: a kind's fingerprint moves when anything its task
runs changes, and only then (a release may pause a running task and resume it on
the new bundle only while its own kind's fingerprint holds).

Every mutation runs on a temp copy of the tree; the working tree is never written.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from bin.lib import work_kinds
from bin.lib import work_kind_fingerprints as lf

REPO = Path(__file__).resolve().parents[3]
_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", ".ruff_cache", ".mypy_cache")


def _copy(dest: Path, *, reverse: bool = False) -> Path:
    """The parts of the tree a fingerprint reads, copied under ``dest``. With
    ``reverse``, file by file in reverse path order, so the copy's directory
    entries are created in another order."""
    rels = [lf.PKG, *lf.SHARED_TREES]
    if not reverse:
        for rel in rels:
            shutil.copytree(REPO / rel, dest / rel, ignore=_IGNORE)
    else:
        files = [p for rel in rels for p in lf.shipped_files(REPO / rel)]
        for p in sorted(files, key=lambda p: p.as_posix(), reverse=True):
            out = dest / p.relative_to(REPO)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, out)
    for rel in (*lf.SHARED_FILES, lf.WORK_KIND_TABLE, *(f"operator/{f}" for f in lf.beside(REPO / "operator"))):
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, dest / rel)
    return dest


@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, str], dict[str, lf.Reach], dict[str, str]]:
    tree = _copy(tmp_path_factory.mktemp("base"))
    prints, reaches, units = lf.compute(tree)
    return tree, prints, reaches, units


def _mutated(base_tree: Path, tmp_path: Path, rel: str) -> dict[str, str]:
    tree = tmp_path / "tree"
    shutil.copytree(base_tree, tree)
    target = tree / rel
    target.write_bytes(target.read_bytes() + b"\n# one byte more\n")
    return lf.compute(tree)[0]


def _table(tree: Path, reaches: dict[str, lf.Reach], units: dict[str, str]) -> str:
    return "reachability:\n" + lf.table(reaches, units, list(lf.module_index(tree / lf.PKG)))


@pytest.mark.parametrize(
    "rel", ["drafting/outcome.py", "drafting/firm.py", "drafting/forms/disc001-rev-2024-01-01.json"]
)
def test_a_drafting_change_moves_drafting_and_only_the_work_kinds_that_run_it(base, tmp_path: Path, rel: str) -> None:
    """FALSIFIER: hash the whole package for every kind of work and a drafting fix keeps
    every running chronology from resuming; leave a reached module out and a
    chronology resumes on code it runs that changed."""
    tree, before, reaches, units = base
    after = _mutated(tree, tmp_path, f"{lf.PKG}/{rel}")
    module_of = {lf.rel_of(p, tree / lf.PKG): n for n, p in lf.module_index(tree / lf.PKG).items()}
    expected = {
        work_kind: work_kind == "drafting" or lf.hashed(rel, r, units, module_of) for work_kind, r in reaches.items()
    }
    moved = {work_kind: before[work_kind] != after[work_kind] for work_kind in before}
    assert moved == expected, _table(tree, reaches, units)
    assert moved["drafting"]


def test_a_drafting_fix_leaves_the_chronology_resumable(base, tmp_path: Path) -> None:
    """The common case: a fix to the drafting task's own code (its verdict,
    ``drafting/outcome.py``) lands while a chronology runs. FALSIFIER:
    whole-package hashing moves medchron here."""
    tree, before, reaches, units = base
    assert "tasks.drafting.outcome" not in reaches["medchron"].modules, _table(tree, reaches, units)
    after = _mutated(tree, tmp_path, f"{lf.PKG}/drafting/outcome.py")
    assert after["medchron"] == before["medchron"], _table(tree, reaches, units)


@pytest.mark.parametrize("rel", [f"{lf.PKG}/llm.py", f"{lf.PKG}/child.py", "operator/requirements/jobs.txt"])
def test_a_shared_file_or_the_lock_moves_every_work_kind(base, tmp_path: Path, rel: str) -> None:
    tree, before, reaches, units = base
    after = _mutated(tree, tmp_path, rel)
    assert all(before[work_kind] != after[work_kind] for work_kind in before), _table(tree, reaches, units)


def test_the_connector_moves_every_work_kind(base, tmp_path: Path) -> None:
    tree, before, _reaches, _units = base
    connector = next(p for p in lf.shipped_files(tree / "operator/connectors/smokeball") if p.suffix == ".py")
    after = _mutated(tree, tmp_path, connector.relative_to(tree).as_posix())
    assert all(before[work_kind] != after[work_kind] for work_kind in before)


def test_a_work_kind_table_entry_moves_only_its_work_kind(base, tmp_path: Path) -> None:
    tree, before, _reaches, _units = base
    copy = tmp_path / "tree"
    shutil.copytree(tree, copy)
    table = copy / lf.WORK_KIND_TABLE
    text = table.read_text(encoding="utf-8")
    table.write_text(
        text.replace("    child_pid: litigation-child.pid\n", "    child_pid: litigation-child.pid\n    # x\n")
    )
    after = lf.compute(copy)[0]
    assert {work_kind for work_kind in before if before[work_kind] != after[work_kind]} == {"litigation"}


def test_the_map_is_deterministic_and_independent_of_file_order(base, tmp_path: Path) -> None:
    tree, before, _reaches, _units = base
    assert lf.compute(tree)[0] == before
    assert lf.compute(_copy(tmp_path / "rev", reverse=True))[0] == before


def test_the_written_map_is_never_hashed_into_itself(base, tmp_path: Path) -> None:
    """FALSIFIER: a stray copy of the output inside the package would make every
    kind's fingerprint depend on the previous build's map."""
    tree, before, _reaches, _units = base
    copy = tmp_path / "tree"
    shutil.copytree(tree, copy)
    (copy / lf.PKG / lf.OUTPUT_NAME).write_text('{"medchron": "stale"}\n')
    assert lf.compute(copy)[0] == before


def test_the_keys_are_the_daemon_work_kind_names(base) -> None:
    """The seat's reader and the fleet look a kind of work up by its daemon ``WORK_KIND``."""
    tree, before, _reaches, _units = base
    index = lf.module_index(tree / lf.PKG)
    for work_kind in before:
        source = index[lf.work_kind_root(work_kind, index)].read_text(encoding="utf-8")
        assert f'    WORK_KIND = "{work_kind}"' in source, work_kind
    assert {"medchron", "drafting", "litigation"} <= set(before)


def test_every_work_kind_that_runs_a_child_has_a_fingerprint(base) -> None:
    """The laptop's generated kind table is the independent source."""
    _tree, before, _reaches, _units = base
    assert set(before) == set(work_kinds.KIND_CHILD_PID)
    assert all(re.fullmatch(r"[0-9a-f]{64}", v) for v in before.values())


def test_the_working_tree_reaches_no_unresolved_import() -> None:
    """A new string import the walk cannot name makes its kinds of work hash the whole
    package: correct, but it would silently undo the pause for those kinds of work."""
    _prints, reaches, units = lf.compute(REPO)
    assert not [u for r in reaches.values() for u in r.unresolved], _table(REPO, reaches, units)


def test_an_unresolved_string_import_hashes_the_whole_package(base, tmp_path: Path) -> None:
    tree, _before, _reaches, _units = base
    copy = tmp_path / "tree"
    shutil.copytree(tree, copy)
    mod = copy / lf.PKG / "drafting" / "outcome.py"
    mod.write_text(mod.read_text(encoding="utf-8") + "\n\ndef _x(n):\n    return importlib.import_module(n)\n")
    pkg = copy / lf.PKG
    index = lf.module_index(pkg)
    units = lf.owned_units(tuple(work_kinds.WORK_KINDS))
    r = lf.reach("drafting", index, units, pkg)
    assert r.unresolved
    assert lf.hashed("litigation/run.py", r, units, {})


def test_two_parsers_with_one_variable_name_keep_their_own_handlers(tmp_path: Path) -> None:
    """``__main__`` names two parsers ``dr`` in two functions; a whole-file
    reading pairs one handler with the other's subcommand."""
    src = (
        "def _a(sub):\n    dr = sub.add_parser('one')\n    dr.set_defaults(fn=h1)\n"
        "def _b(sub):\n    dr = sub.add_parser('two')\n    dr.set_defaults(fn=h2)\n"
        "def h1(a):\n    import tasks.x\n"
        "def h2(a):\n    import tasks.y\n"
    )
    path = tmp_path / "m.py"
    path.write_text(src)
    assert lf.parse_module("tasks.m", path, "one", frozenset()).imports == {"tasks.x"}
    assert lf.parse_module("tasks.m", path, "two", frozenset()).imports == {"tasks.y"}


@pytest.mark.parametrize(
    ("was", "home"),
    [
        ("textcache.py", "document_deliverables/matter_file/textcache.py"),
        ("drafting/outcome.py", "document_deliverables/kinds/drafting/outcome.py"),
    ],
)
def test_a_module_moved_beside_the_package_moves_the_kinds_it_moved_before(
    base, tmp_path: Path, was: str, home: str
) -> None:
    """A change to the moved file holds back the same kinds' running tasks as one to it where it was. FALSIFIER: an index of
    the runner's own folder alone, where a change to the moved file moves no kind."""
    tree, before, _reaches, _units = base
    at_first = _mutated(tree, tmp_path / "first", f"{lf.PKG}/{was}")
    there = tmp_path / "there"
    shutil.copytree(tree, there)
    old, new = there / lf.PKG / was, there / "operator" / home
    new.parent.mkdir(parents=True)
    name = home.removesuffix(".py").replace("/", ".")
    body, package = old.read_text(encoding="utf-8"), ["tasks", *was.split("/")[:-1]]
    for dots in range(len(package), 0, -1):
        body = re.sub(rf"^(\s*from ){re.escape('.' * dots)}(?=[\w ])(?! )", rf"\1{'.'.join(package[:len(package) - dots + 1])}.", body, flags=re.M)  # fmt: skip
        body = re.sub(rf"^(\s*from ){re.escape('.' * dots)} import", rf"\1{'.'.join(package[:len(package) - dots + 1])} import", body, flags=re.M)  # fmt: skip
    new.write_text(body, encoding="utf-8")
    for folder in new.parents:
        if folder == there / "operator":
            break
        (folder / "__init__.py").touch()
    old.write_text(
        f'import importlib\nimport sys\n\nsys.modules[__name__] = importlib.import_module("{name}")\n', encoding="utf-8"
    )
    moved = lf.compute(there)[0]
    assert {k for k in before if before[k] != moved[k]} >= {k for k in before if before[k] != at_first[k]}
    after = _mutated(there, tmp_path / "after", f"operator/{home}")
    assert {k for k in moved if moved[k] != after[k]} == {k for k in before if before[k] != at_first[k]} != set()
