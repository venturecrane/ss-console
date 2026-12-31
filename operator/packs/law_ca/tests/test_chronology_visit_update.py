"""An update of a delivered chronology by the visit-facts method, end to end on the made-up matter: the firm had a
chronology of the emergency visit; the physical therapy notes arrive. Only those are read, their visits are written
as entries, and code inserts their rows into the chronology as it stands, the firm's own edit kept. Every file,
name and date here is invented.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from packs.law_ca.chronology import common
from packs.law_ca.tests import chron_support as cs, visit_support as vs
from document_deliverables.runs.api import Done, NeedHelp

CHRONOLOGY = f"Medical Chronology - {vs.CLIENT['name']}.docx"
NOTES_UPDATE = "Medical Chronology - Review Notes (added records).docx"
#: The firm's own edit to its delivered chronology, which the update must keep as it is.
EDITED = ("Pulse 88.", "Pulse 88, taken at triage.")


def _ed_only(folder: Path) -> None:
    """The records as they stood at the first delivery: the emergency department record alone."""
    for n in (1, 2):
        (folder / f"ed-{n}.txt").write_text(vs.TEXTS[(vs.ED, n)])
    pages = [{"page": n, "has_text_layer": True, "text": f"ed-{n}.txt"} for n in (1, 2)]
    (folder / "manifest.json").write_text(json.dumps({"files": [{"file": vs.ED, "page_count": 2, "pages": pages}]}))


def _edited(docx: bytes) -> bytes:
    """The delivered chronology with the firm's hand edit in its table."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(docx)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "word/document.xml":
                assert data.count(EDITED[0].encode()) == 1
                data = data.replace(EDITED[0].encode(), EDITED[1].encode())
            dst.writestr(item, data)
    return out.getvalue()


def _delivered(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> bytes:
    """The first delivery: a new chronology of the emergency visit, then edited by the firm."""
    with monkeypatch.context() as m:
        m.setattr(vs, "lay_out", _ed_only)
        first = vs.Ctx(tmp / "first")
        step, outcome = cs.run(first)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    return _edited(cs.filed(first, CHRONOLOGY))


def _update(tmp: Path, delivered: bytes, **over: object) -> vs.Ctx:
    (tmp / "second").mkdir(parents=True)
    ctx = vs.Ctx(tmp / "second", case="update", **over)
    (tmp / "second" / "delivered" / CHRONOLOGY).write_bytes(delivered)
    (tmp / "second" / "covered.json").write_text(json.dumps({"covered": [vs.ED]}))
    return ctx


def test_an_update_reads_only_the_new_records_and_inserts_their_visits_into_the_chronology_as_it_stands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "first").mkdir()
    delivered = _delivered(tmp_path, monkeypatch)
    ctx = _update(tmp_path, delivered)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert ctx.results["inventory"]["method"] == common.VISIT_FACTS
    assert {f["file"] for f in ctx.results["pages"]["files"]} == {vs.PT}, "only the files the covered record lacks"
    read = [ctx.blobs_text(k) for k, _ in ctx.calls if k.startswith(("labels:", "facts:"))]
    assert read and not any(vs.ED in t for t in read), "no covered page is read again"
    assert ctx.results["write"]["revises"] == CHRONOLOGY and "document" not in ctx.results["write"]
    rows = vs.rows_filed(ctx)
    assert [r[0] for r in rows] == ["03/04/2025", "04/02/2025", "04/09/2025"]
    assert EDITED[1] in rows[0][2], "the firm's edit is kept"
    assert "Therapeutic exercise 25 minutes" in rows[1][2] and "Manual therapy 15 minutes" in rows[2][2]
    assert cs.filed(ctx, NOTES_UPDATE), "the update's own review notes"
    # The delivered chronology lists Exhibit 1 (the ED record): the new exhibit is numbered after it, even with
    # no exhibit file beside the chronology in its folder.
    assert [e["name"] for e in ctx.effects if e["name"].startswith("Exhibit")] == [
        "Exhibit 2 - Desert Bloom Physical Therapy - 04-02-2025 - 04-09-2025 (Medical Records).pdf"
    ]
    effects = [e for e in ctx.effects if e["name"] == CHRONOLOGY]
    assert len(effects) == 1 and effects[0].get("revises") == CHRONOLOGY, (
        "filed once, as the delivered file's new version"
    )


def test_an_update_whose_delivered_folder_holds_no_chronology_of_the_firms_form_goes_to_a_person(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "first").mkdir()
    _delivered(tmp_path, monkeypatch)
    ctx = _update(tmp_path, b"not a chronology")
    step, outcome = cs.run(ctx)
    assert step == "write" and isinstance(outcome, NeedHelp) and outcome.stop_code == "work_failed", (step, outcome)
    assert "delivered" in outcome.tried and not [e for e in ctx.effects if e["name"] == CHRONOLOGY]
