"""The Document Library and the client's Standards, laid out for one request: whose papers, in what order, and what is said
when something could not be read. Every name, address and word here is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from tasks.wording_rules_store import KINDS, NAMED_IN_RULE, OPERATOR_EMAILS

from document_deliverables.library import reading
from document_deliverables.plumbing import Row
from document_deliverables.seat import reads
from document_deliverables.tests.plumbing.fake_seat import LAYOUT, MATTER, REQUESTER, ROW, SIGNER, WORDING, FakeSeat

KIND = "widget_note"
OTHER, THIRD = "Blair Example", "Casey Sample"
PEOPLE = {SIGNER: REQUESTER, OTHER: "blair@firm.example", THIRD: "casey@firm.example"}


@pytest.fixture
def seat() -> FakeSeat:
    s = FakeSeat()
    people = [{"name": n, "emails": [e]} for n, e in PEOPLE.items()]
    s.firm_files = {reads.ROSTER: json.dumps({"schema_version": 1, "attorneys": people})}
    s.library = []
    return s


def paper(seat: FakeSeat, data: str, who: str | None = None, role: str = "examples", **more: Any) -> None:
    assert seat.library is not None
    seat.library.append({"kind": KIND, "role": role, "name": "n", "data": data.encode(), "attorney": who, **more})


def rules(seat: FakeSeat, *wording: dict[str, Any], layout: tuple[dict[str, Any], ...] = ()) -> None:
    seat.firm_files[WORDING] = json.dumps({"rules": [{"doc_kinds": [KIND], **r} for r in wording]})
    seat.firm_files[LAYOUT] = json.dumps({"rules": [{"doc_classes": [KIND], **r} for r in layout]})


def lay(seat: FakeSeat, tmp: Path, kind: str = KIND, who: str = "", sender: str = "", **more: Any) -> tuple[bool, str]:
    home = tmp / ROW
    (home / "inputs/request").mkdir(parents=True, exist_ok=True)
    text = f"From: {sender or 'clerk@firm.example'}\nReceived: today\n\n{more.pop('body', 'Please do it.')}"
    (home / "inputs/request/request.txt").write_text(text)
    row = Row(ROW, "m-1", "2026-01-01T00:00:00Z", more.pop("matter", MATTER), more.pop("raw", {}))
    ok, lines = reading.lay(kind, who, row, seat=seat, home=home, settings=more.pop("settings", {}))  # type: ignore[arg-type]
    return ok, "\n".join(lines)


def held(tmp: Path, sub: str, kind: str = KIND) -> dict[str, str]:
    """Each file laid in ``sub`` by name, with its words."""
    return {p.name: p.read_text() for p in sorted((tmp / ROW / "library" / kind / sub).iterdir()) if p.is_file()}


def standard(name: Any = THIRD) -> dict[str, Any]:
    return {reading.SETTING: name}


# -- the falling order ------------------------------------------------------------------------------------------------


def test_a_persons_own_paper_beats_the_firms(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "firm words")
    paper(seat, "own words", SIGNER)
    ok, said = lay(seat, tmp_path)
    assert ok and list(held(tmp_path, "examples").values())[0] == "own words"
    assert "firm words" not in held(tmp_path, "examples").values() and not held(tmp_path, "others")
    assert f"CHOSEN FOR {SIGNER}: the matter's responsible person" in said


def test_the_firms_paper_beats_the_named_persons_and_everyone_elses(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "firm words")
    paper(seat, "third words", THIRD)
    _ok, said = lay(seat, tmp_path, settings=standard())
    assert [n for n in held(tmp_path, "examples") if n.startswith("example - any set - firm - ")]
    assert "third words" not in held(tmp_path, "examples").values()
    assert "FIRM STANDARD" not in said and "ANOTHER PERSON'S" not in said


@pytest.mark.parametrize("asked", ["Casey Sample", "sample", "Ms. Casey Sample, Esq.", "  casey   SAMPLE "])
def test_the_named_persons_paper_stands_where_the_firm_has_none(seat: FakeSeat, tmp_path: Path, asked: str) -> None:
    paper(seat, "third words", THIRD)
    paper(seat, "blank", SIGNER, role="base")  # a blank form of the signer's own is no finished paper
    _ok, said = lay(seat, tmp_path, settings=standard("casey  SAMPLE"))
    assert [n for n in held(tmp_path, "examples") if "firm standard" in n and "casey" not in n]
    assert "FIRM STANDARD of widget note: from casey SAMPLE's paper" in said
    assert f"the caption, signature block and any personal details are {SIGNER}'s, not" in said
    _ok, said = lay(seat, tmp_path, who=asked, settings=standard())  # their own request: their own paper, plainly
    assert f"CHOSEN FOR {THIRD}: named with --for" in said and "FIRM STANDARD" not in said


def test_a_stand_in_is_settled_one_kind_of_set_at_a_time(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "own one", SIGNER, set_type="set_one")
    paper(seat, "third one", THIRD, set_type="set_one")
    paper(seat, "third two", THIRD, set_type="set_two")
    paper(seat, "third any", THIRD)
    _ok, said = lay(seat, tmp_path, settings=standard())
    assert {w for n, w in held(tmp_path, "examples").items() if n != "voice.txt"} == {"own one", "third two"}
    assert "FIRM STANDARD of set two: from" in said
    assert "ANOTHER PERSON'S" not in said  # the signer's own of one kind answers for the paper of none


def test_a_blank_form_stands_in_only_where_nobody_near_has_anything(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "third form", THIRD, role="base")
    _ok, said = lay(seat, tmp_path, settings=standard())
    assert list(held(tmp_path, "base").values()) == ["third form"] and "BLANK FORM, only where" in said
    paper(seat, "own words", SIGNER)
    lay(seat, tmp_path, settings=standard())
    assert not held(tmp_path, "base")


def test_with_nobody_settled_everybodys_are_laid_and_the_standard_is_named(seat: FakeSeat, tmp_path: Path) -> None:
    seat.responsible = ""
    paper(seat, "blair words", OTHER)
    paper(seat, "third words", THIRD)
    ok, said = lay(seat, tmp_path, settings=standard())
    assert ok and set(held(tmp_path, "examples").values()) == {"blair words", "third words"}
    assert "CHOSEN FOR nobody" in said and f"FIRM STANDARD of widget note: from {THIRD}'s paper" in said
    assert "signature block" not in said


@pytest.mark.parametrize("bad", ["", "   ", 7, True, ["Casey Sample"], {"name": THIRD}])
def test_a_setting_that_is_no_name_is_said_and_stops_nothing(seat: FakeSeat, tmp_path: Path, bad: Any) -> None:
    paper(seat, "own words", SIGNER)
    ok, said = lay(seat, tmp_path, settings=standard(bad))
    assert ok and "FIRM STANDARD NOT SET" in said and held(tmp_path, "examples")


def test_a_named_person_the_library_holds_nothing_of_is_said(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "own words", SIGNER)
    ok, said = lay(seat, tmp_path, settings=standard("Robin Nowhere"))
    assert ok and "FIRM STANDARD: Robin Nowhere is named for it and the library holds no paper of theirs" in said
    assert "FIRM STANDARD" not in lay(seat, tmp_path)[1]  # no setting: off, and nothing said


def test_another_persons_paper_is_laid_apart_and_only_as_the_last_resort(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "blair words", OTHER)
    paper(seat, "blair words", THIRD)  # the same bytes: one file, both named in the record
    _ok, said = lay(seat, tmp_path)
    assert not held(tmp_path, "examples") and list(held(tmp_path, "others").values()) == ["blair words"]
    assert f"NO FINISHED PAPER of widget note by {SIGNER} or the firm" in said and "last resort" in said
    record = json.loads(held(tmp_path, ".")["choice.json"])
    assert record["others"][0]["attorneys"] == [OTHER.casefold(), THIRD.casefold()]
    paper(seat, "firm words")
    assert "ANOTHER PERSON'S" not in lay(seat, tmp_path)[1] and not held(tmp_path, "others")


def test_an_empty_kind_is_said_plainly_with_the_kinds_there_are(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "firm words")
    (tmp_path / "library-keeper").mkdir()
    (tmp_path / "library-keeper/kinds.json").write_text(json.dumps({KIND: {"describe": "a note about widgets"}}))
    ok, said = lay(seat, tmp_path, kind="gadget list")
    assert ok and "NO FINISHED PAPER of gadget list by" in said and "THE LIBRARY HOLDS these kinds" in said
    ok, said = lay(seat, tmp_path, kind="")
    assert ok and said == f"THE LIBRARY HOLDS these kinds\n{KIND}: a note about widgets"
    seat.library = []
    assert lay(seat, tmp_path, kind="")[1] == "THE LIBRARY HOLDS no papers yet"


# -- whose ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("more", "whose"),
    [
        ({"who": "Sample", "sender": PEOPLE[OTHER]}, THIRD),
        ({"sender": f"Blair <{PEOPLE[OTHER].upper()}>"}, OTHER),
        ({"body": f"This one is for {THIRD}."}, THIRD),
        ({"body": f"{OTHER} asked.\nSigning attorney: {THIRD}"}, THIRD),
        ({"body": f"{OTHER} and {THIRD} spoke."}, SIGNER),
        ({"body": "Casey called."}, SIGNER),
    ],
)
def test_whose_papers_are_taken(seat: FakeSeat, tmp_path: Path, more: dict[str, Any], whose: str) -> None:
    said = lay(seat, tmp_path, **more)[1]
    assert f"CHOSEN FOR {whose}: " in said
    assert all(n in said.partition("ask again with --for")[2].partition("\n")[0] for n in PEOPLE if n != whose)


def test_a_name_that_fits_nobody_lays_nothing_and_names_the_people(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "firm words")
    lay(seat, tmp_path)
    people = [{"name": n} for n in (*PEOPLE, "Drew Sample")]
    seat.firm_files[reads.ROSTER] = json.dumps({"attorneys": people})
    assert not lay(seat, tmp_path, who="Sample")[0]  # two of them: neither is guessed
    ok, said = lay(seat, tmp_path, who="Robin")
    assert not ok and all(n in said for n in PEOPLE) and not (tmp_path / ROW / "library" / KIND).exists()


def test_nobody_is_guessed_when_the_people_do_not_settle_it(seat: FakeSeat, tmp_path: Path) -> None:
    seat.responsible = "Robin Nowhere"
    assert "CHOSEN FOR nobody: everybody's papers responsible_person_not_on_the_roster" in lay(seat, tmp_path)[1]
    seat.firm_files[reads.ROSTER] = "{broken"
    assert "CHOSEN FOR nobody: everybody's papers roster_unreadable" in lay(seat, tmp_path)[1]
    del seat.firm_files[reads.ROSTER]  # none installed: the matter's person is taken as named
    assert "CHOSEN FOR Robin Nowhere: the matter's" in lay(seat, tmp_path)[1]
    assert "CHOSEN FOR Robin Nowhere: named with --for" in lay(seat, tmp_path, who="Nowhere")[1]


def test_a_revision_is_told_to_keep_its_signer(seat: FakeSeat, tmp_path: Path) -> None:
    assert "A REVISION keeps the signer" in lay(seat, tmp_path, raw={"delivered": [{"file_id": "f"}]})[1]


def test_nothing_of_an_earlier_call_is_left(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "blair words", OTHER)
    paper(seat, "own words", SIGNER)
    seat.notes = {"all": "a note"}
    lay(seat, tmp_path, who=OTHER)
    seat.notes = {}
    lay(seat, tmp_path)
    folder = tmp_path / ROW / "library" / KIND
    assert not [p for p in folder.rglob("*") if p.is_file() and "blair words" in p.read_text()]
    assert not (folder / "smd-notes.txt").exists()


# -- the rules --------------------------------------------------------------------------------------------------------


def test_the_rules_are_one_list_by_id_the_firms_then_the_persons(seat: FakeSeat, tmp_path: Path) -> None:
    rules(
        seat,
        {"rule_id": "a", "text": "Own rule.", "attorney": SIGNER.upper(), "stated_on": "2026-02-03"},
        {"rule_id": "b", "text": "Firm rule.", "stated_on": "2026-03-04"},
        {"rule_id": "c", "text": "Hidden rule.", "attorney": OTHER},
        {"rule_id": "d", "text": "Elsewhere rule.", "doc_kinds": ["gadget_list"]},
        layout=(
            {"rule_id": "b", "compiled": [{"text": "First part."}], "prose": [{"text": "Second part."}]},
            {"rule_id": "c", "prose": [{"text": "Hidden layout."}]},
            {"rule_id": "e", "doc_classes": [], "prose": [{"text": "Every paper."}]},
        ),
    )
    lay(seat, tmp_path)
    text = held(tmp_path, ".")["rules.txt"]
    want = [
        "- [rule b] (wording, stated 2026-03-04): Firm rule.",
        "- [rule b] (layout, stated 2026-03-04):\n  1. First part.\n  2. Second part.",
        "- [rule e] (layout, stated on no date): Every paper.",
    ]
    want += [f"- [rule a] (wording, {SIGNER}'s own, stated 2026-02-03): Own rule.", reading.OTHER_KINDS]
    want += ["- [rule d] (wording, stated on no date; recorded for gadget_list): Elsewhere rule."]
    assert (
        text.partition("If two disagree, a person's own wins, else the later listed.\n")[2] == "\n".join(want) + "\n"
        and "Hidden" not in text
    )


@pytest.mark.parametrize("own", [False, True])
def test_a_rule_kept_as_wording_and_as_layout_in_the_same_words_is_listed_once(
    seat: FakeSeat, tmp_path: Path, own: bool
) -> None:
    whose = {"attorney": SIGNER} if own else {}
    rules(
        seat,
        {"rule_id": "a", "text": "Invented  words, once.", **whose},
        {"rule_id": "b", "text": "Second rule.", **whose},
        layout=(
            {"rule_id": "a", "prose": [{"text": "Invented words, once."}]},
            {"rule_id": "b", "prose": [{"text": "Second rule, its part on the page."}]},
        ),
    )
    lay(seat, tmp_path)
    text = held(tmp_path, ".")["rules.txt"]
    assert text.count("Invented words, once.") == 1 and text.count("\n- [") == 3 and text.count("(layout, ") == 1


@pytest.mark.parametrize("classes", [["memo"], ["memo", "depo_outline"], []])
def test_a_layout_rule_is_for_the_kinds_it_was_recorded_for(seat: FakeSeat, tmp_path: Path, classes: list[str]) -> None:
    """The layout file names only the kinds the drafting task lays out, and none at all reads as every kind."""
    of = {"rule_id": "a", "text": "Number the pages, please.", "doc_kinds": ["memo", KIND]}
    rules(seat, of, layout=({"rule_id": "a", "doc_classes": classes, "prose": [{"text": "Number the pages."}]},))
    lay(seat, tmp_path)
    here, _, elsewhere = held(tmp_path, ".")["rules.txt"].partition(reading.OTHER_KINDS)
    assert here.count("(layout, ") == 1 and not elsewhere
    lay(seat, tmp_path, kind="gadget list")
    here, _, elsewhere = held(tmp_path, ".", "gadget_list")["rules.txt"].partition(reading.OTHER_KINDS)
    assert "NO RULES recorded for gadget list" in here and elsewhere.count("(layout, ") == 1


def test_a_rule_for_every_document_is_for_a_kind_no_list_names(seat: FakeSeat, tmp_path: Path) -> None:
    """FALSIFIER: "all our documents" is stored as the store's kinds, so a kind beyond them was not told to follow it."""
    every, most = list(KINDS), list(KINDS[1:])
    rules(seat, {"text": "Every rule.", "doc_kinds": every}, {"text": "Most rule.", "doc_kinds": most})
    lay(seat, tmp_path)
    here, _, elsewhere = held(tmp_path, ".")["rules.txt"].partition(reading.OTHER_KINDS)
    assert "Every rule." in here and "Most rule." not in here and "Most rule." in elsewhere


def test_a_rule_for_our_emails_is_never_a_documents(seat: FakeSeat, tmp_path: Path) -> None:
    """FALSIFIER: listed for "other kinds of document", with "say when you use one"."""
    rules(seat, {"text": "Email rule.", "doc_kinds": [OPERATOR_EMAILS]}, {"text": "Paper rule."})
    lay(seat, tmp_path)
    text = held(tmp_path, ".")["rules.txt"]
    assert "Paper rule." in text and "Email rule." not in text and reading.OTHER_KINDS not in text


def test_the_rules_are_listed_in_the_order_they_were_stated(seat: FakeSeat, tmp_path: Path) -> None:
    """FALSIFIER: in the stores' own order the newer wording rule came before the older layout one, and "the later"
    was the older."""
    new, old = "Open with the liability section.", "Put the total first."
    rules(
        seat,
        {"rule_id": "a", "text": new, "at": "2026-12-27T17:00:00.000Z", "stated_on": "December 27, 2026"},
        {"rule_id": "b", "text": old, "at": "2026-03-02T17:00:00.000Z", "stated_on": "March 2, 2026"},
        {"rule_id": "c", "text": "No date."},
        layout=({"rule_id": "b", "doc_classes": [KIND], "prose": [{"text": old}]},),
    )
    lay(seat, tmp_path)
    text = held(tmp_path, ".")["rules.txt"]
    assert text.index("No date.") < text.index(old) and text.rindex(old) < text.index(new)


def test_a_kind_with_variants_takes_its_kinds_rules(seat: FakeSeat, tmp_path: Path) -> None:
    rules(seat, {"rule_id": "a", "text": "Firm rule."})
    lay(seat, tmp_path, kind=f"{KIND}.early")
    assert "- [rule a] (wording, stated on no date): Firm rule." in held(tmp_path, ".", f"{KIND}.early")["rules.txt"]


@pytest.mark.parametrize(
    "broken",
    [
        "{",
        "[]",
        '{"rules": 3}',
        '{"rules": [{"doc_kinds": 1, "compiled": 1}]}',
        '{"rules": [{"doc_kinds": ["widget_note"]}]}',
    ],
)
def test_rules_that_cannot_be_read_are_never_called_none(seat: FakeSeat, tmp_path: Path, broken: str) -> None:
    rules(seat, layout=({"rule_id": "x", "prose": [{"text": "Whose is this?"}]},))
    seat.firm_files[WORDING] = broken
    said = lay(seat, tmp_path)[1]
    text = held(tmp_path, ".")["rules.txt"]
    for shown in (said, text):
        assert "NOT ALL OF THE FIRM'S RULES COULD BE READ (wording): ask again" in shown
        assert "NO RULES" not in shown and "Whose is this?" not in shown


def test_a_rule_that_names_its_documents_itself_is_in_scope(seat: FakeSeat, tmp_path: Path) -> None:
    rules(seat, {"rule_id": "a1", "text": "Every widget note is dated.", "doc_kinds": [NAMED_IN_RULE]})
    lay(seat, tmp_path)
    here = held(tmp_path, ".")["rules.txt"].partition(reading.OTHER_KINDS)[0]
    assert "Every widget note is dated." in here


def test_what_was_learned_on_one_kind_is_not_shown_for_another(seat: FakeSeat, tmp_path: Path) -> None:
    """FALSIFIER: listed for "other kinds of document", as a stated rule is."""
    rules(seat, {"rule_id": "a1", "text": "A lesson.", "attorney": SIGNER, "how": "learned"})
    lay(seat, tmp_path)
    assert (
        f"- [learned a1] (wording, {SIGNER}'s own, learned on no date): A lesson." in held(tmp_path, ".")["rules.txt"]
    )
    lay(seat, tmp_path, kind="gadget list")
    assert "A lesson." not in held(tmp_path, ".", "gadget_list")["rules.txt"]


def test_rules_that_cannot_be_written_leave_no_record_of_them(seat: FakeSeat, tmp_path: Path) -> None:
    """The Checker holds a request to the rule ids in choice.json: none may be there that the agent was not shown."""
    rules(seat, {"rule_id": "r1", "text": "Half a character: \ud83d"})
    with pytest.raises(UnicodeEncodeError):
        lay(seat, tmp_path)
    assert not list(tmp_path.rglob(reading.CHOICE))


def test_no_rules_is_said_as_none(seat: FakeSeat, tmp_path: Path) -> None:
    assert "NO RULES recorded for widget note" in lay(seat, tmp_path)[1]


# -- the voice and SMD's notes ----------------------------------------------------------------------------------------


def preference(seat: FakeSeat, body: str, digest: str = "") -> None:
    text = json.dumps({"body": body})
    entry = {
        "person": REQUESTER,
        "rel_path": "people/p.json",
        "sha256": digest or hashlib.sha256(text.encode()).hexdigest(),
    }
    seat.firm_files["specs/preferences-manifest.json"] = json.dumps({"preferences": {"p": entry}})
    seat.firm_files["specs/people/p.json"] = text


def test_the_voice_is_two_layers_of_real_papers_and_quoted_words(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "firm words")
    paper(seat, "own words", SIGNER)
    preference(seat, "Short sentences, please.")
    said = lay(seat, tmp_path)[1]
    assert set(held(tmp_path, "examples/voice").values()) == {"firm words", "own words"}
    assert "> Short sentences, please." in held(tmp_path, "examples")["voice.txt"] and "VOICE " in said


def test_preferences_that_cannot_be_trusted_are_said_and_left_out(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "own words", SIGNER)
    preference(seat, "Changed since.", digest="0" * 64)
    ok, said = lay(seat, tmp_path)
    assert ok and f"{SIGNER}'s OWN PREFERENCES COULD NOT BE READ, ask again" in said and "Changed since." not in said


def test_the_askers_notes_change_nothing_of_the_standards(seat: FakeSeat, tmp_path: Path) -> None:
    """Rules, voice and papers are the same with notes as with none: they are never read here."""
    paper(seat, "firm words")
    paper(seat, "own words", SIGNER)
    rules(seat, {"rule_id": "r1", "text": "Firm rule."})

    def laid() -> tuple[tuple[bool, str], dict[str, bytes]]:
        said, root = lay(seat, tmp_path, sender=REQUESTER), tmp_path / ROW / "library"
        return said, {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}

    before = laid()
    assert {"rules.txt", "examples/voice.txt"} <= {n.removeprefix(f"{KIND}/") for n in before[1]}
    seat.ways = {REQUESTER: [["stated", "2026-01-02", "Short replies.", None]]}
    assert laid() == before


def test_the_notes_of_the_person_a_paper_is_written_to_are_laid_when_somebody_else_asks(
    seat: FakeSeat, tmp_path: Path
) -> None:
    """A paralegal asks for an attorney's memo: FALSIFIER, read the sender's alone and the attorney's own instruction
    reaches nobody. Each is under its own name, and only the roster gives an address."""
    file = tmp_path / ROW / "library" / KIND / "person.txt"
    seat.ways = {
        REQUESTER: [["stated", "2026-01-02", "No tables.", None, "no tables please"]],
        "clerk@firm.example": [["stated", "2026-01-02", "The clerk's.", None]],
    }
    _ok, said = lay(seat, tmp_path, who=SIGNER)
    about, line = file.read_text().splitlines()
    assert about.startswith(f"About {SIGNER}: ") and str(file) in said
    assert line == '- [stated, 2026-01-02, their own instruction] No tables. Their words: "no tables please"'
    seat.notes_unread = "ways_unread"
    assert lay(seat, tmp_path, who=SIGNER)[0] and "COULD NOT BE READ (ways_unread)" in file.read_text()


def test_a_rule_for_one_matter_is_laid_on_that_matter_alone(seat: FakeSeat, tmp_path: Path) -> None:
    """FALSIFIER: go by the person alone. A request whose matter is not known gets no rule of one matter either."""
    rules(
        seat,
        {"rule_id": "all", "text": "Number the pages."},
        {"rule_id": "one", "text": "Say plaintiff.", "matter": "26-0101"},
        {"rule_id": "two", "text": "Say claimant.", "matter": "26-0202", "attorney": SIGNER},
        layout=({"rule_id": "one", "compiled": [{"text": "Wide margins."}]},),
    )

    def laid(number: str | None) -> tuple[str, set[str]]:
        lay(seat, tmp_path, raw={"matter_number": number})
        at = tmp_path / ROW / "library" / KIND
        return (at / "rules.txt").read_text(), set(json.loads((at / "choice.json").read_text())["rules"])

    text, marked = laid("26-0101")
    assert "Say plaintiff." in text and "Wide margins." in text and "claimant" not in text and marked == {"all", "one"}
    text, marked = laid("26-0202")
    assert "Say claimant." in text and "plaintiff" not in text and "margins" not in text and marked == {"all", "two"}
    for unknown in ("", None):
        assert laid(unknown)[1] == {"all"}


def test_the_notes_are_labelled_as_smds(seat: FakeSeat, tmp_path: Path) -> None:
    seat.notes = {"all": "For all.\n", KIND: "For this.", "gadget_list": "Not this."}
    said = lay(seat, tmp_path)[1]
    assert held(tmp_path, ".")["smd-notes.txt"] == f"{reading.SMD_NOTES}\n\nFor all.\n\nFor this.\n"
    assert reading.SMD_NOTES in said and "LEFT OUT" not in said


@pytest.mark.parametrize("unread", [None, "x" * 100_000])
def test_a_note_not_taken_never_withholds_the_rules(seat: FakeSeat, tmp_path: Path, unread: str | None) -> None:
    rules(seat, {"rule_id": "a", "text": "Firm rule."})
    seat.notes = {"all": unread}
    ok, said = lay(seat, tmp_path)
    assert ok and "SMD NOTES LEFT OUT: all.txt is " in said and "Firm rule." in held(tmp_path, ".")["rules.txt"]


# -- what could not be read -------------------------------------------------------------------------------------------


class Down:
    """A seat on which one call answers an error."""

    def __init__(self, seat: FakeSeat, op: str, code: str) -> None:
        self.seat, self.op, self.code = seat, op, code

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        return {"ok": False, "error": self.code} if op == self.op else self.seat.call(op, **args)


@pytest.mark.parametrize("op", ["library", "firm_files", "responsible_attorney", "knowledge_for"])
def test_a_seat_not_reached_is_ask_again_and_leaves_nothing(seat: FakeSeat, tmp_path: Path, op: str) -> None:
    paper(seat, "firm words")
    lay(seat, tmp_path)
    ok, said = lay(Down(seat, op, "timeout_expired"), tmp_path)  # type: ignore[arg-type]
    assert not ok and "COULD NOT BE READ (timeout_expired): ask again" in said and "NO " not in said
    assert not (tmp_path / ROW / "library" / KIND).exists()


def test_an_unreadable_library_is_never_called_empty(seat: FakeSeat, tmp_path: Path) -> None:
    seat.library = None
    for kind in (KIND, ""):
        ok, said = lay(seat, tmp_path, kind=kind)
        assert not ok and "THE LIBRARY COULD NOT BE READ (library_unreadable)" in said and "HOLDS" not in said


def test_notes_and_a_refused_person_stop_nothing(seat: FakeSeat, tmp_path: Path) -> None:
    rules(seat, {"rule_id": "a", "text": "Firm rule."})
    ok, said = lay(Down(seat, "working_notes", "timeout_expired"), tmp_path)  # type: ignore[arg-type]
    assert ok and "SMD NOTES LEFT OUT" in said and "Firm rule." in held(tmp_path, ".")["rules.txt"]
    ok, said = lay(Down(seat, "responsible_attorney", "refused"), tmp_path)  # type: ignore[arg-type]
    assert ok and "CHOSEN FOR nobody: everybody's papers responsible_person_not_read" in said


def test_a_paper_that_came_cut_short_is_not_laid(
    seat: FakeSeat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paper(seat, "firm words")
    whole = seat.call

    def cut(op: str, **args: Any) -> dict[str, Any]:
        got = whole(op, **args)
        if op == "library":
            for p in Path(args["dest"]).iterdir():
                p.write_text("firm")
        return got

    monkeypatch.setattr(seat, "call", cut)
    ok, said = lay(seat, tmp_path)
    assert not ok and "COULD NOT BE READ WHOLE: ask again" in said


def test_the_record_holds_no_words_and_no_path_leaves_the_folder(seat: FakeSeat, tmp_path: Path) -> None:
    paper(seat, "own words", SIGNER)
    preference(seat, "Short sentences, please.")
    rules(seat, {"rule_id": "a", "text": "Firm rule."})
    lay(seat, tmp_path)
    record = held(tmp_path, ".")["choice.json"]
    assert not [w for w in ("own words", "Short", "Firm rule") if w in record]
    assert json.loads(record)["person"] == REQUESTER and record.count("@") == 1  # whose work it is, for the delivery
    assert json.loads(record)["examples"][0]["tier"] == reading.pick.ATTORNEY_ANY_SET
    for kind in ("../../outside", "..", ".", "/"):
        (tmp_path / ROW / "kept.txt").write_text("kept")
        lay(seat, tmp_path, kind=kind)
        assert (tmp_path / ROW / "kept.txt").is_file()
    assert not [p for p in tmp_path.rglob("*outside*") if p.parent != tmp_path / ROW / "library"]


# -- what the Knowledge Base says applies ------------------------------------------------------------------------------


def test_a_paralegal_asks_for_a_memo_to_an_attorney_and_the_attorneys_notes_are_laid(
    seat: FakeSeat, tmp_path: Path
) -> None:
    seat.ways[PEOPLE[SIGNER]] = [["stated", "2026-01-02", "Lead with the answer.", None, "lead with the answer"]]
    lay(seat, tmp_path, kind="memo", who=SIGNER, sender="clerk@firm.example")
    assert (
        '] Lead with the answer. Their words: "lead with the answer"' in held(tmp_path, ".", kind="memo")["person.txt"]
    )


def test_a_rule_of_one_piece_of_work_is_laid_on_it_and_absent_on_another(seat: FakeSeat, tmp_path: Path) -> None:
    """FALSIFIER: lay it with its number beside it, for the Worker to weigh."""
    rules(seat, {"rule_id": "p1", "text": "Call it the premises.", "subject": "W-77"}, {"text": "Firm rule."})
    for number, there in (("W-77", True), ("W-78", False), (None, False)):
        lay(seat, tmp_path, raw={"matter_number": number})
        text = held(tmp_path, ".")["rules.txt"]
        assert ("Call it the premises." in text) is there and "Firm rule." in text
