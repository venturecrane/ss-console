"""A draft's pages beside its example's (workrunner_adapters/page_pairs.py). Every document is invented."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from packs.law_ca.tests import paper_support as paper
from workrunner_adapters import handover_from_worker, page_pairs, result_format, row_tools
from workrunner_adapters.result_format import Pair

ROW = {"id": "owed-1", "matter_id": "m-1", "envelope": {"lane": "demand"}}


@pytest.mark.parametrize(
    ("draft", "example", "want"),
    [
        (200, 9, [("page-1", 0, 0), ("page-2", 1, 1), ("last-page-but-one", 198, 7), ("last-page", 199, 8)]),
        (1, 1, [("page-1", 0, 0)]),
        (2, 2, [("page-1", 0, 0), ("page-2", 1, 1)]),
        (1, 5, [("page-1", 0, 0), ("page-2", None, 1), ("last-page-but-one", None, 3), ("last-page", 0, 4)]),
    ],
)
def test_only_the_first_two_pages_and_the_last_two_are_paired(draft, example, want) -> None:
    assert page_pairs.pages(draft, example) == want


def _home(tmp_path: Path, example: bytes) -> tuple[Path, Path]:
    home = tmp_path / "workrunner" / "owed-1"
    folder = home / "inputs" / "examples" / "litigation"
    folder.mkdir(parents=True)
    (folder / "example 1.docx").write_bytes(example)
    made, result = tmp_path / "Requests, Set One.docx", tmp_path / "result.json"
    made.write_bytes(paper.paper(starts=""))
    result.write_text(json.dumps({"form": "new_document", "files": [{"path": str(made)}]}))
    return home, result


def test_a_document_that_cannot_be_rendered_is_one_line_and_the_check_goes_on(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(result_format, "pdf_of", lambda _d: None)
    home, result = _home(tmp_path, paper.paper())
    assert row_tools.check(home, ROW, result) == "ok"
    out = capsys.readouterr().out.splitlines()
    assert out[0] == str(home / "check.json") and len(out) == 2 and out[1].startswith("NO PAIRS for document 1: ")
    assert not (home / page_pairs.FOLDER).exists()


def test_filings_own_check_draws_nothing(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER: draw them in result_check.run, and the finish renders the example and waits for it."""
    asked: list[bytes] = []
    monkeypatch.setattr(result_format, "pdf_of", lambda d: asked.append(d))
    monkeypatch.setenv("OPS_INBOX", str(tmp_path / "inbox"))
    example = paper.paper()
    home, result = _home(tmp_path, example)

    def seat(op: str, _args: dict) -> dict:
        return {"ok": True, "row": ROW} if op == "handover_row" else {"ok": True}

    handover_from_worker.stage_result(seat, home, "owed-1", json.loads(result.read_text()))
    assert asked and example not in asked and not (home / page_pairs.FOLDER).exists()


@pytest.mark.skipif(not shutil.which("soffice"), reason="no LibreOffice on this machine")
def test_the_leads_check_prints_each_pair_to_open_and_renders_each_file_once(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    result_format.pdf_of.cache_clear()
    example = paper.paper(body=40)
    home, result = _home(tmp_path, example)
    (home / page_pairs.FOLDER).mkdir()
    (home / page_pairs.FOLDER / "9-old-page-1.png").write_bytes(b"of an earlier draft")
    row_tools.check(home, ROW, result)
    out = capsys.readouterr().out.splitlines()
    at = out.index(page_pairs.OPEN)
    names = [Path(x).name for x in out[at + 1 :]]
    assert names == [f"1-requests-set-one-{x}.png" for x in ("page-1", "page-2", "last-page-but-one", "last-page")]
    assert sorted(names) == sorted(p.name for p in (home / page_pairs.FOLDER).iterdir())
    assert result_format.pdf_of.cache_info().misses == 2  # the draft, also read for its table's rows, and the example
    picture = pymupdf.Pixmap(str(home / page_pairs.FOLDER / names[0]))
    assert picture.width > 1600 and picture.width > picture.height


def test_one_document_that_fails_does_not_lose_the_others_pairs(tmp_path: Path, monkeypatch) -> None:
    def write(folder: Path, pair: Pair, n: int) -> list[Path]:
        if pair.name == "a.docx":
            raise ValueError("invented words of a client")
        return [folder / f"{n}.png"]

    monkeypatch.setattr(page_pairs, "write", write)
    said = page_pairs.told(tmp_path, [Pair("a.docx", b"", b""), Pair("b.docx", b"", b"")])
    assert said[:2] == [page_pairs.OPEN, str(tmp_path / page_pairs.FOLDER / "2.png")]
    assert len(said) == 3 and "ValueError" in said[2] and "invented" not in said[2]
