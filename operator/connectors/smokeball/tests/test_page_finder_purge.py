"""A matter's page index is purged where the seat keeps it, and the purge can be
proved (gone means gone, CN1 of the 2026-12-04 code review).

The records task, removed 2026-12-25, wrote the index to the tasks data dir's
``page-index``, and a seat that ran it still holds it. Until this fix the connector's default was the older
``/opt/data/smokeball-page-index``, so the documented purge, run from a console
shell with no env, read an empty directory, printed "0 cached index(es)
removed" and exited 0 while the matter's index survived.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from smokeball_connector import page_finder as pf
from smokeball_connector import page_finder_tools as pft
from smokeball_connector import seat_layout


def _index(base: Path, name: str, matters: list[str]) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{name}.json"
    path.write_text(json.dumps({"matters": matters, "pages": {}}), encoding="utf-8")
    return path


def test_the_default_index_dir_is_where_the_records_task_left_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(pf.INDEX_DIR_ENV, raising=False)
    assert pf.DEFAULT_INDEX_DIR == seat_layout.TASKS_PAGE_INDEX == "/opt/data/tasks/page-index"
    assert pf.index_dir() == Path("/opt/data/tasks/page-index")
    # The directory was made as ${TASKS_DATA_DIR}/page-index.
    assert seat_layout.TASKS_PAGE_INDEX == f"{seat_layout.TASKS_DATA}/page-index"


def test_purge_with_index_dir_removes_only_that_matters_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(pf.INDEX_DIR_ENV, raising=False)
    gone = _index(tmp_path, "abc", ["m-1"])
    kept = _index(tmp_path, "def", ["m-2"])
    assert pft.main(["purge", "--matter", "M-1", "--index-dir", str(tmp_path)]) == 0
    assert "1 cached index(es) removed" in capsys.readouterr().out
    assert not gone.exists() and kept.exists()


def test_purge_of_a_missing_index_dir_refuses_instead_of_reporting_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(pf.INDEX_DIR_ENV, str(tmp_path / "not-here"))
    assert pft.main(["purge", "--matter", "m-1"]) == 2
    out = capsys.readouterr()
    assert "0 cached" not in out.out
    assert "no page index directory" in out.err


def test_probe_exits_nonzero_while_an_index_names_the_matter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(pf.INDEX_DIR_ENV, raising=False)
    _index(tmp_path, "abc", ["m-1", "m-3"])
    _index(tmp_path, "def", ["m-2"])
    assert pft.main(["probe", "--matter", "m-1", "--index-dir", str(tmp_path)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["names_it"] == 1 and report["indexes"] == ["abc.json"]
    assert pft.main(["purge", "--matter", "m-1", "--index-dir", str(tmp_path)]) == 0
    capsys.readouterr()
    assert pft.main(["probe", "--matter", "m-1", "--index-dir", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["names_it"] == 0
    assert pft.main(["probe", "--matter", "m-2", "--index-dir", str(tmp_path)]) == 1


def test_probe_of_a_missing_index_dir_refuses(tmp_path: Path) -> None:
    assert pft.main(["probe", "--matter", "m-1", "--index-dir", str(tmp_path / "not-here")]) == 2
