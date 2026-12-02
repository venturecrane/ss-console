"""A change to a delivered response's exhibits (owner, 2026-12-02): "add the
exhibits", "take that one out", "put that one in", each rebuilt, checked and
indexed as a first build, the document named resolved by code or a stop.

The delivered job is the PR 1 kit's matter after ``exhibit_stage.stage``; the
response is the kit's production response (Exhibits A, B and D cited). Every
name and number is invented.
"""

from __future__ import annotations


import pytest

import exhibits_build_kit as K
from jobs.drafting import exhibit_change as C, exhibit_plan as xp, exhibit_stage as S, exhibits as X
from test_drafting_exhibits_stage import Doorway, _proven, _stage

__all__ = ["_proven"]  # the fixture, used by name
RESPONSE = K.PRODUCTION + K.CLOSE


@pytest.fixture
def delivered(tmp_path):
    m, _run, rec = _stage(tmp_path, Doorway(looks={("4", 2): "none"}))
    assert rec is not None and rec["hold"] is None
    return m


def _docs(m: K.Matter) -> dict[str, list[str]]:
    rec = S.built_record(m.data)
    return {b["letter"]: [d["id"] for d in b["documents"]] for b in rec["built"]}


def _change(m: K.Matter, action: str, words: str | None = None):
    return C.change(m.data, K.firm(), C.Ask(action, words), K.PLAN, RESPONSE)


def test_take_one_out_rebuilds_the_exhibit_and_its_index_line(delivered):
    md, rows = _change(delivered, "remove", "Desert Imaging report")
    assert _docs(delivered)["A"] == ["1", "5"]
    assert [p.name for _role, p in rows] == ["Exhibit A.pdf", "Exhibit B.pdf", "Exhibit D.pdf"]
    assert all(role == "exhibit" for role, _p in rows)
    assert "Desert Imaging report" not in md and "Valley Ortho records.pdf" in md
    assert X.check(delivered.data, S.built_record(delivered.data)["built"]) is None
    assert S.reply(delivered.data)["left_out"].get("removed") == 2


def test_the_reply_s_own_words_name_a_document_by_place(delivered):
    _change(delivered, "remove", "please take out the second document listed for Exhibit A")
    assert _docs(delivered)["A"] == ["1", "5"]


def test_put_one_in_restores_a_whole_document_code_left_out(delivered):
    """Another person's chart (file 2), left out whole: the attorney puts it in."""
    assert "2" not in _docs(delivered)["A"]
    md, _rows = _change(delivered, "add", "Inpatient chart")
    a = next(b for b in S.built_record(delivered.data)["built"] if b["letter"] == "A")
    assert [d["id"] for d in a["documents"]] == ["1", "2", "3", "5"]
    assert next(d for d in a["documents"] if d["id"] == "2")["pages"] == [1, 2, 3, 4, 5]
    assert "Inpatient chart.pdf" in md


def test_a_second_change_keeps_the_first(delivered):
    _change(delivered, "remove", "Desert Imaging report.pdf")
    _change(delivered, "add", "Exhibit A, document 2")
    assert _docs(delivered)["A"] == ["1", "2", "5"]


@pytest.mark.parametrize(
    "words, code",
    [("Valley Ortho", "exhibit_ambiguous"), ("the MRI films", "exhibit_unnamed"),
     ("the ninth document listed for Exhibit A", "exhibit_unnamed")],
)  # fmt: skip
def test_words_naming_no_entry_or_several_stop_and_change_nothing(delivered, words, code):
    before = (delivered.data / X.PAGE_MAP).read_bytes()
    with pytest.raises(C.Stopped) as e:
        _change(delivered, "remove", words)
    assert e.value.code == code
    assert (delivered.data / X.PAGE_MAP).read_bytes() == before and not (delivered.data / C.OVERRIDES).exists()


def test_emptying_an_exhibit_the_response_names_stops_and_puts_everything_back(delivered):
    before = {n: (delivered.data / n).read_bytes() for n in (X.PAGE_MAP, X.BUILT)}
    with pytest.raises(C.Stopped) as e:
        _change(delivered, "remove", "Incident report")
    assert e.value.code == "exhibit_cited_empty"
    assert {n: (delivered.data / n).read_bytes() for n in before} == before


def test_add_the_exhibits_to_a_response_delivered_without_them(delivered):
    """Held after the readings (the page map whole): rebuilt at $0, the index written."""
    S.hold(delivered.data, "an invented reason")
    assert S.held(delivered.data) and not (delivered.data / xp.FILE).exists()
    md, rows = _change(delivered, "add_all")
    assert [p.name for _r, p in rows] == ["Exhibit A.pdf", "Exhibit B.pdf", "Exhibit D.pdf"]
    assert "INDEX OF EXHIBITS" in md.upper() and S.held(delivered.data) is None


def test_add_the_exhibits_when_the_pages_were_never_read_asks_for_the_paid_stage(tmp_path):
    facts = {**K.FACTS, "client_names": [K.CLIENT, "Second Client"]}
    m, _run, rec = _stage(tmp_path, Doorway(), facts=facts)  # held before any reading
    assert rec is None
    with pytest.raises(C.Stopped) as e:
        _change(m, "add_all")
    assert e.value.code == "exhibit_readings_needed"
    assert S.held(m.data)  # put back as it was


def test_a_response_that_names_no_exhibit_has_no_index_to_write(delivered):
    with pytest.raises(C.Stopped) as e:
        C.change(delivered.data, K.firm(), C.Ask("remove", "Desert Imaging report"), K.PLAN, K.OBJECTIONS + K.CLOSE)
    assert e.value.code == "exhibit_not_cited"


def test_words_match_whole_words_of_a_name_never_part_of_a_word(tmp_path, monkeypatch):
    """Review 2026-12-02: "ER records" is not part of "Banner Records.pdf".
    FALSIFIER: a bare substring match removed the only, wrong, hit."""
    listed = [{"id": "7", "name": "Banner Records.pdf", "letter": "A", "position": 1},
              {"id": "8", "name": "Desert ER records.pdf", "letter": "A", "position": 2}]  # fmt: skip
    monkeypatch.setattr(C, "entries", lambda data, indexed=True: listed[:1])
    with pytest.raises(C.Stopped) as e:
        C.resolve(tmp_path, "ER records")
    assert e.value.code == "exhibit_unnamed"
    monkeypatch.setattr(C, "entries", lambda data, indexed=True: listed)
    assert C.resolve(tmp_path, "ER records") == "8"


def test_the_ask_is_a_closed_list():
    with pytest.raises(ValueError):
        C.Ask("rename", "x")
    with pytest.raises(ValueError):
        C.Ask("remove")
    with pytest.raises(ValueError):
        C.Ask("add_all", "x")
