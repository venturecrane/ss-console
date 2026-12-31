"""A request for the court-paper columns alone reads no discovery
and shows no Discovery tab (2026-10-23: an attorney asked for complaint, service and
answers on every litigation file; the run read discovery on 152 matters)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from openpyxl import load_workbook

from litigation_testkit import M1, LitSeat, ScriptedLit, make_inputs, make_task, matter_docs
from tasks.litigation import task, manifest, vocab
from tasks.litigation.run import LitigationRun

TODAY = dt.date(2026, 10, 7)
COURT = {"columns": "court"}


@pytest.fixture(autouse=True)
def _pricing(tmp_path: Path, pricing_path: Path) -> None:
    (tmp_path / "pricing.json").write_text(pricing_path.read_text())


def _parsed(tmp_path: Path, **over):
    return task.load(make_task(tmp_path / "j", **over))


def test_the_columns_are_what_the_task_says_never_what_its_text_says(tmp_path):
    """The broker checked what was asked for. "Thanks for your service" and "the complaint" in a request once made a
    court-only list of it (2026-12-28)."""
    asked = "Thanks for your service. Please send the litigation list, with every answer and complaint."
    assert _parsed(tmp_path, request_text=asked).court_only is False
    assert _parsed(tmp_path, request_text=asked, columns="court").court_only is True
    assert _parsed(tmp_path, trigger="scheduled", message_ref="scheduled:2026-10-29", columns="court").court_only


@pytest.mark.parametrize(
    "bad", [{"columns": "all"}, {"columns": 7}, {"columns": "court", "report": "deadlines", "workbooks": ["deadlines"]}]
)
def test_any_other_columns_or_columns_on_another_report_are_refused(tmp_path, bad):
    with pytest.raises(task.LitigationTaskError, match="columns"):
        _parsed(tmp_path, **bad)


def _run(tmp_path: Path, **asked: str) -> LitigationRun:
    seat = LitSeat({M1: matter_docs()})
    return LitigationRun(
        make_task(tmp_path / "job", **asked),
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=tmp_path / "state",
        seat_factory=lambda: seat,
        client=ScriptedLit(),
        log=lambda m: None,
        today=lambda: TODAY,
        readback_pause=0.0,
    )


def test_a_court_only_run_reads_no_discovery_and_shows_no_discovery_tab(tmp_path):
    r = _run(tmp_path, **COURT)
    v = r.run()
    assert v.verdict == "delivered", v.reason
    st = manifest.load_prior(tmp_path / "state", M1)
    assert set(st["fields_read"]) == {vocab.GROUP_CASE, vocab.GROUP_DEFENDANTS}  # the next full list reads discovery
    assert "Discovery" not in load_workbook(r._out()).sheetnames


def _discovery_divergence(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every matter's parity carries one unexplained discovery change, the
    shape that held a court-only list on 2026-10-23."""
    from tasks.litigation import parity

    real = parity.compare

    def compare(*a, **kw):
        return [
            *real(*a, **kw),
            {
                "path": "discovery_propounded[frogs|delta].date",
                "label": "x",
                "old": "2026-06-01",
                "new": None,
                "explained": False,
                "why": "changed with no document cited",
            },
        ]

    monkeypatch.setattr(parity, "compare", compare)


def test_a_court_only_list_does_not_hold_on_discovery_it_did_not_read(tmp_path, monkeypatch):
    _discovery_divergence(monkeypatch)
    v = _run(tmp_path, **COURT).run()
    assert v.verdict == "delivered", v.reason


def test_a_full_list_still_holds_on_an_unexplained_discovery_change(tmp_path, monkeypatch):
    _discovery_divergence(monkeypatch)
    v = _run(tmp_path).run()
    assert v.verdict != "delivered" and "parity_hold" in (v.reason or ""), v.reason


def test_a_court_only_list_does_not_read_the_discovery_screens(tmp_path):
    """The Discovery Details screens failing for every matter fails a full list
    (the API is down); a court-only list never reads them, so it delivers."""
    for asked, verdict in ((COURT, "delivered"), ({}, "failed")):
        (tmp_path / verdict).mkdir()
        (tmp_path / verdict / "pricing.json").write_text((tmp_path / "pricing.json").read_text())
        r = _run(tmp_path / verdict, **asked)
        r.seat.layout_errors[M1] = OSError("layouts down")
        v = r.run()
        assert v.verdict == verdict, v.reason
        assert verdict == "delivered" or "Discovery Details" in (v.reason or "")


def test_a_full_request_still_reads_discovery_and_shows_its_tab(tmp_path):
    r = _run(tmp_path)
    v = r.run()
    assert v.verdict == "delivered", v.reason
    assert set(manifest.load_prior(tmp_path / "state", M1)["fields_read"]) == set(vocab.GROUPS)
    assert "Discovery" in load_workbook(r._out()).sheetnames


def test_a_discovery_paper_a_court_only_list_skipped_is_read_by_the_next_full_list(tmp_path):
    """2026-10-27 review, MC-1: the court-only list committed the matter's whole
    file list to the manifest, so a discovery paper that arrived before it was
    no longer new to the next list and was never read for discovery."""
    from tasks.litigation import inventory
    from jobs_testkit import make_pdf

    assert _run(tmp_path).run().verdict == "delivered"
    state = tmp_path / "state"
    rfp = (
        "f-d1",
        "Request for Production Delta.pdf",
        make_pdf(["REQUEST FOR PRODUCTION, SET ONE"]),
        "2026-10-01T10:00:00",
    )
    r = LitigationRun(
        make_task(tmp_path / "job2", **COURT),
        inputs_dir=str(make_inputs(tmp_path / "inputs2")),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=state,
        seat_factory=lambda: LitSeat({M1: [*matter_docs(), rfp]}),
        client=ScriptedLit(),
        log=lambda m: None,
        today=lambda: TODAY,
        readback_pause=0.0,
    )
    v = r.run()
    assert v.verdict == "delivered", v.reason
    assert "f-d1" not in manifest.load_manifest(state, M1), "the skipped discovery paper is not consumed"
    assert "f-c1" in manifest.load_manifest(state, M1), "the papers it did read are"

    files = inventory.files_of(r.data, M1)
    nxt = manifest.plan_matter(files, manifest.load_prior(state, M1), manifest.load_manifest(state, M1), r.firm, TODAY)
    assert "f-d1" in nxt["trigger_files"] and vocab.GROUP_DISCOVERY in nxt["read_groups"], nxt
