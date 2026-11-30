"""The find stage reads a found form set's boxes only when the Operator drafts
form sets (``lane_hook.by_operator``, the firm's answer); off, nothing is read or spent.
Every name and value here is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from jobs.drafting.forms import read_stage
from jobs.drafting.outcome import DraftingFailed


def _job(tmp: Path, drafted_by: str, on_disk: bool = True) -> tuple[Path, Path]:
    data = tmp / "data"
    data.mkdir()
    pdf = tmp / "form.pdf"
    if on_disk:
        pdf.write_bytes(b"invented")
    (data / "corpus.json").write_text(json.dumps([{"id": "f1", "path": str(pdf)}]))
    sets = [
        {"set_type": "special_interrogatories", "drafted_by": "operator", "source": "f2"},
        {"set_type": "form_interrogatories", "drafted_by": drafted_by, "source": "f1", "request_count": 3},
    ]
    (tmp / "served.json").write_text(json.dumps({"sets": sets}))
    return data, pdf


def _spy(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(read_stage, "read_served_form", lambda pdf, jd, i, door, model, **kw: calls.append((pdf, i)))
    return calls


def test_off_reads_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data, _ = _job(tmp_path, "operator")
    calls = _spy(monkeypatch)
    got = read_stage.read_found(data, tmp_path, None, "m", by_operator=False, log=print)
    assert got == [] and calls == []


def test_on_reads_each_operator_form_set_by_its_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data, pdf = _job(tmp_path, "operator")
    calls = _spy(monkeypatch)
    assert read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print) == [1]
    assert calls == [(pdf, 1)]


def test_on_leaves_an_smd_form_set_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data, _ = _job(tmp_path, "smd")
    calls = _spy(monkeypatch)
    assert read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print) == [] and calls == []


def test_a_missing_file_stops_form_incomplete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data, _ = _job(tmp_path, "operator", on_disk=False)
    _spy(monkeypatch)
    with pytest.raises(DraftingFailed, match="^form_incomplete: "):
        read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print)


def _unconfirmed(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The box read of a drawn-check form no read can confirm (2026-11-30, invented values)."""
    calls: list[int] = []

    def read(pdf: Any, jd: Any, i: int, door: Any, model: Any, **kw: Any) -> None:
        calls.append(i)
        raise DraftingFailed("form_unconfirmed: the pixel read could not register form page(s) 1, 2")

    monkeypatch.setattr(read_stage, "read_served_form", read)
    return calls


def test_a_form_no_read_confirms_is_held_for_smd_and_the_text_sets_still_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, _ = _job(tmp_path, "operator")
    calls = _unconfirmed(monkeypatch)
    assert read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print) == [] and calls == [1]
    sets = json.loads((tmp_path / "served.json").read_text())["sets"]
    assert [s["drafted_by"] for s in sets] == ["operator", "smd"]  # the reply lists it as being prepared by us


def test_a_form_no_read_confirms_with_nothing_else_to_draft_still_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A guard, not a change: a job whose only Operator set is the form has nothing else to draft."""
    data, _ = _job(tmp_path, "operator")
    raw = json.loads((tmp_path / "served.json").read_text())
    raw["sets"][0]["drafted_by"] = "smd"
    (tmp_path / "served.json").write_text(json.dumps(raw))
    _unconfirmed(monkeypatch)
    with pytest.raises(DraftingFailed, match="^form_unconfirmed: "):
        read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print)
    assert json.loads((tmp_path / "served.json").read_text())["sets"][1]["drafted_by"] == "operator"


def test_one_revision_printed_with_two_spaces_on_one_page_is_still_one_revision() -> None:
    """L5 (2026-11-20 replay): the dedupe ran before whitespace was collapsed, so every real form
    read as two revisions and stopped form_unconfirmed."""
    pages = [
        "DISC-001 [Rev. January 1, 2024]",
        "DISC-001 [Rev. January  1, 2024]",
        "DISC-001 [ Rev. January 1,\n2024 ]",
    ]
    assert read_stage.revision_of(pages) == "Rev. January 1, 2024"
    assert read_stage.revision_of([*pages, "DISC-001 [Rev. July 1, 2025]"]) is None
