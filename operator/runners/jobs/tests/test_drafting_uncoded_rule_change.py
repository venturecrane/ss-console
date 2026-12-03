"""A change to a filed production set and a firm rule no code applies yet
(``rules_uncoded``, ``revise/index_cites.py`` ``uncoded`` and ``index_kept``).

2026-12-02: two changes to a production-response set stopped ``rule_uncoded``
before spend, although neither change touched an exhibit and the filed set
already carried its index of exhibits as a paired file. A change to a
production document whose index file is paired with it is not stopped; one
with no paired index stops as a first draft does (the first draft's own stop:
``test_drafting_uncoded_rule_stop.py``); and a change that writes any sentence
touching an exhibit reference stops before anything is filed.

Driven through the real ``ReviseSetRun`` with the firm-rules stage stood in
(``test_drafting_revise_book``). Every name, number and sentence is invented.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import test_drafting_revise_book as book
import yaml
from test_drafting_revise_book import ANS, _index_file, _prod, _swap, stage  # noqa: F401 - stage is a fixture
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


#: A change that only rewords response 2's answer: its citing sentence is kept as filed.
REWORD = _swap(
    "found at Exhibits A and B.", "found at Exhibits A and B. Responding party has made a diligent search.", "2"
)


def test_a_change_to_a_production_set_whose_index_is_paired_is_not_stopped(world, stage, listed) -> None:
    """A change that rewords an answer and keeps its citing sentence as filed
    goes back. FALSIFIER: count the paired document among the stopped ones
    (the 12-02 stops), or read the unchanged citing sentence, and it ends
    ``rule_uncoded`` with nothing filed."""
    seat = _seat(index_file=True)
    stage.plans["requests_for_production"] = REWORD
    v, _c, jd = book._run(world, seat)
    assert v.outcome == "delivered", v.reason
    assert "file-rfp" in seat.sent
    assert "Documents can be found at Exhibits A and B. Responding party has made a diligent search." in text_of(
        seat.files["file-rfp"][-1]
    )
    assert not (jd / "smd-needs.json").is_file()


def test_the_same_change_with_no_paired_index_stops_before_spend(world, stage, listed) -> None:
    seat = _seat(index_file=False)
    stage.plans["requests_for_production"] = REWORD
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
    stage.plans["requests_for_production"] = REWORD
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


#: (old words, new words, response): every change writes a sentence touching an
#: exhibit reference. r33's three rounds of forms that filed past a citation
#: reader, then the third round's prose joiners, misspellings and wordings.
WRITES = [
    ("found at Exhibit A.", "found at Exhibit C.", "1"),
    ("found at Exhibit A.", "found at Exhibits A-C.", "1"),
    ("found at Exhibit A.", "found at exhibit C.", "1"),
    ("found at Exhibit A.", "found at Exhibit 3.", "1"),
    ("found at Exhibit A.", "found at EXHIBIT C.", "1"),
    ("found at Exhibit A.", "found at Exhibits A through C.", "1"),
    ("found at Exhibit A.", "found at Exhibit [letter].", "1"),
    ("found at Exhibit A.", "found at Exhibit **C**.", "1"),
    ("found at Exhibit A.", "found at Exhibits A and/or C.", "1"),
    ("found at Exhibit A.", "found at Exhibit No. 3.", "1"),
    ("found at Exhibit A.", "found at Exh. C.", "1"),
    ("found at Exhibit A.", "found at Exhibit Twelve.", "1"),
    ("found at Exhibit A.", "found at Exhibits A as well as C.", "1"),
    ("found at Exhibit A.", "found at Exhibt C.", "1"),
    ("found at Exhibit A.", "found at the exhibit attached as C.", "1"),
    ("found at Exhibit A.", "found at Exhibit B.", "1"),
    ("answers item 3.", "answers item 3; see C.", "3"),
    ("answers item 3.", "answers item 3 and her ex-husband's records.", "3"),
]


def _stopped(v, seat: SetSeat, jd: Path) -> None:
    assert v.outcome == "failed" and v.reason.startswith("rule_uncoded:"), v.reason
    assert "touches its exhibit references" in v.reason and v.reason.endswith("nothing was filed"), v.reason
    assert seat.sent == []
    assert json.loads((jd / "smd-needs.json").read_text())["code"] == "rule_uncoded"


@pytest.mark.parametrize("old, new, n", WRITES, ids=[w[1] for w in WRITES])
def test_a_change_writing_an_exhibit_reference_files_nothing(world, stage, listed, old, new, n) -> None:
    """FALSIFIER: drop the check before filing and each goes back with an
    exhibit reference code never compared with the index."""
    seat = _seat(index_file=True)
    stage.plans["requests_for_production"] = _swap(old, new, n)
    v, _c, jd = book._run(world, seat)
    _stopped(v, seat, jd)
    assert f"response {n} (" in v.reason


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


# ---- the sentence check itself ------------------------------------------------------------------
#: (a sentence the change wrote, what stops it or "").
SENTENCES = [
    ("Documents can be found at Exhibit C", "an exhibit word"),
    ("Documents can be found at Exhibt C", "an exhibit word"),
    ("Documents are at the exhibit attached as C", "an exhibit word"),
    ("Responding party lists her ex-husband", "an exhibit word"),
    ("EXHIBITS follow", "an exhibit word"),
    ("Documents can be found at C", "a stand-alone capital letter"),
    ("Responding party produces AB and the rest", "a stand-alone capital letter"),
    ("Responding party has made a diligent search", ""),
    ("I have no documents", ""),
    ("Responding party and I searched every file", ""),
    ("A diligent search was made", ""),
    ("Responding party contacted UCLA Medical", ""),
]


@pytest.mark.parametrize("sentence, why", SENTENCES, ids=[s for s, _w in SENTENCES])
def test_each_guard_reads_a_written_sentence(sentence, why) -> None:
    """FALSIFIER, per guard: drop the exhibit-word guard and the first five
    file; drop the capital-letter guard and the next two file; drop the
    first-word or "I" exemption and the plain sentences stop."""
    from jobs.drafting.revise import index_cites

    assert index_cites.touches_exhibits(sentence) == why


def test_only_sentences_the_change_wrote_are_read() -> None:
    """FALSIFIER: read every sentence after the change and a kept citing
    sentence stops a change that did not touch it."""
    from jobs.drafting.revise import index_cites

    before = {"1": "Documents can be found at Exhibit A. Responding party answers."}
    kept = {"1": "Documents can be found at Exhibit A. Responding party answers in full."}
    wrote = {"1": "Documents can be found at Exhibit A; also at \\[C\\]."}
    assert index_cites.problems(before, kept) == []
    assert index_cites.problems(before, wrote) == [
        "response 1 (a stand-alone capital letter in a sentence the change wrote)"
    ]
    assert index_cites.problems({}, {"4": "Documents can be found at Exhibit A."})  # a new response: all new


@pytest.mark.parametrize("after, pairs", [(False, 1), (True, 0), (True, 2)])
def test_no_record_of_the_change_or_no_single_pair_stops(tmp_path, after, pairs) -> None:
    """FALSIFIER: skip a unit whose change or pairing code cannot read and it files unchecked."""
    from types import SimpleNamespace

    from jobs.drafting.revise import index_cites

    (tmp_path / "00").mkdir()
    (tmp_path / "00" / "base.md").write_text("x", encoding="utf-8")
    if after:
        (tmp_path / "00" / index_cites.AFTER).write_text("x", encoding="utf-8")
    bases = [{}] + [{"index": True, "paired": 0}] * pairs
    run = SimpleNamespace(
        units=bases, _udir=lambda k: tmp_path / f"{k:02d}", _ujson=lambda j, _n: bases[j], _hint=lambda k: None
    )
    assert index_cites._cite_problems(run, 0) == [
        "code could not read the change (no record of it, or no single paired index file)"
    ]
