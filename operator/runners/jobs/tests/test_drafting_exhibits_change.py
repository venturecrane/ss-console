"""A change to a delivered response's exhibits (owner, 2026-12-02): "add the
exhibits", "take that one out", "put that one in", each rebuilt, checked and
indexed as a first build, the document named resolved by code or a stop.

The delivered job is the PR 1 kit's matter after ``exhibit_stage.stage``; the
response is the kit's production response (Exhibits A, B and D cited). Every
name and number is invented.
"""

from __future__ import annotations

import json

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
    assert S.built_record(delivered.data)["delivery"]["left_out"].get("removed") == 2


def test_the_reply_s_own_words_name_a_document_by_place(delivered):
    _change(delivered, "remove", "please take out the second document listed for Exhibit A")
    assert _docs(delivered)["A"] == ["1", "5"]


def test_put_one_in_restores_a_whole_document_code_left_out(delivered):
    """A request packet (file 8: a cover and an authorization), left out whole
    by code's narrow rules: the attorney puts it in, every page."""
    assert "E" not in _docs(delivered)
    _change(delivered, "add", "Wage request packet")
    e = next(b for b in S.built_record(delivered.data)["built"] if b["letter"] == "E")
    assert [(d["id"], d["pages"]) for d in e["documents"]] == [("8", [1, 2])]


def test_put_in_never_puts_in_another_persons_pages(delivered):
    """Review r32 (2026-12-02): "add" restored every page of a document, so the
    words naming another person's chart put a stranger's pages in the exhibit.
    Now it is a stop for SMD, nothing changed. FALSIFIER: the chart's five
    pages were built into Exhibit A."""
    before = {n: (delivered.data / n).read_bytes() for n in (X.PAGE_MAP, X.BUILT)}
    with pytest.raises(C.Stopped) as e:
        _change(delivered, "add", "Inpatient chart")
    assert e.value.code == "exhibit_hold"
    assert {n: (delivered.data / n).read_bytes() for n in before} == before and "2" not in _docs(delivered)["A"]


def test_a_second_change_keeps_the_first(delivered):
    _change(delivered, "remove", "Desert Imaging report.pdf")
    _change(delivered, "add", "Exhibit E, document 1")
    assert _docs(delivered)["A"] == ["1", "5"] and _docs(delivered)["E"] == ["8"]


def test_a_change_holds_a_joint_matter_as_a_first_build_does(delivered):
    """Review r32 (2026-12-02): a change rebuilt past the first build's holds.
    FALSIFIER: the rebuild ran on a matter with two clients."""
    facts = {**K.FACTS, "client_names": [K.CLIENT, "Second Example"]}
    (delivered.data / "facts.json").write_text(json.dumps(facts))  # where the job keeps them (DraftingRun.data)
    before = (delivered.data / X.BUILT).read_bytes()
    with pytest.raises(C.Stopped) as e:
        _change(delivered, "remove", "Desert Imaging report")
    assert e.value.code == "exhibit_hold" and "more than one client" in str(e.value)
    assert (delivered.data / X.BUILT).read_bytes() == before


def test_add_all_holds_an_exhibit_that_lost_most_of_its_client_pages(tmp_path):
    """The first build held: three of five pages of a client chart were another
    person's. "Add the exhibits" puts the plan back and stops at the same hold.
    FALSIFIER: the rebuild filed the two pages left as Exhibit A."""
    from test_drafting_exhibits_stage import _chart

    pages = [K.record(1), K.record(2), K.unidentified_statement(), K.unidentified_statement(),
             K.unidentified_statement()]  # fmt: skip
    m, _run, rec = _chart(tmp_path, pages, Doorway(looks={("1", n): "other" for n in (3, 4, 5)}))
    assert rec is None and "would lose 3 of the 5" in str(S.held(m.data))
    with pytest.raises(C.Stopped) as e:
        C.change(m.data, K.firm(), C.Ask("add_all"), K.PLAN, RESPONSE)
    assert e.value.code == "exhibit_hold" and "would lose 3 of the 5" in str(e.value)
    assert S.held(m.data)  # put back as it was


def test_a_firm_that_files_its_index_alone_gets_it_alone_after_a_change(delivered, tmp_path):
    """Review r32 (2026-12-02): a change wrote the index into the response
    whatever the firm's placement. FALSIFIER: the response came back with an
    INDEX OF EXHIBITS in it and no stand-alone index to re-file."""
    firm = K.firm_data(response_scope={"exhibits": {**K.TABLE, "build": True, xp.ALONE: True}})
    assert xp.index_alone(firm)
    unit = tmp_path / "unit"
    unit.mkdir()
    md, rows = C.change(delivered.data, firm, C.Ask("remove", "Desert Imaging report"), K.PLAN, RESPONSE, unit)
    assert "INDEX OF EXHIBITS" not in md.upper()
    assert rows[-1] == ("exhibit_index", unit / C.xi.ALONE_MD) and (unit / C.xi.ALONE_MD).is_file()
    assert "Desert Imaging report" not in (unit / C.xi.ALONE_MD).read_text()


def test_a_change_that_fails_midway_puts_everything_back(delivered, monkeypatch):
    """Review r32 (2026-12-02): only a stop put the state back, so an error in
    the build left a half-changed page map and overrides the next change read.
    FALSIFIER: after the error the page map and overrides were the changed ones."""
    before = {n: (delivered.data / n).read_bytes() for n in (X.PAGE_MAP, X.BUILT)}

    def broken(*_a, **_k):
        raise OSError("invented disk error")

    monkeypatch.setattr(X, "build", broken)
    with pytest.raises(OSError):
        _change(delivered, "remove", "Desert Imaging report")
    assert {n: (delivered.data / n).read_bytes() for n in before} == before
    assert not (delivered.data / C.OVERRIDES).exists()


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
