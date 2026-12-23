"""A row worked from fetched files alone: the pages its claims cite are read by the cite check and the checking agent
(fetched_pages.py). Invented values only. Needs the jobs venv's PDF libraries: runs in `runner half 1`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import check_agent, fetched_pages, prepare_reads, result_check
from workrunner_adapters.tests.check_support import Confirm, doc, world

pymupdf = pytest.importorskip("pymupdf")
pytest.importorskip("pypdf")

__all__ = ["world"]

VISIT = "Invented Clinic visit note. The plaintiff was seen on May 6, 2024 for neck pain."
BILL = "Invented Imaging statement. Billed 2,975.00 on June 9, 2024."


def _pdf(*texts: str) -> bytes:
    d = pymupdf.open()
    for t in texts:
        d.new_page().insert_text((72, 72), t)
    return d.tobytes()


def _scan() -> bytes:
    d = pymupdf.open()
    d.new_page().draw_rect(pymupdf.Rect(60, 120, 540, 700), color=(0, 0, 0), fill=(0.1, 0.1, 0.1))
    return d.tobytes()


def _row(tmp_path: Path) -> Path:
    """No prepared/, no pages/: only what ``row_tools fetch`` laid out."""
    home = tmp_path / "workrunner" / "owed-7"
    files = home / fetched_pages.FILES
    files.mkdir(parents=True)
    (files / "fid-v visit.pdf").write_bytes(_pdf("Cover.", "Index.", VISIT))
    (files / "fid-b bills.pdf").write_bytes(_pdf(BILL))
    (files / "fid-s scan.pdf").write_bytes(_scan())
    (home / "cap_usd").write_text("50")
    return home


def _result(home: Path, cites: list[dict[str, Any]], *lines: str) -> dict[str, Any]:
    letter = home / "out" / "Opposition.docx"
    letter.parent.mkdir(exist_ok=True)
    letter.write_bytes(doc(*lines))
    return {"form": "new_document", "message": "Attached is Opposition.docx",
            "files": [{"path": str(letter), "name": "Opposition.docx"}], "claims": cites}  # fmt: skip


def _check(home: Path, result: dict[str, Any]) -> dict[str, Any]:
    result_check.run(
        home, {"id": "owed-7", "matter_id": "m-1", "envelope": {"lane": "drafting"}}, result, owed="owed-7"
    )
    return json.loads((home / result_check.CHECK_JSON).read_text())


def test_cited_pages_of_fetched_files_are_read_by_name_or_by_id(tmp_path: Path, world: Confirm,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 5.0)
    home = _row(tmp_path)
    asked: list[str] = []
    defaults = check_agent.check.__kwdefaults__
    assert defaults is not None  # the checker's model call is a keyword default; the test answers in its place
    monkeypatch.setitem(defaults, "call", lambda unit, *a, **k: asked.append(unit.text) or '{"findings": []}')
    cites = [{"text": "The plaintiff was seen on May 6, 2024.", "file": "visit.pdf", "page": 3,
              "quote": "seen on May 6, 2024"},
             {"text": "Billed 2,975.00", "file": "fid-b", "page": 1, "quote": "Billed 2,975.00"}]  # fmt: skip
    got = _check(home, _result(home, cites, "The plaintiff was seen on May 6, 2024.", "Imaging billed $2,975.00."))
    assert [n for n in got["notes"] if n["code"] == "quote_unchecked"] == []
    assert "verify" not in got.get("skipped", [])
    assert asked  # the checker read the document against the pages the lead cited
    assert sorted(p.parent.name + "/" + p.name for p in (home / "pages").glob("*/*.txt")) == [
        "fid-b/1.txt",
        "fid-v/3.txt",
    ]


def test_a_misquote_on_a_fetched_page_is_refused_not_left_unchecked(tmp_path: Path, world: Confirm) -> None:
    home = _row(tmp_path)
    cites = [{"text": "Seen May 7, 2024.", "file": "visit.pdf", "page": 3, "quote": "seen on May 7, 2024"}]
    got = _check(home, _result(home, cites, "Seen May 7, 2024."))
    assert [f["code"] for f in got["findings"]] == ["quote_not_on_page"]


def test_a_scanned_page_is_not_laid_out_and_a_name_two_files_share_is_never_guessed(tmp_path: Path) -> None:
    home = _row(tmp_path)
    (home / fetched_pages.FILES / "fid-w visit.pdf").write_bytes(_pdf(VISIT))
    cites = {"claims": [{"file": "fid-s", "page": 1}, {"file": "visit.pdf", "page": 3}, {"file": "fid-v", "page": 9}]}
    assert fetched_pages.lay_cited(home, cites) == 0  # a scan has no text layer; the name is two files'; no page 9
    assert not (home / "pages").exists()
    assert fetched_pages.lay_cited(home, {"claims": [{"file": "fid-v", "page": 3}]}) == 1
    assert fetched_pages.lay_cited(home, {"claims": [{"file": "fid-v", "page": 3}]}) == 0  # laid once
