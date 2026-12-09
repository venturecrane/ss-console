"""The cut proof on a made-up job home: old and new cuts each in a process of their own, peaks and pages
compared, codes only (2026-12-09)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from workrunner_adapters import cut_proof
from workrunner_adapters.tests.test_chron_cuts import _pooled

JOB = "01M9E4DAE4XK8806PC35Q27SHN"
#: macOS does not hold a process to an address-space cap; Linux (the workspace, CI) does.
CAP = "0" if sys.platform == "darwin" else "2048"


def _home(tmp_path: Path) -> Path:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
    home = tmp_path / "workrunner"
    matter = home / JOB / "inputs" / "matter"
    matter.mkdir(parents=True)
    _pooled(pymupdf, matter / "123 made-up scan.pdf", 60, 1612, 566)
    kept = home / JOB / "state" / "kept" / "1"
    kept.mkdir(parents=True)
    plan = {
        "exhibits": [
            {"exhibit": "A", "title": "RECORDS", "documents": [{"file": "made-up scan.pdf", "pages": ["1-20"]}]}
        ]
    }
    (kept / ("a" * 64)).write_text(json.dumps(plan))
    (kept / ("b" * 64)).write_bytes(b"%PDF not a plan")
    return home


def test_old_and_new_cut_the_same_pages_and_the_new_peak_is_a_fraction(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _home(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
    code = cut_proof.main([JOB, "--home", str(home), "--cap-mb", CAP, "--old-cap-mb", "0"])
    lines = capsys.readouterr().out.splitlines()
    fields = dict(f.split("=") for f in lines[-1].split())
    ex = dict(f.split("=") for f in lines[0].split())
    assert ex["exhibit"] == "A" and ex["pages"] == "20" and ex["same"] == "yes"
    assert int(fields["peak_old_mb"]) > 2 * int(fields["peak_new_mb"])
    assert fields["same"] == "yes" and fields["pass"] == "yes" and code == 0
    assert not (home / JOB / "cut-proof").exists()
    assert "made-up" not in "\n".join(lines)  # codes only, never a file's name


def test_new_only_never_runs_the_old_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _home(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
    assert cut_proof.main([JOB, "--home", str(home), "--new-only", "--cap-mb", CAP]) == 0
    out = capsys.readouterr().out
    assert "peak_old_mb" not in out and out.splitlines()[-1].endswith("same=not_compared pass=yes")


def test_a_job_with_no_exhibit_list_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
    assert cut_proof.main([JOB, "--home", str(tmp_path)]) == cut_proof.NO_PLAN
    assert capsys.readouterr().out.strip() == "no_exhibit_list"
    assert os.listdir(tmp_path) == []
