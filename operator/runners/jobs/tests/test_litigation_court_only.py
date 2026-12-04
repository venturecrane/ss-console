"""A request that names court-paper columns and no discovery reads no discovery
and shows no Discovery tab (2026-10-23: an attorney asked for complaint, service and
answers on every litigation file; the run read discovery on 152 matters)."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import pytest
from openpyxl import load_workbook

from litigation_testkit import M1, LitSeat, ScriptedLit, make_inputs, make_job, matter_docs
from jobs.litigation import manifest, vocab
from jobs.litigation.firm import load
from jobs.litigation.run import LitigationRun, court_only

TODAY = dt.date(2026, 10, 7)
REQUEST = (
    "For all files that are in litigation and for which a complaint has been filed, please do the following: "
    "Note the date the complaint was filed. Note the date the defendants were served. "
    "Note the date each of the defendants filed an answer or indicate they have not filed an answer."
)


@pytest.fixture(autouse=True)
def _pricing(tmp_path: Path, pricing_path: Path) -> None:
    (tmp_path / "pricing.json").write_text(pricing_path.read_text())


def _rx(tmp_path: Path) -> list[re.Pattern[str]]:
    return load(make_inputs(tmp_path / "rx")).discovery_rx


@pytest.mark.parametrize(
    ("trigger", "text", "expected"),
    [
        ("request", REQUEST, True),
        ("request", REQUEST + " Also the discovery we propounded.", False),
        ("request", REQUEST + " And any interrogatories served on us.", False),
        ("request", "Send me a fresh litigation status list.", False),  # names no columns: everything
        # The weekday list reads everything: the cron's text names no column.
        ("scheduled", "scheduled weekday litigation status run", False),
        # A scheduled run whose text root authored (2026-10-29) is read by its words.
        ("scheduled", REQUEST, True),
    ],
)
def test_court_only_is_a_request_naming_court_columns_and_no_discovery(tmp_path, trigger, text, expected):
    assert court_only(trigger, text, _rx(tmp_path)) is expected


def _run(tmp_path: Path, text: str) -> LitigationRun:
    seat = LitSeat({M1: matter_docs()})
    return LitigationRun(
        make_job(tmp_path / "job", request_text=text),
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
    r = _run(tmp_path, REQUEST)
    v = r.run()
    assert v.verdict == "delivered", v.reason
    st = manifest.load_prior(tmp_path / "state", M1)
    assert set(st["fields_read"]) == {vocab.GROUP_CASE, vocab.GROUP_DEFENDANTS}  # the next full list reads discovery
    assert "Discovery" not in load_workbook(r._out()).sheetnames


def _discovery_divergence(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every matter's parity carries one unexplained discovery change, the
    shape that held a court-only list on 2026-10-23."""
    from jobs.litigation import parity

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
    v = _run(tmp_path, REQUEST).run()
    assert v.verdict == "delivered", v.reason


def test_a_full_list_still_holds_on_an_unexplained_discovery_change(tmp_path, monkeypatch):
    _discovery_divergence(monkeypatch)
    v = _run(tmp_path, "Send me a fresh litigation status list.").run()
    assert v.verdict != "delivered" and "parity_hold" in (v.reason or ""), v.reason


def test_a_court_only_list_does_not_read_the_discovery_screens(tmp_path):
    """The Discovery Details screens failing for every matter fails a full list
    (the API is down); a court-only list never reads them, so it delivers."""
    for text, verdict in ((REQUEST, "delivered"), ("Send me a fresh litigation status list.", "failed")):
        (tmp_path / verdict).mkdir()
        (tmp_path / verdict / "pricing.json").write_text((tmp_path / "pricing.json").read_text())
        r = _run(tmp_path / verdict, text)
        r.seat.layout_errors[M1] = OSError("layouts down")
        v = r.run()
        assert v.verdict == verdict, v.reason
        assert verdict == "delivered" or "Discovery Details" in (v.reason or "")


def test_a_full_request_still_reads_discovery_and_shows_its_tab(tmp_path):
    r = _run(tmp_path, "Send me a fresh litigation status list.")
    v = r.run()
    assert v.verdict == "delivered", v.reason
    assert set(manifest.load_prior(tmp_path / "state", M1)["fields_read"]) == set(vocab.GROUPS)
    assert "Discovery" in load_workbook(r._out()).sheetnames


def test_a_discovery_paper_a_court_only_list_skipped_is_read_by_the_next_full_list(tmp_path):
    """2026-10-27 review, MC-1: the court-only list committed the matter's whole
    file list to the manifest, so a discovery paper that arrived before it was
    no longer new to the next list and was never read for discovery."""
    from jobs.litigation import inventory
    from jobs_testkit import make_pdf

    assert _run(tmp_path, "Send me a fresh litigation status list.").run().verdict == "delivered"
    state = tmp_path / "state"
    rfp = (
        "f-d1",
        "Request for Production Delta.pdf",
        make_pdf(["REQUEST FOR PRODUCTION, SET ONE"]),
        "2026-10-01T10:00:00",
    )
    r = LitigationRun(
        make_job(tmp_path / "job2", request_text=REQUEST),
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
