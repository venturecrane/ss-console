"""The audit of filed cuts finds a page the old cut moved text off, and passes a good cut (2026-12-09).

Made-up PDFs only. The bad cut is made by the old cut itself (chron_records ``cut_pdf`` with ``prune=False``,
the path before 2026-12-09, saved with MuPDF's ``clean``), the good one by copying the pages with nothing rewritten.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import chron_records, cut_audit

JOB = "01M9E4DAE4XK8806PC35Q27SHN"
#: Text set by a leading and shown with the next-line operators: what the old cut's rewrite moves off.
QUOTED = b"BT /helv 11 Tf 14 TL 72 700 Td (Line one) Tj (Line two) ' (Line three) ' T* (Line four) Tj ET\n"


def _lib() -> Any:
    return pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")


def _source(pymupdf: Any, path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "seed", fontname="helv")
    doc.update_stream(page.get_contents()[0], QUOTED)
    doc.new_page().insert_text((72, 72), "A plain second page", fontname="helv")
    doc.save(str(path))


def _good_cut(pymupdf: Any, source: Path, dest: Path) -> None:
    with pymupdf.open() as out, pymupdf.open(str(source)) as src:
        for n in (0, 1):
            out.insert_pdf(src, from_page=n, to_page=n)
        out.save(str(dest), garbage=4, deflate=True)


def _job(tmp_path: Path, bad: bool, plan: bool = True) -> Path:
    pymupdf = _lib()
    home = tmp_path / "workrunner"
    job = home / JOB
    matter = job / "inputs" / "matter"
    matter.mkdir(parents=True)
    source = matter / "9 made-up letters.pdf"
    _source(pymupdf, source)
    cut = job / "cuts" / "cut-1.pdf"
    cut.parent.mkdir()
    if bad:
        chron_records.cut_pdf([(source, [1, 2])], cut, prune=False)  # the old cut, saved with clean
    else:
        _good_cut(pymupdf, source, cut)
    sha = hashlib.sha256(cut.read_bytes()).hexdigest()
    kept = job / "state" / "kept" / "1"
    kept.mkdir(parents=True)
    (kept / sha).write_bytes(cut.read_bytes())
    receipts = {"k1": {"name": "Exhibit A - LETTERS.pdf", "sha256": sha, "file_id": "f1"}}
    (job / "filed.json").write_text(json.dumps(receipts))
    if plan:
        exhibits = {"exhibits": [{"exhibit": "A", "documents": [{"file": "made-up letters.pdf", "pages": [1, 2]}]}]}
        (kept / ("e" * 64)).write_text(json.dumps(exhibits))
    return home


def _fields(line: str) -> dict[str, str]:
    return dict(f.split("=", 1) for f in line.split())


def _run(home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> tuple[int, list[str]]:
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
    code = cut_audit.main([JOB, "--home", str(home), "--cap-mb", "0"])
    return code, [x for x in capsys.readouterr().out.splitlines() if not x.startswith("offpage ")]


def test_a_page_the_old_cut_moved_text_off_is_found_against_its_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    code, lines = _run(_job(tmp_path, bad=True), capsys, monkeypatch)
    one, whole = _fields(lines[0]), _fields(lines[-1])
    assert one["file_ordinal"] == "1" and one["pages"] == "2" and one["source_map"] == "plan"
    assert one["pages_with_text_loss"] == "1" and one["worst_cut_index"] == "1"
    assert int(one["worst_chars_lost"]) > 0 and int(one["offpage_lines"]) > 0
    assert whole["pages_with_text_loss"] == "1" and code == 1
    assert "letters" not in "\n".join(lines).lower()  # codes only


def test_a_good_cut_is_not_flagged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    code, lines = _run(_job(tmp_path, bad=False), capsys, monkeypatch)
    one = _fields(lines[0])
    assert one["source_map"] == "plan" and one["pages_with_text_loss"] == "0" and one["offpage_lines"] == "0"
    assert code == 0


@pytest.mark.parametrize("bad", [True, False])
def test_with_no_source_map_the_cut_alone_is_read_for_lines_off_the_page(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, bad: bool
) -> None:
    code, lines = _run(_job(tmp_path, bad=bad, plan=False), capsys, monkeypatch)
    one, whole = _fields(lines[0]), _fields(lines[-1])
    assert one["source_map"] == "source_map_missing" and whole["source_map_missing"] == "1"
    assert (int(one["offpage_lines"]) > 0) is bad
    assert code == (1 if bad else 0)


def test_a_hand_builds_folder_is_read_as_filed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _job(tmp_path, bad=True, plan=False)
    build = tmp_path / "hand"
    (build / "sources").mkdir(parents=True)
    (build / "out.pdf").write_bytes((home / JOB / "cuts" / "cut-1.pdf").read_bytes())
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
    assert cut_audit.main(["--dir", str(build), "--cap-mb", "0"]) == 1
    lines = [x for x in capsys.readouterr().out.splitlines() if not x.startswith("offpage ")]
    one = _fields(lines[0])
    assert one["source_map"] == "source_map_missing" and int(one["offpage_lines"]) > 0


def _offpage(out: str) -> list[dict[str, str]]:
    return [_fields(x.removeprefix("offpage ")) for x in out.splitlines() if x.startswith("offpage ")]


def test_each_off_page_line_of_the_old_cut_carries_the_faults_signature(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no source map: the lines are after a TD that set a leading of -700, hundreds of points out,
    on a page whose stream the cut rewrote; whether the source has them is unknown."""
    home = _job(tmp_path, bad=True, plan=False)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
    cut_audit.main([JOB, "--home", str(home), "--cap-mb", "0"])
    lines = _offpage(capsys.readouterr().out)
    assert lines and all(x["file_ordinal"] == "1" and x["cut_index"] == "1" for x in lines)
    assert all(x["signature"] == "yes" and x["rewritten"] == "yes" for x in lines)
    assert all(int(x["below_pt"]) >= 300 and x["source_has_same"] == "unknown" for x in lines)


def test_text_the_source_itself_draws_off_the_page_is_told_normal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A filed file whose same-named source draws the same lines off its page: no signature, the same."""
    pymupdf = _lib()
    home = tmp_path / "workrunner"
    job = home / JOB
    (job / "inputs" / "matter").mkdir(parents=True)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "seed", fontname="helv")
    doc.update_stream(page.get_contents()[0], b"BT /helv 11 Tf 72 900 Td (Printer marks above) Tj ET\n")
    source = job / "inputs" / "matter" / "5 Records.pdf"
    doc.save(str(source))
    filed = job / "out" / "Records.pdf"
    filed.parent.mkdir()
    filed.write_bytes(source.read_bytes())
    sha = hashlib.sha256(filed.read_bytes()).hexdigest()
    (job / "filed.json").write_text(json.dumps({"k": {"name": "Records.pdf", "sha256": sha}}))
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
    cut_audit.main([JOB, "--home", str(home), "--cap-mb", "0"])
    out = capsys.readouterr().out
    lines = _offpage(out)
    assert len(lines) == 1 and lines[0]["signature"] == "no" and lines[0]["rewritten"] == "no"
    assert lines[0]["source_has_same"] == "yes"
    assert "source_map=by_name" in out and "pages_with_text_loss=0" in out


def test_a_cut_with_its_kept_source_map_is_checked_against_its_sources(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The map the runner now keeps beside each cut (chron_pages ``write_map``) maps the pages, no list needed."""
    from workrunner_adapters import chron_pages

    home = _job(tmp_path, bad=True, plan=False)
    job = home / JOB
    chron_pages.write_map(job / "cuts" / "cut-1.pdf", [(job / "inputs" / "matter" / "9 made-up letters.pdf", [1, 2])])
    code, lines = _run(home, capsys, monkeypatch)
    one = _fields(lines[0])
    assert one["source_map"] == "kept" and one["pages_with_text_loss"] == "1" and int(one["worst_chars_lost"]) > 0
    assert code == 1
