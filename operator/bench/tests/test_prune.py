"""A saved case goes when the row it was saved from goes, and nothing else does."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from bench import prune, save
from bench.tests import rows

ID = rows.ROW.lower()


@pytest.fixture
def out(tmp_path: Path) -> Path:
    return tmp_path / "bench"


def _saved(tmp_path: Path, out: Path, make: Any = rows.old_row) -> Path:
    home = make(tmp_path)
    settings = rows.lay(tmp_path / "settings.json", rows.SETTINGS)
    argv = ["save", str(home), "--slot", rows.slot("draft").slot, "--out", str(out), "--settings", str(settings)]
    assert save.main(argv) == 0
    return home


def _prune(capsys: Any, out: Path, *roots: Path, dry: bool = False) -> tuple[int, str]:
    capsys.readouterr()
    given = [x for r in roots for x in ("--rows", str(r))]
    return prune.main(["prune", "--out", str(out), *given, *(["--dry"] if dry else [])]), capsys.readouterr().out


def _change(out: Path, **more: Any) -> None:
    """A field given as None is taken out."""
    path = out / ID / "case.json"
    rows.lay(path, {k: v for k, v in (json.loads(path.read_text()) | more).items() if v is not None})


@pytest.mark.parametrize("make", [rows.old_row, rows.control_row])
@pytest.mark.parametrize("names_its_source", [True, False])
def test_a_case_goes_with_its_row_and_not_before(
    tmp_path: Path, out: Path, capsys: Any, make: Any, names_its_source: bool
) -> None:
    home = _saved(tmp_path, out, make)
    if not names_its_source:
        _change(out, source_home=None)
    rows.lay(out / save.PAIRS, {})
    other = rows.lay(out / "somebody" / "notes.txt", "not a case")
    assert _prune(capsys, out, home.parent) == (0, "") and (out / ID).is_dir()
    shutil.rmtree(home)
    assert _prune(capsys, out, home.parent, dry=True) == (0, f"WOULD_PRUNE {ID}\n") and (out / ID).is_dir()
    assert _prune(capsys, out, home.parent) == (0, f"PRUNED {ID}\n")
    assert not (out / ID).exists() and other.is_file() and (out / save.PAIRS).is_file()
    assert _prune(capsys, out, home.parent) == (0, "")


@pytest.mark.parametrize("names_its_source", [True, False])
def test_a_case_whose_rows_cannot_be_looked_for_is_kept(
    tmp_path: Path, out: Path, capsys: Any, names_its_source: bool
) -> None:
    home = _saved(tmp_path, out)
    if not names_its_source:
        _change(out, source_home=None)
    shutil.rmtree(home)
    homes = tmp_path / "control" / "homes"
    homes.mkdir(parents=True)
    assert _prune(capsys, out, homes) == (1, f"KEPT {ID} its_rows_were_not_given\n")
    shutil.rmtree(home.parent)
    assert _prune(capsys, out, home.parent) == (1, f"KEPT {ID} its_rows_are_not_there\n")
    assert (out / ID).is_dir()


def test_a_folder_of_rows_no_case_came_from_may_be_missing(tmp_path: Path, out: Path, capsys: Any) -> None:
    home = _saved(tmp_path, out)
    shutil.rmtree(home)
    assert _prune(capsys, out, home.parent, tmp_path / "control" / "homes") == (0, f"PRUNED {ID}\n")


@pytest.mark.parametrize(
    ("more", "why"),
    [({"source_home": "a/b"}, "names_no_source"), ({"source_home": None, "row": "../x"}, "names_no_source")],
)
def test_a_case_that_names_no_row_is_kept(tmp_path: Path, out: Path, capsys: Any, more: Any, why: str) -> None:
    home = _saved(tmp_path, out)
    _change(out, **more)
    assert _prune(capsys, out, home.parent) == (1, f"KEPT {ID} {why}\n")
    rows.lay(out / ID / "case.json", "{")
    assert _prune(capsys, out, home.parent) == (1, f"KEPT {ID} unreadable\n")


def test_no_word_of_a_client_is_printed(tmp_path: Path, out: Path, capsys: Any) -> None:
    home = _saved(tmp_path, out)
    (out / ID).rename(out / "Bell v. Yard")
    shutil.rmtree(home)
    code, said = _prune(capsys, out, home.parent)
    assert code == 0 and said.startswith("PRUNED sha-") and "Bell" not in said
    with pytest.raises(SystemExit):
        prune.main(["prune", "--Bell"])
    assert "Bell" not in capsys.readouterr().err
