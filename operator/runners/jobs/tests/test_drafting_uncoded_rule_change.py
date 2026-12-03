"""A change to a filed production set and a firm rule no code applies yet
(``rules_uncoded``, ``revise/index_cites.py`` ``uncoded`` and ``index_kept``).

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


#: (the new words of response 1, what the stop names). r33's review: the four
#: forms ``index_fix.letters`` misses filed past the first version of the check.
NOT_ACCEPTED = "(not an accepted citation)"
UNLISTED = [
    ("found at Exhibit C.", "Exhibit C (not in the index)"),
    ("found at Exhibits A-C.", "Exhibit C (not in the index)"),
    ("found at exhibit C.", "Exhibit C (not in the index)"),
    ("found at Exhibit 3.", NOT_ACCEPTED),
    ("found at EXHIBIT C.", "Exhibit C (not in the index)"),
    ("found at Exhibits A through C.", "Exhibit C (not in the index)"),
    ("found at Exhibit [letter].", NOT_ACCEPTED),
    # r33's second round: five more forms the listing reader let file.
    ("found at Exhibit **C**.", "Exhibit C (not in the index)"),
    ("found at Exhibits A and/or C.", NOT_ACCEPTED),
    ("found at Exhibit No. 3.", NOT_ACCEPTED),
    ("found at Exh. C.", "Exhibit C (not in the index)"),
    ("found at Exhibit Twelve.", NOT_ACCEPTED),
]


def _stopped(v, seat: SetSeat, jd: Path, names: str) -> None:
    assert v.outcome == "failed" and v.reason.startswith("rule_uncoded:"), v.reason
    assert names in v.reason and v.reason.endswith("nothing was filed"), v.reason
    assert seat.sent == []
    assert json.loads((jd / "smd-needs.json").read_text())["code"] == "rule_uncoded"


@pytest.mark.parametrize("new, names", UNLISTED, ids=[n for n, _ in UNLISTED])
def test_a_change_citing_an_exhibit_the_paired_index_lacks_files_nothing(world, stage, listed, new, names) -> None:
    """FALSIFIER: read citations with ``index_fix.letters`` (or drop the check)
    and the response goes back citing an exhibit no index line lists."""
    seat = _seat(index_file=True)
    stage.plans["requests_for_production"] = _swap("found at Exhibit A.", new, "1")
    v, _c, jd = book._run(world, seat)
    _stopped(v, seat, jd, names)


@pytest.mark.parametrize("new", ["found at Exhibits A-B.", "found at Ex. B.", "found at exhibit B."])
def test_every_listed_form_files(world, stage, listed, new) -> None:
    seat = _seat(index_file=True)
    stage.plans["requests_for_production"] = _swap("found at Exhibit A.", new, "1")
    v, _c, _jd = book._run(world, seat)
    assert v.outcome == "delivered", v.reason


def test_an_unlisted_exhibit_in_a_response_the_change_left_alone_still_stops(world, stage, listed) -> None:
    """The filed set must meet the rule, not only the changed lines. FALSIFIER:
    check only letters the change added and response 3's Exhibit D files."""
    answers = {**ANS, "3": "Documents can be found at Exhibit D."}
    seat = SetSeat({"file-rfp": (NAMES["rfp"], _prod(answers, None)), "file-idx": (IDX, _index_file())})
    stage.plans["requests_for_production"] = _swap("found at Exhibit A.", "found at Exhibit B.", "1")
    v, _c, jd = book._run(world, seat)
    _stopped(v, seat, jd, "Exhibit D (not in the index)")


def test_the_paired_index_file_decides_not_the_documents_own_index(world, stage, listed) -> None:
    """The production document's own index lists C, its paired file does not.
    FALSIFIER: check against the document's own index and Exhibit C files."""
    own = [*INDEX, "EXHIBIT C: SAMPLE IMAGES", "1. Images of Example Clinic (Request No. 3)"]
    seat = SetSeat({"file-rfp": (NAMES["rfp"], _prod(ANS, own)), "file-idx": (IDX, _index_file())})
    stage.plans["requests_for_production"] = _swap("found at Exhibit A.", "found at Exhibit C.", "1")
    v, _c, jd = book._run(world, seat)
    _stopped(v, seat, jd, "Exhibit C (not in the index)")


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


#: r33's scan probe (2026-12-02), each with what it reads: (text, letters, stops).
SCAN = [
    ("Exhibits A-C.", {"A", "B", "C"}, False),
    ("exhibit c", set(), True),
    ("EXHIBIT C", {"C"}, False),
    ("Exhibit **C**", {"C"}, False),
    ("**Exhibit C**", {"C"}, False),
    ("Exhibit *C*", {"C"}, False),
    ("Exhibit _C_", {"C"}, False),
    ("Exhibit 3", set(), True),
    ("Ex. C", {"C"}, False),
    ("Exhibit Twelve", set(), True),
    ("Exhibit eleven", set(), True),
    ("Exhibit No. 3", set(), True),
    ('Exhibit "C"', set(), True),
    ("Exhibit C-1", set(), True),
    ("Exhibits A and the records", set(), True),
    ("Exhibits A\u2013C", {"A", "B", "C"}, False),
    ("Exhibit A through Exhibit C", {"C"}, True),
    ("Exhibit\nC", {"C"}, False),
    ("Exhibits A, B, C, D", {"A", "B", "C", "D"}, False),
    ("Exhibits A\u2013AB", set(), True),
    ("Exhibit Ab", set(), True),
    ("Exhibit A.1", set(), True),
    ("exhibit thereto", set(), False),
    ("Plaintiff's Exhibit 1 at deposition", set(), True),
    ("Exhibits:C", set(), True),
    ("Exhibit [C]", set(), True),
    ("Exhibit #3", set(), True),
    ("Exhibit C, D", {"C", "D"}, False),
    ("Exhibits A, B, and C", {"A", "B", "C"}, False),
    ("Exhibit C)", {"C"}, False),
    ("(Exhibit C)", {"C"}, False),
    ("Exhibit-C", set(), True),
    ("ExhibitC", set(), True),
    ("Exh. C", {"C"}, False),
    ("Exhs. C", {"C"}, False),
    ("Exhibit C & D", set(), True),
    ("Exhibits A and/or C", set(), True),
    ("Exhibits A\u2013C, E", {"A", "B", "C", "E"}, False),
    ("Exhibit (C)", set(), True),
    ("Exhibit `C`", {"C"}, False),
    ("Exhibits A thru C", set(), True),
    ("Exhibit \\[C\\]", set(), True),
    ("Exhibits A\u2013C and E", {"A", "B", "C", "E"}, False),
    ("Exhibits C-A", set(), True),
    ("Exhibit ___", set(), True),
    ("an ex parte motion; the exhibit list; Exhibits attached hereto", set(), False),
    ("her ex-husband", set(), True),
]


@pytest.mark.parametrize("text, letters, stops", SCAN, ids=[repr(t) for t, _l, _s in SCAN])
def test_the_scan_reads_only_the_one_accepted_form(text, letters, stops) -> None:
    from jobs.drafting.revise import index_cites

    got, bad = index_cites.scan(text)
    assert (got, bool(bad)) == (letters, stops), (got, bad)


CUES = ["Exhibit", "Exhibits", "exhibit", "EXHIBIT", "Ex.", "Exs.", "Exh.", "Exhs.", "ex"]
TAILS = [" 3", " No. 3", " Twelve", " c", " (C)", " A and/or B", ":A", " A.1", " A & B", " A thru B", " A-",
         " A to B", " A\u2014B", " A/B", " AAA", " Ab", " [A]", " #1", "-A", " A-1", " A, or the"]  # fmt: skip


@pytest.mark.parametrize("cue", CUES)
@pytest.mark.parametrize("tail", TAILS)
def test_any_occurrence_outside_the_grammar_stops(cue, tail) -> None:
    """FALSIFIER: pass over an occurrence the grammar does not read (rather
    than name it) and every one of these files as if it cited nothing wrong."""
    from jobs.drafting.revise import index_cites

    assert index_cites.problems([f"Documents can be found at {cue}{tail} here."], {"A", "B"}), (cue, tail)
