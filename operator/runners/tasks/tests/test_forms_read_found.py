"""The find stage reads a found form set's boxes only when the Operator drafts
form sets (``lane_hook.by_operator``, the firm's answer); off, nothing is read or spent.
Every name and value here is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tasks.drafting.forms import read_stage
from tasks.drafting.outcome import DraftingFailed


def _task(tmp: Path, drafted_by: str, on_disk: bool = True) -> tuple[Path, Path]:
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
    data, _ = _task(tmp_path, "operator")
    calls = _spy(monkeypatch)
    got = read_stage.read_found(data, tmp_path, None, "m", by_operator=False, log=print)
    assert got == [] and calls == []


def test_on_reads_each_operator_form_set_by_its_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data, pdf = _task(tmp_path, "operator")
    calls = _spy(monkeypatch)
    assert read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print) == [1]
    assert calls == [(pdf, 1)]


def test_on_leaves_an_smd_form_set_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data, _ = _task(tmp_path, "smd")
    calls = _spy(monkeypatch)
    assert read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print) == [] and calls == []


def _alone(tmp: Path) -> None:
    """The text set is SMD's: the form is the task's only Operator set."""
    raw = json.loads((tmp / "served.json").read_text())
    raw["sets"][0]["drafted_by"] = "smd"
    (tmp / "served.json").write_text(json.dumps(raw))


def test_a_missing_form_file_beside_a_text_set_is_held_for_smd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data, _ = _task(tmp_path, "operator", on_disk=False)
    calls = _spy(monkeypatch)
    assert read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print) == [] and calls == []
    assert [s["drafted_by"] for s in json.loads((tmp_path / "served.json").read_text())["sets"]] == ["operator", "smd"]
    rec = read_stage.records(tmp_path)["1"]
    assert rec["outcome"] == "form_incomplete" and "not on disk" in rec["held_for_smd"]


def test_a_missing_form_file_with_nothing_else_to_draft_stops_form_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, _ = _task(tmp_path, "operator", on_disk=False)
    _alone(tmp_path)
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
    data, _ = _task(tmp_path, "operator")
    calls = _unconfirmed(monkeypatch)
    assert read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print) == [] and calls == [1]
    sets = json.loads((tmp_path / "served.json").read_text())["sets"]
    assert [s["drafted_by"] for s in sets] == ["operator", "smd"]  # the reply lists it as being prepared by us


def test_a_form_no_read_confirms_with_nothing_else_to_draft_still_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A guard, not a change: a task whose only Operator set is the form has nothing else to draft."""
    data, _ = _task(tmp_path, "operator")
    raw = json.loads((tmp_path / "served.json").read_text())
    raw["sets"][0]["drafted_by"] = "smd"
    (tmp_path / "served.json").write_text(json.dumps(raw))
    _unconfirmed(monkeypatch)
    with pytest.raises(DraftingFailed, match="^form_unconfirmed: "):
        read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print)
    assert json.loads((tmp_path / "served.json").read_text())["sets"][1]["drafted_by"] == "operator"


# ---- several form sets: every set is read before any is held (2026-11-30, invented values) ----


def _form(src: str) -> dict[str, Any]:
    return {"set_type": "form_interrogatories", "drafted_by": "operator", "source": src, "request_count": 1}


TEXT = {"set_type": "special_interrogatories", "drafted_by": "operator", "source": "t"}


def _forms_task(tmp: Path, sets: list[dict[str, Any]]) -> Path:
    data = tmp / "data"
    data.mkdir()
    rows = []
    for s in sets:
        p = tmp / f"{s['source']}.pdf"
        p.write_bytes(b"invented")
        rows.append({"id": s["source"], "path": str(p)})
    (data / "corpus.json").write_text(json.dumps(rows))
    (tmp / "served.json").write_text(json.dumps({"sets": sets}))
    return data


def _reads(monkeypatch: pytest.MonkeyPatch, bad: set[int], record: bool = False) -> None:
    """Each set's box read as the real one ends: ``checked`` in served.json
    (agreed) or a stop that records its reads (``bad``); ``record``: an agreed
    read records its reads too."""

    def read(pdf: Any, jd: Path, i: int, door: Any, model: Any, **kw: Any) -> list[str]:
        if i in bad:
            raise read_stage._stop(jd, {"set": i, "reads": [f"read of set {i}"]}, "form_unconfirmed", "invented")
        raw = json.loads((Path(jd) / "served.json").read_text())
        raw["sets"][i]["checked"] = ["1.1"]
        (Path(jd) / "served.json").write_text(json.dumps(raw))
        if record:
            read_stage.save_record(jd, {"set": i, "reads": [f"read of set {i}"], "outcome": "agreed"})
        return ["1.1"]

    monkeypatch.setattr(read_stage, "read_served_form", read)


def _drafters(tmp: Path) -> list[str]:
    return [s["drafted_by"] for s in json.loads((tmp / "served.json").read_text())["sets"]]


@pytest.mark.parametrize(
    ("bad", "read", "drafters"), [({1}, [0], ["operator", "smd"]), ({0}, [1], ["smd", "operator"])]
)
def test_two_form_sets_one_unconfirmed_holds_it_and_drafts_the_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: set[int], read: list[int], drafters: list[str]
) -> None:
    data = _forms_task(tmp_path, [_form("a"), _form("b")])
    _reads(monkeypatch, bad)
    assert read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print) == read
    assert _drafters(tmp_path) == drafters


def test_two_form_sets_both_unconfirmed_with_nothing_else_stop_on_the_first_and_hold_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _forms_task(tmp_path, [_form("a"), _form("b")])
    _reads(monkeypatch, {0, 1})
    with pytest.raises(DraftingFailed, match="^form_unconfirmed: ") as exc:
        read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print)
    assert "invented" in str(exc.value) and _drafters(tmp_path) == ["operator", "operator"]
    rec = json.loads((tmp_path / read_stage.RECORD).read_text())
    assert set(rec.get("sets") or {}) == {"0", "1"}  # both sets' reads kept for SMD


def test_a_held_sets_reads_and_reason_survive_a_later_sets_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _forms_task(tmp_path, [_form("a"), TEXT, _form("c")])
    _reads(monkeypatch, {0, 2})
    assert read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print) == []
    assert _drafters(tmp_path) == ["smd", "operator", "smd"]
    recs = json.loads((tmp_path / read_stage.RECORD).read_text()).get("sets") or {}
    for i in ("0", "2"):  # each held set keeps its own reads and why it was held
        assert recs[i]["reads"] == [f"read of set {i}"] and recs[i]["outcome"] == "form_unconfirmed"
        assert "form_unconfirmed" in recs[i]["held_for_smd"]


def test_an_agreed_read_after_a_held_one_merges_into_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _forms_task(tmp_path, [_form("a"), TEXT, _form("c")])
    _reads(monkeypatch, {0}, record=True)
    assert read_stage.read_found(data, tmp_path, None, "m", by_operator=True, log=print) == [2]
    recs = read_stage.records(tmp_path)
    assert recs["0"]["reads"] == ["read of set 0"] and "held_for_smd" in recs["0"]
    assert recs["2"]["outcome"] == "agreed"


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
