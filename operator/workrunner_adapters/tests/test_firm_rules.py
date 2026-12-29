"""The firm's rules for one kind: wording and layout, the ones whose reach covers the kind, numbered once."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from workrunner_adapters import chron_layout, firm_rules, handover_job, working_notes
from workrunner_adapters.seat_calls import RealSeat

WORDING = {
    "schema_version": 1,
    "rules": [
        {
            "rule_id": "w1",
            "text": "Never cite the medical records.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
        },
        {"rule_id": "w2", "text": "Say plaintiff, not claimant.", "wording": ["x"], "doc_kinds": ["memo"]},
        {
            "rule_id": "w3",
            "text": "Sign as the partner.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
            "attorney": "A. Partner",
        },
    ],
}
LAYOUT = {
    "schema_version": 2,
    "rules": [
        {"rule_id": "l1", "doc_classes": [], "compiled": [{"text": "Use 12 point type."}], "prose": []},
        {"rule_id": "l2", "doc_classes": ["mediation_brief"], "compiled": [{"text": "Double space."}], "prose": []},
        {
            "rule_id": "l3",
            "doc_classes": ["discovery_response"],
            "compiled": [],
            "prose": [{"text": "Bold each heading.", "reason": "r"}],
        },
    ],
}


def test_only_the_rules_that_reach_the_kind_numbered_with_their_type_and_own_text() -> None:
    text, count = firm_rules.compose("discovery_response", json.dumps(WORDING).encode(), json.dumps(LAYOUT).encode())
    assert count == 3
    assert text.splitlines()[2:] == [
        "1. [wording] Never cite the medical records.",
        "2. [layout] Use 12 point type.",
        "3. [layout] Bold each heading.",
        "",
        "LEFT OUT of the firm's rules for this kind of document: 1 recorded for one attorney only, and whose document this "
        "is could not be told.",
    ]


def test_no_store_says_so_plainly() -> None:
    assert firm_rules.compose("discovery_response", b"", b"") == (firm_rules.NONE_RECORDED + "\n", 0)


# Whose rules a document follows: the firm's, and the requesting attorney's (2026-12-09). Almost every rule a
# real firm recorded was one attorney's, and rules.txt carried none of them. Names invented.
SCOPED = {
    "schema_version": 1,
    "rules": [
        {
            "rule_id": "w1",
            "text": "Firm-wide: number every page.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
        },
        {
            "rule_id": "w2",
            "text": "Mine: underline each heading.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
            "attorney": "Pat  Asker",
        },
        {
            "rule_id": "w3",
            "text": "Another's: sign as the partner.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
            "attorney": "Lee Other",
        },
        {
            "rule_id": "w4",
            "text": "For opposing counsel: no first names.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
            "reader": "opposing_counsel",
        },
        {
            "rule_id": "w5",
            "text": "For the client: plain words.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
            "reader": "client",
        },
    ],
}
ROSTER = {
    "schema_version": 1,
    "attorneys": [
        {"name": "Pat Asker", "emails": ["pat@firm.example"]},
        {"name": "Lee Other", "emails": ["lee@firm.example"]},
    ],
}


def _lines(attorney: str | None, reader: str | None = None) -> list[str]:
    text, _count = firm_rules.compose("discovery_response", json.dumps(SCOPED).encode(), b"", attorney, reader)
    return text.splitlines()[2:]


def test_the_requesting_attorneys_own_rule_is_included_beside_the_firm_wide_ones() -> None:
    lines = _lines("pat asker")
    assert "1. [wording] Firm-wide: number every page." in lines
    assert "2. [wording] Mine: underline each heading. (Pat Asker's own)" in lines


def test_every_rule_says_when_it_was_stated() -> None:
    """So the lead can weigh two rules that disagree: the attorney's own beats everyone's, else the later-stated."""
    dated = {"rules": [{**r, "stated_on": "March 3, 2026"} for r in SCOPED["rules"][:2]]}
    assert "one marked as the attorney's own beats one for everyone; otherwise the one stated later" in firm_rules.HEAD
    text, _count = firm_rules.compose("discovery_response", json.dumps(dated).encode(), b"", "Pat Asker", None)
    lines = text.splitlines()[2:]
    assert "1. [wording] Firm-wide: number every page. (stated March 3, 2026)" in lines
    assert "2. [wording] Mine: underline each heading. (Pat Asker's own, stated March 3, 2026)" in lines


def test_the_rules_are_listed_in_the_order_they_were_stated() -> None:
    """FALSIFIER: a layout rule from March, listed after the wording, read as the later of two that disagree."""
    new, old = "Open with the liability section.", "Put the total first."
    wording = [
        {"rule_id": "aaaaaaaa", "text": new, "doc_kinds": ["memo"], "at": "2026-12-27T17:00:00.000Z"},
        {"rule_id": "bbbbbbbb", "text": old, "doc_kinds": ["memo"], "at": "2026-03-02T17:00:00.000Z"},
    ]
    layout = [{"rule_id": "bbbbbbbb", "doc_classes": ["memo"], "prose": [{"text": old}]}]
    raw = json.dumps({"rules": wording}).encode(), json.dumps({"rules": layout}).encode()
    text, count = firm_rules.compose("memo", *raw)
    assert count == 3 and text.rindex(old) < text.index(new)


def test_a_rule_scoped_to_another_attorney_is_never_included() -> None:
    assert not any("Another's" in line for line in _lines("Pat Asker"))
    assert not any("Mine" in line or "Another's" in line for line in _lines(None))


def test_firm_wide_rules_stay_included_and_a_reader_rule_only_for_the_kinds_reader() -> None:
    lines = _lines("Pat Asker", "opposing_counsel")
    assert lines[0] == "1. [wording] Firm-wide: number every page."
    assert any("no first names" in line for line in lines)
    assert not any("plain words" in line for line in lines)
    assert any("number every page" in line for line in _lines(None))


def test_the_requester_is_the_roster_attorney_with_that_email_else_nobody() -> None:
    roster = json.dumps(ROSTER).encode()
    assert firm_rules.attorney_of(roster, " PAT@firm.example ") == "Pat Asker"
    assert firm_rules.attorney_of(roster, "someone@else.example") is None
    assert firm_rules.attorney_of(b"", "pat@firm.example") is None  # no roster installed: firm-wide rules only
    assert firm_rules.attorney_of(b"{not json", "pat@firm.example") is None  # unreadable: never a guess


def test_the_seat_reads_the_roster_and_writes_the_requesters_rules(monkeypatch: object, tmp_path: object) -> None:
    from pathlib import Path

    from workrunner_adapters import seat_calls

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[3], log=lambda _line: None)
    files = {"wording.json": json.dumps(SCOPED).encode(), firm_rules.roster_path(): json.dumps(ROSTER).encode()}
    seat._read_file = lambda path: files.get(path) or files.get(Path(path).name)  # type: ignore[method-assign]
    dest = Path(str(tmp_path)) / "rules.txt"
    got = seat("rules", {"kind": "discovery_response", "dest": str(dest), "requester": "pat@firm.example"})
    text = dest.read_text(encoding="utf-8")
    assert got["ok"] and "Firm-wide: number every page." in text and "Mine: underline each heading." in text
    assert "Another's" not in text and "plain words" not in text


def test_a_discovery_response_is_written_for_opposing_counsel() -> None:
    pytest.importorskip("operator_connector_sdk.library.readers", reason="the registry is the jobs venv's")
    assert firm_rules.reader_of("discovery_response") == "opposing_counsel"


# -- the lead's rules: this kind's, then the other kinds', and never a silent miss ------------------------------

CAPTION = {"rule_id": "w9", "text": "Two blank lines above the court. Bold the title.", "wording": ["x"],
           "doc_kinds": ["mediation_brief"], "attorney": "Pat Asker"}  # fmt: skip
HIS = {"rule_id": "w8", "text": "Another's own caption.", "wording": ["x"], "doc_kinds": ["mediation_brief"],
       "attorney": "Lee Other"}  # fmt: skip
MANY = {"rule_id": "l9", "doc_classes": ["mediation_brief"], "prose": [{"text": "Cite the code."}],
        "compiled": [{"text": "Single space the caption."}, {"text": "One blank line after it."}]}  # fmt: skip
#: A layout rule names no attorney; the wording rule of the same id says it is another attorney's.
HIS_LAYOUT = {"rule_id": "w8", "doc_classes": [], "compiled": [{"text": "Another's spacing."}], "prose": []}
MINE = {"rule_id": "w1", "text": "Number every page.", "wording": ["x"], "doc_kinds": ["discovery_response"]}


def _store(*rules: dict[str, object]) -> bytes:
    return json.dumps({"rules": list(rules)}).encode()


def _lead(kind: str, wording: bytes | None, layout: bytes | None, reader: str | None = None):  # type: ignore[no-untyped-def]
    return firm_rules.for_lead(kind, {"wording": wording, "layout": layout}, "pat asker", reader)


def test_a_rule_recorded_for_one_pleading_reaches_another_under_the_second_heading() -> None:
    """FALSIFIER: give the kind's own rules alone and the attorney's caption rule is never seen on his responses."""
    text, told = _lead("discovery_response", _store(MINE, CAPTION, HIS), _store(MANY, HIS_LAYOUT))
    first, second = text.split(firm_rules.OTHER_KINDS)
    assert first.splitlines()[2:3] == ["1. [wording] Number every page."]
    assert second.split("\n") == [
        "", "", "2. [wording] (recorded for mediation_brief) Two blank lines above the court. Bold the title. (Pat Asker's own)",
        "3. [layout] (recorded for mediation_brief)", "   3a. Single space the caption.",
        "   3b. One blank line after it.", "   3c. Cite the code.", "",
    ]  # fmt: skip
    assert "Another's" not in text  # neither part, nor by the layout store that names nobody
    assert told == {"rules": 1, "recorded": ["mediation_brief"], "hidden": 1, "unread": []}
    assert firm_rules.said("discovery_response", {"ok": True, **told}) == []


def test_a_rule_kept_as_said_is_given_for_every_kind_with_the_words_for_which_documents() -> None:
    """FALSIFIER: listed as recorded for another kind, under a name no document has."""
    said = {**MINE, "rule_id": "s1", "doc_kinds": ["as_said"], "scope": "salvage claims"}
    laid = {"rule_id": "s1", "doc_classes": ["as_said"], "compiled": [], "prose": [{"text": "Number the pages."}]}
    for kind in ("memo", "a_kind_nobody_named"):
        text, told = _lead(kind, _store(said, {**said, "rule_id": "s2", "attorney": HIS["attorney"]}), _store(laid))
        assert told["rules"] == 2 and text.count("said for: salvage claims; only those documents") == 2, text
        assert "as_said" not in text and firm_rules.OTHER_KINDS not in text


def test_a_rule_for_a_reader_the_kind_is_not_written_for_stays_out_of_both_parts() -> None:
    scoped = [{**CAPTION, "reader": "client"}, {**MINE, "reader": "client"}]
    text, told = _lead("discovery_response", _store(*scoped), None, "opposing_counsel")
    assert "blank lines" not in text and "every page" not in text and told["hidden"] == 1
    assert "blank lines" in _lead("discovery_response", _store(*scoped), None, "client")[0]


def test_a_kind_with_no_rules_says_so_by_name_and_lists_the_kinds_that_have_some() -> None:
    text, told = _lead("memo", _store(MINE, CAPTION), _store(MANY))
    assert text.startswith("No rule is recorded for this kind of document (memo).")
    assert firm_rules.said("memo", {"ok": True, **told}) == [
        "NO RULES recorded for memo; recorded: discovery_response, mediation_brief"
    ]
    told = _lead("mediation_brief", _store(HIS), None)[1]
    assert firm_rules.said("mediation_brief", {"ok": True, **told}) == [
        "NO RULES recorded for mediation_brief; recorded: none; 1 recorded for another attorney or another reader"
    ]
    assert firm_rules.said("memo", {"ok": True, **_lead("memo", None, None)[1]}) == [
        "NO RULES recorded for memo; recorded: none"  # no store on the seat: nothing recorded, and said
    ]


@pytest.mark.parametrize(
    "broken", [b"", b"{not json", b"[]", b'{"rules": {}}', b'{"rules": [{"rule_id": "x"}]}', b"\xff\xfe"]
)
def test_a_store_that_cannot_be_read_never_reads_as_none_recorded(broken: bytes) -> None:
    """FALSIFIER: read a broken store as an empty one and the lead is told the firm has no rules."""
    text, told = _lead("memo", _store(MINE), broken)
    assert "COULD BE READ (layout): ask again" in text and "No rule is recorded" not in text
    assert "Number every page." in text and "OWNER UNKNOWN" not in text  # what was read is still given
    assert firm_rules.said("memo", {"ok": True, **told}) == ["THE RULES COULD NOT BE READ (layout): ask again"]
    assert firm_rules.said("memo", {"ok": False, "error": "x"}) == ["THE RULES COULD NOT BE READ: ask again"]


def test_the_other_routes_rules_keep_their_content_with_each_stored_clause_on_its_own_line() -> None:
    text, count = firm_rules.compose("mediation_brief", _store(CAPTION, MINE), _store(MANY), "Pat Asker")
    assert (
        count == 2
        and text
        == firm_rules.HEAD
        + (
            "1. [wording] Two blank lines above the court. Bold the title. (Pat Asker's own)\n"  # one text, whole, as he wrote it
            "2. [layout]\n   2a. Single space the caption.\n   2b. One blank line after it.\n   2c. Cite the code.\n"
        )
    )


# -- whose a layout rule is: the wording rule of the same id says ------------------------------------------------

#: One attorney's rule for the kind, in both stores, as the applier writes one that has a layout half.
HIS_BOTH = ({**HIS, "rule_id": "b1", "doc_kinds": ["memo"]},
            {"rule_id": "b1", "doc_classes": ["memo"], "compiled": [{"text": "Another's spacing."}], "prose": []})  # fmt: skip
TO_CLIENT = ({"rule_id": "b2", "text": "Plain words.", "wording": ["x"], "doc_kinds": ["memo"], "reader": "client"},
             {"rule_id": "b2", "doc_classes": ["memo"], "compiled": [{"text": "Client spacing."}], "prose": []})  # fmt: skip
FIRMS = {"rule_id": "b3", "doc_classes": ["memo"], "compiled": [{"text": "The firm's spacing."}], "prose": []}


def test_every_route_hides_both_halves_of_another_attorneys_rule_and_of_one_for_another_reader() -> None:
    """FALSIFIER: judge the layout half by its own record, which names nobody, and the drafter follows it."""
    wording = _store(HIS_BOTH[0], TO_CLIENT[0])
    layout = _store(HIS_BOTH[1], TO_CLIENT[1], FIRMS)
    for who in ("Pat Asker", None):  # the recipe's attorney, and the claim's rules, asked for nobody
        text, count = firm_rules.compose("memo", wording, layout, who, "internal")
        left = "" if who else (
            "\nLEFT OUT of the firm's rules for this kind of document: 1 recorded for one attorney only, and whose "
            "document this is could not be told; 1 recorded for another reader.\n"
        )  # fmt: skip
        assert (text, count) == (firm_rules.HEAD + "1. [layout] The firm's spacing.\n" + left, 1)
    text, told = firm_rules.for_lead("memo", {"wording": wording, "layout": layout}, "Pat Asker", "internal")
    assert "Another's" not in text and "lient" not in text.replace(firm_rules.HEAD, "") and told["hidden"] == 2
    theirs = firm_rules.compose("memo", wording, layout, "Lee Other", "client")[0]
    assert "Another's spacing." in theirs and "Client spacing." in theirs  # his own draft, for that reader


@pytest.mark.parametrize(
    "wording",
    [b"{not json", b"", json.dumps({"rules": [MINE, {"rule_id": "b1", "attorney": "Lee Other"}]}).encode()],
    ids=["broken", "empty", "one record malformed"],
)
def test_a_layout_rule_nobody_can_say_whose_is_never_one_to_follow(wording: bytes) -> None:
    """FALSIFIER: take a missing owner as the firm's and another attorney's rule is printed under "Follow every one"."""
    layout = _store(HIS_BOTH[1], FIRMS, MANY)
    lead, told = firm_rules.for_lead("memo", {"wording": wording, "layout": layout}, "Pat Asker", None)
    recipe, count = firm_rules.compose("memo", wording, layout, "Pat Asker")
    assert told["rules"] == count == 0 and told["unread"] == ["wording"]
    for text in (lead, recipe):
        before, after = text.split(firm_rules.OWNER_UNKNOWN)
        assert "Another's spacing." in after and "The firm's spacing." in after
        assert "spacing" not in before and "Follow every one" not in text
    assert "(recorded for mediation_brief)" in lead and "Single space the caption." not in recipe  # its own kind's only
    assert firm_rules.compose("memo", None, _store(FIRMS))[1] == 1  # no wording store at all: the firm's, as before


def test_a_rule_whose_owner_is_read_is_sorted_though_another_record_is_malformed() -> None:
    wording = _store(HIS_BOTH[0], {"rule_id": "bad"}, {**CAPTION, "rule_id": "b3", "doc_kinds": ["memo"]})
    text, count = firm_rules.compose("memo", wording, _store(HIS_BOTH[1], FIRMS), "Pat Asker")
    assert count == 2 and "The firm's spacing." in text and "Another's" not in text and "OWNER UNKNOWN" not in text


# -- whose rules the recipes ask for ---------------------------------------------------------------------------


class _Seat(RealSeat):
    """The live rules and attorney reads over stores held in memory; every other read answers an empty ok."""

    def __init__(self, kind: str, responsible: str | None) -> None:
        self.responsible, self.asked = responsible, list[tuple[str, dict[str, Any]]]()
        his = {
            "rule_id": "b1",
            "text": "Pat's wording.",
            "wording": ["x"],
            "attorney": "Pat Asker",
            "doc_kinds": [kind],
        }
        layout = {"rule_id": "b1", "doc_classes": [kind], "compiled": [{"text": "Pat's spacing."}], "prose": []}
        people = [{"name": n, "emails": [f"{n[:3].lower()}@firm.example"]} for n in ("Pat Asker", "Lee Other")]
        self.stores = {"wording.json": _store(his), "layout.json": _store(layout),
                       "attorneys.json": json.dumps({"schema_version": 1, "attorneys": people}).encode()}  # fmt: skip

    def _read_file(self, path: str) -> bytes | None:
        return self.stores[Path(path).name]

    def _connector(self, script: str, *args: str, **_k: Any) -> dict[str, Any]:
        ok = self.responsible != "unread"
        return {"ok": True, "responsible_attorney": self.responsible} if ok else {"ok": False, "error": "connector"}

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked.append((op, args))
        if op in ("rules", "matter_attorney"):
            return getattr(self, f"op_{op}")(**args)
        return {"ok": True, "messages": [], "files": []}


def _claim(seat: _Seat, home: Path, words: str) -> bool:
    row = {"id": "r-1", "matter_id": "m-1", "document_class": "memo", "envelope": {"request_text": words}}
    return bool(handover_job.lay_out(seat, row, home / "inputs")["ok"])


def _chronology(seat: _Seat, home: Path, words: str) -> bool:
    s = SimpleNamespace(seat=seat, home=home, matter_id="m-1", facts={"request_text": words})
    folders = {k: home / "inputs" / k for k in ("matter", "firm_base", "examples", "records")}
    return chron_layout._first_lay_out(s, {**folders, "rules": home / "inputs" / "rules.txt"}, None) is None


CALLERS = [(_claim, "memo"), (_chronology, "medical_chronology")]


@pytest.fixture
def _laid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handover_job, "read_request", lambda _s, row: (row["envelope"]["request_text"], ""))
    monkeypatch.setattr(chron_layout.chron_records, "lay_out", lambda *_a, **_k: {})
    monkeypatch.setattr(chron_layout, "delivered_folder", lambda _s: set())


@pytest.mark.usefixtures("_laid")
@pytest.mark.parametrize(("caller", "kind"), CALLERS, ids=["the claim", "a chronology"])
@pytest.mark.parametrize(
    ("responsible", "words", "his"),
    [
        ("Pat Asker", "Please draft it.", True),
        ("Lee Other", "Please draft it.", False),
        ("Lee Other", "Please draft it for Pat Asker.", True),  # the one the request names
        (None, "Please draft it.", False),
        ("Kit Moss", "Please draft it.", False),  # nobody on the roster: never a guess, never a stop
    ],
)
def test_each_recipe_gets_the_matters_attorneys_own_rules_and_is_never_told_there_are_none(
    tmp_path: Path, caller: Any, kind: str, responsible: str | None, words: str, his: bool
) -> None:
    """FALSIFIER: ask for the rules with no attorney, and Pat's own draft is told the firm has recorded none."""
    (tmp_path / "inputs").mkdir()
    assert caller(_Seat(kind, responsible), tmp_path, words)
    text = (tmp_path / "inputs" / "rules.txt").read_text()
    assert ("Pat's wording." in text and "Pat's spacing." in text) is his and firm_rules.NONE_RECORDED not in text
    why = "Lee Other is not that attorney" if responsible == "Lee Other" else "whose document this is could not be told"
    assert (f"LEFT OUT of the firm's rules for this kind of document: 1 recorded for one attorney only, and {why}." in text) is not his  # fmt: skip


@pytest.mark.usefixtures("_laid")
@pytest.mark.parametrize(("caller", "kind"), CALLERS, ids=["the claim", "a chronology"])
def test_an_attorney_that_could_not_be_read_leaves_the_firms_own_rules_and_says_so_and_the_job_goes_on(
    tmp_path: Path, caller: Any, kind: str
) -> None:
    """FALSIFIER: end there, as a read that failed, and a chronology run as its own job is held for SMD."""
    (tmp_path / "inputs").mkdir()
    assert caller(_Seat(kind, "unread"), tmp_path, "Please draft it for Pat Asker.")
    text = (tmp_path / "inputs" / "rules.txt").read_text()
    assert "Pat's" not in text
    assert "LEFT OUT: 1 rule recorded for one attorney; this matter's attorney could not be read." in text


@pytest.mark.parametrize(
    ("asked", "kind", "rule"), [("discovery_responses", "discovery_response", "w1"), ("legal_memo", "memo", "w2")]
)
def test_a_row_or_lead_that_names_the_packs_kind_gets_the_rules_recorded_under_the_class(
    asked: str, kind: str, rule: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER (rev-4): rules are recorded by class (``discovery_response``) and a row carries the pack's kind
    (``discovery_responses``); read as written, a stated rule reached no row and rules.txt said none were recorded."""
    assert firm_rules.kind_of(asked) == (kind, None)
    assert firm_rules.kind_of("demand_letter.pre_suit") == ("demand_letter", "pre_suit")
    assert firm_rules.kind_of("letter") == ("letter", None)
    text = next(r["text"] for r in WORDING["rules"] if r["rule_id"] == rule)
    seat = RealSeat("hermes-example", Path(__file__).resolve().parents[3], log=lambda _line: None)
    files = {"wording.json": json.dumps(WORDING).encode(), "layout.json": json.dumps(LAYOUT).encode()}
    seat._read_file = lambda path: files.get(Path(path).name)  # type: ignore[method-assign]
    monkeypatch.setattr(working_notes, "ask", lambda _root, *_a: {})  # SMD's notes: test_working_notes.py
    for every in (False, True):
        dest = tmp_path / f"rules-{every}.txt"
        assert seat("rules", {"kind": asked, "dest": str(dest), "every": every})["ok"]
        assert text in dest.read_text(encoding="utf-8").split(firm_rules.OTHER_KINDS[:30])[0], every


def test_no_kind_gives_every_rule_under_the_kinds_it_is_recorded_for() -> None:
    """A drafting request naming none of the listed documents (handover_job lays it out with kind ""): no kind's
    rules are picked, nor is the firm said to have none for a kind with an empty name; every rule of the
    attorney's and the firm's is under the kinds it is for."""
    text, told = _lead("", _store(MINE, CAPTION), _store(MANY))
    assert "No rule is recorded" not in text and text.startswith(firm_rules.OTHER_KINDS)
    assert "Number every page." in text and "Two blank lines above the court." in text
    assert told["rules"] == 0 and told["recorded"] == ["discovery_response", "mediation_brief"]
