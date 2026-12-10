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


def test_against_source_a_correct_cut_is_the_same_with_no_old_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """(a) The workspace's Exhibit A could not be cut by the old path at all (2026-12-09): the new cut is
    compared with its source pages instead, and a correct cut is the same."""
    home = _home(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
    code = cut_proof.main([JOB, "--home", str(home), "--against-source", "--new-only", "--cap-mb", CAP])
    lines = capsys.readouterr().out.splitlines()
    ex = dict(f.split("=") for f in lines[0].split())
    whole = dict(f.split("=") for f in lines[-1].split())
    assert ex["pages"] == "20" and ex["mismatched"] == "0" and ex["same"] == "yes"
    assert whole["mismatched"] == "0" and whole["same"] == "yes" and whole["pass"] == "yes" and code == 0
    assert "peak_old_mb" not in "\n".join(lines)


def _source(tmp_path: Path) -> Path:
    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
    source = tmp_path / "pooled.pdf"
    _pooled(pymupdf, source, 12, 806, 283)
    return source


def test_against_source_a_cut_with_two_pages_swapped_differs(tmp_path: Path) -> None:
    """(b) A cut whose pages are out of the order asked is told from its sources, page by page."""
    from workrunner_adapters import chron_records

    source = _source(tmp_path)
    asked = [(source, [3, 4, 5, 6])]
    right, swapped = tmp_path / "right.pdf", tmp_path / "swapped.pdf"
    chron_records.cut_pdf(asked, right)
    chron_records.cut_pdf([(source, [3, 5, 4, 6])], swapped)
    assert cut_proof.source_mismatches(right, asked) == (4, 0)
    assert cut_proof.source_mismatches(swapped, asked) == (4, 2)


def test_against_source_a_cut_with_a_page_blanked_differs(tmp_path: Path) -> None:
    """(b) A cut page that came out blank is told from its source."""
    from workrunner_adapters import chron_records

    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
    source = _source(tmp_path)

    asked = [(source, [2, 7, 9])]
    cut, blanked = tmp_path / "cut.pdf", tmp_path / "blanked.pdf"
    chron_records.cut_pdf(asked, cut)
    with pymupdf.open(str(cut)) as doc:
        doc.delete_page(1)
        doc.new_page(pno=1, width=doc[0].rect.width, height=doc[0].rect.height)
        doc.save(str(blanked))
    assert cut_proof.source_mismatches(blanked, asked) == (3, 1)


def test_detail_names_each_differing_page_by_codes_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """--detail: one line per page that differs, with where it sits and what differs, no word of the page."""
    from workrunner_adapters import chron_records

    source = _source(tmp_path)
    asked = [(source, [3, 4, 5, 6])]
    swapped = tmp_path / "swapped.pdf"
    chron_records.cut_pdf([(source, [3, 5, 4, 6])], swapped)
    assert cut_proof.source_mismatches(swapped, asked, detail="A") == (4, 2)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    first = dict(f.split("=") for f in lines[0].split()[1:])
    assert first["exhibit"] == "A" and first["cut_index"] == "2" and first["source_page"] == "4"
    assert first["source_file_ordinal"] == "1" and first["image_equal"] == "false"
    assert first["rotation_src"] == first["rotation_cut"] == "0" and first["cropbox_equal"] == "true"
    for key in ("text_equal", "image_equal_noannots", "mediabox_equal", "annots_src", "annots_cut"):
        assert key in first
    assert "pooled" not in "\n".join(lines)


def test_one_page_by_both_paths_shows_the_old_path_moving_text_off_and_the_new_keeping_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--page A:2 --both: the cut's second page, cut alone by each path and compared with its source."""
    from workrunner_adapters.tests.test_pdf_prune import _quoted

    pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
    home = tmp_path / "workrunner"
    matter = home / JOB / "inputs" / "matter"
    matter.mkdir(parents=True)
    _quoted(pymupdf, matter / "9 made-up letters.pdf")
    kept = home / JOB / "state" / "kept" / "1"
    kept.mkdir(parents=True)
    plan = {"exhibits": [{"exhibit": "A", "documents": [{"file": "made-up letters.pdf", "pages": [2, 1]}]}]}
    (kept / ("c" * 64)).write_text(json.dumps(plan))
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
    args = [JOB, "--home", str(home), "--page", "A:2", "--both", "--cap-mb", CAP, "--old-cap-mb", "0"]
    assert cut_proof.main(args) == 0
    out = capsys.readouterr().out.strip()
    got = dict(f.split("=") for f in out.split())
    assert got["exhibit"] == "A" and got["cut_index"] == "2" and got["source_page"] == "1"
    assert got["source_file_ordinal"] == "1"
    assert got["text_len_new"] == got["text_len_src"] and got["pixel_diff_permille_new"] == "0"
    assert int(got["text_len_old"]) < int(got["text_len_src"])
    assert "made-up" not in out and not (home / JOB / "cut-proof").exists()


def test_a_page_past_the_exhibit_is_named_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    home = _home(tmp_path)
    assert cut_proof.main([JOB, "--home", str(home), "--page", "A:21", "--both"]) == cut_proof.NO_PLAN
    assert capsys.readouterr().out.strip() == "no_such_page"
