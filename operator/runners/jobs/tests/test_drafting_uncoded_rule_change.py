"""A change to a filed production set and a firm rule no code applies yet
(``rules_uncoded``, ``revise/set_run.py`` ``_uncoded`` and ``_index_kept``).

2026-12-02: two changes to a production-response set stopped ``rule_uncoded``
before spend, although neither change touched an exhibit and the filed set
already carried its index of exhibits as a paired file. A change to a
production document whose index file is paired with it is not stopped; one
with no paired index stops as a first draft does (the first draft's own stop:
``test_drafting_uncoded_rule_stop.py``); and a change that would cite an
exhibit its paired index does not list stops before anything is filed.

Driven through the real ``ReviseSetRun`` with the firm-rules stage stood in
(``test_drafting_revise_book``). Every name, number and sentence is invented.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import test_drafting_revise_book as book
import yaml
from test_drafting_revise_book import ANS, INDEX, _index_file, _prod, _swap, stage  # noqa: F401 - stage is a fixture
from test_drafting_revise_set import NAMES, SetSeat, text_of, world  # noqa: F401 - world is a fixture

ENTRY = {"rule_id": "wr-plain", "set_types": ["requests_for_production"]}
LISTED = {"rules_without_code": [{**ENTRY, "met_by": "index"}]}
IDX = "Index of Exhibits, Set One.docx"


def _list(monkeypatch, body: dict) -> None:
    """The firm file's list of rules with no code, added to the book inputs."""
    real = book._book_inputs

    def inputs(root: Path, stages: list[str]) -> Path:
        out = real(root, stages)
        cfg = out / "drafting-firm.yaml"
        data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
        cfg.write_text(yaml.safe_dump({**data, **body}, sort_keys=False), encoding="utf-8")
        return out

    monkeypatch.setattr(book, "_book_inputs", inputs)


@pytest.fixture
def listed(monkeypatch):
    _list(monkeypatch, LISTED)


def _seat(index_file: bool) -> SetSeat:
    files = {"file-rfp": (NAMES["rfp"], _prod(ANS, None))}
    if index_file:
        files["file-idx"] = (IDX, _index_file())
    return SetSeat(files)


def test_a_change_to_a_production_set_whose_index_is_paired_is_not_stopped(world, stage, listed) -> None:
    """FALSIFIER: count the paired document among the stopped ones and the
    change ends ``rule_uncoded`` before spend, nothing filed (the 12-02 stops)."""
    seat = _seat(index_file=True)
    stage.plans["requests_for_production"] = _swap("found at Exhibit A.", "found at Exhibit B.", "1")
    v, _c, jd = book._run(world, seat)
    assert v.outcome == "delivered", v.reason
    assert seat.sent == ["file-rfp", "file-idx"]
    assert "Documents can be found at Exhibit B." in text_of(seat.files["file-rfp"][-1])
    assert not (jd / "smd-needs.json").is_file()


def test_the_same_change_with_no_paired_index_stops_before_spend(world, stage, listed) -> None:
    seat = _seat(index_file=False)
    stage.plans["requests_for_production"] = _swap("found at Exhibit A.", "found at Exhibit B.", "1")
    v, client, jd = book._run(world, seat)
    assert v.outcome == "failed" and v.reason.startswith("rule_uncoded:"), v.reason
    assert v.reason.endswith("have no code yet; stopped before drafting")
    assert "wr-plain on requests_for_production" in v.reason
    assert client.calls == [] and stage.seen == [] and seat.sent == []
    assert json.loads((jd / "smd-needs.json").read_text())["code"] == "rule_uncoded"


def test_a_listed_rule_not_marked_met_by_index_still_stops_a_change_with_a_paired_index(
    world, stage, monkeypatch
) -> None:
    """FALSIFIER: excuse every listed rule on a paired production document and
    a rule no index can meet is left off the change, in silence."""
    _list(monkeypatch, {"rules_without_code": [ENTRY]})
    seat = _seat(index_file=True)
    stage.plans["requests_for_production"] = _swap("found at Exhibit A.", "found at Exhibit B.", "1")
    v, client, jd = book._run(world, seat)
    assert v.outcome == "failed" and v.reason.startswith("rule_uncoded:"), v.reason
    assert "wr-plain on requests_for_production" in v.reason
    assert client.calls == [] and stage.seen == [] and seat.sent == []
    assert (jd / "smd-needs.json").is_file()


@pytest.mark.parametrize("met_by, ok", [("index", True), ("exhibits", False), (None, False), (["index"], False)])
def test_met_by_takes_index_only(met_by, ok) -> None:
    from jobs.drafting import rules_uncoded

    assert (rules_uncoded.validate([{**ENTRY, "met_by": met_by}]) == []) is ok
    assert rules_uncoded.validate([ENTRY]) == []


def test_a_change_citing_an_exhibit_the_paired_index_lacks_files_nothing(world, stage, listed) -> None:
    """FALSIFIER: drop the check before filing and the production response
    goes back citing Exhibit C, which no index line lists."""
    seat = _seat(index_file=True)
    stage.plans["requests_for_production"] = _swap("found at Exhibit A.", "found at Exhibit C.", "1")
    v, _c, jd = book._run(world, seat)
    assert v.outcome == "failed" and v.reason.startswith("rule_uncoded:"), v.reason
    assert "Exhibit C is not in the index" in v.reason and "nothing was filed" in v.reason
    assert seat.sent == []
    assert json.loads((jd / "smd-needs.json").read_text())["code"] == "rule_uncoded"


def test_a_firm_with_no_list_files_the_change_as_today(world, stage) -> None:
    """No list: nothing stops, and a letter the index lacks is named in the
    notes and filed as today (``exhibit_unresolved``), never held."""
    seat = _seat(index_file=True)
    stage.plans["requests_for_production"] = _swap("found at Exhibit A.", "found at Exhibit C.", "1")
    v, _c, jd = book._run(world, seat)
    assert v.outcome == "delivered", v.reason
    assert "file-rfp" in seat.sent
    assert json.loads((jd / "data" / "rule-met-by-index.json").read_text()) == {}
    assert not (jd / "smd-needs.json").is_file()
