"""The request planner's work order (records_contract.order): every ending, difference and reply word is code's.

Each row names its FALSIFIER: the rule it holds, switched off, and the row fails. Invented names throughout.
"""

from __future__ import annotations

import pytest

from records_contract import order

BLOCK = "ALPHA EXAMPLE CORP, a corporation; BETA EXAMPLE LLC; GAMMA EXAMPLE DISTRICT, a public entity; and DOES 1 through 50, inclusive"
THREE = ["ALPHA EXAMPLE CORP", "BETA EXAMPLE LLC", "GAMMA EXAMPLE DISTRICT"]
PEOPLE = "QUILLFEATHER, ORSON; MARROWDALE, PETRA; and DOES 1 to 10"


def _admitted(block: str = BLOCK) -> order.Admitted:
    return order.Admitted(
        block=block, role="Defendants", file_id="f1", sha256="a" * 64, page=1, quote=f"v. {block}, Defendants."
    )


def _req(text: str, record: tuple[str, ...] = (), takes_party: bool = True) -> order.Request:
    return order.Request(
        ref="r1", text=text, text_sha256="b" * 64, kind="discovery_set", matter="24-0001",
        takes_party=takes_party, sets=("special_interrogatories",), record=record,
    )  # fmt: skip


# -- a stated number --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, want",
    [
        ("Please send RFAs to all four defendants.", [4]),
        ("Discovery to both defendants please.", [2]),
        ("Serve the three defendants.", [3]),
        ("Prepare sets for all four.", [4]),
        ("Serve 2 named defendants.", [2]),
        ("Prepare all three sets for the City.", []),  # sets, not parties
        ("Both RFAs and SROGs to the City.", []),  # "both" of sets
        ("Draft RFAs to the City.", []),
    ],
)
def test_a_stated_number_of_parties_is_read_and_a_number_of_sets_is_not(text, want):
    """FALSIFIER: drop the party noun from the counted pattern and "all three sets" reads as three parties."""
    assert order.stated_counts(text) == want


def test_a_stated_number_that_is_not_the_admitted_count_is_a_difference():
    """FALSIFIER: compare nothing and "all four" against three parties drafts three in silence."""
    made = order.plan(_req("SROGs to all four defendants."), _admitted())
    assert made["ending"] == order.PLANNED and len(made["lines"]) == 3
    assert made["differences"] == [{"code": order.STATED_COUNT_DIFFERS, "stated": 4, "admitted": 3}]
    assert "Your request says four defendants; the complaint's first page names three." in order.reply_lines(made)


def test_a_stated_number_equal_to_the_admitted_count_is_no_difference():
    made = order.plan(_req("SROGs to the three defendants."), _admitted())
    assert made["differences"] == [] and made["stated_count"] == [3]


# -- the endings ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Please prepare SROGs to each defendant still in the action.",
        "Send SROGs to the defense.",
        "SROGs to both defendants.",
        "SROGs to Alpha Example Corp only.",
    ],
)
def test_a_many_party_scope_with_no_admitted_list_is_held(text):
    """FALSIFIER: let a many-party request with no list run as today and it drafts on a guess."""
    made = order.plan(_req(text, record=("Alpha Example Corp",)), None)
    assert made["ending"] == order.SCOPE_WITHOUT_PARTIES and made["lines"] == [] and made["parties"] == []


def test_two_record_parties_named_with_no_admitted_list_is_held():
    """More than one name is many parties: the record's names, read the shared way."""
    made = order.plan(
        _req("SROGs to Alpha Example Corp and Beta Example LLC.", ("Alpha Example Corp", "Beta Example LLC")), None
    )
    assert made["ending"] == order.SCOPE_WITHOUT_PARTIES


def test_not_planned_only_when_code_reads_one_party_and_one_kind():
    """FALSIFIER: end not_planned whenever no list is admitted and a two-defendant matter runs as one."""
    one = order.plan(_req("SROGs to the defendant.", ("Alpha Example Corp",)), None)
    assert one["ending"] == order.NOT_PLANNED and one["lines"] == []
    unread = order.plan(_req("SROGs to the defendant.", ("Alpha Example Corp", "Beta Example LLC")), None)
    assert unread["ending"] == order.PARTIES_UNREAD
    assert order.plan(_req("SROGs to the defendant."), None)["ending"] == order.PARTIES_UNREAD
    block_one = order.plan(_req("SROGs to the defendant."), _admitted("DELTA EXAMPLE, an individual"))
    assert block_one["ending"] == order.NOT_PLANNED and [p["name_as_printed"] for p in block_one["parties"]] == [
        "DELTA EXAMPLE"
    ]


def test_a_kind_served_on_no_party_is_not_planned():
    assert order.plan(_req("A memo on the statute.", takes_party=False), None)["ending"] == order.NOT_PLANNED


def test_every_defendant_on_the_admitted_block_is_one_line_each_in_the_blocks_order():
    made = order.plan(_req("Please prepare SROGs to each defendant still in the action."), _admitted())
    assert made["ending"] == order.PLANNED
    assert [p["name_as_printed"] for p in made["parties"]] == THREE
    assert [(ln["n"], ln["to_party"], ln["sets"]) for ln in made["lines"]] == [
        (1, "p1", ["special_interrogatories"]), (2, "p2", ["special_interrogatories"]), (3, "p3", ["special_interrogatories"])]  # fmt: skip
    assert made["parties"][0]["source"] == {
        "file_id": "f1",
        "sha256": "a" * 64,
        "page": 1,
        "quote": f"v. {BLOCK}, Defendants.",
    }
    assert order.covered(made) == "This covers: 1. ALPHA EXAMPLE CORP; 2. BETA EXAMPLE LLC; 3. GAMMA EXAMPLE DISTRICT."


def test_one_named_party_of_several_on_the_block_is_not_planned():
    made = order.plan(_req("SROGs to Beta Example LLC."), _admitted())
    assert made["ending"] == order.NOT_PLANNED and [p["name_as_printed"] for p in made["parties"]] == [
        "BETA EXAMPLE LLC"
    ]


def test_the_shared_party_rules_stopping_on_the_admitted_block_hold_the_order():
    """A near miss against the admitted block is the old rule's stop: held, never a guess."""
    made = order.plan(_req("SROGs to Alpha Example Corporation Group and Gamma Example Dist."), _admitted())
    assert made["ending"] == order.PARTY_UNKNOWN and made["lines"] == [] and made["why"]


def test_a_surname_first_block_is_named_given_first_and_planned_as_printed():
    made = order.plan(_req("SROGs to Orson Quillfeather and Petra Marrowdale."), _admitted(PEOPLE))
    assert [p["name_as_printed"] for p in made["parties"]] == ["QUILLFEATHER, ORSON", "MARROWDALE, PETRA"]
    assert [p["short_name"] for p in made["parties"]] == ["ORSON QUILLFEATHER", "PETRA MARROWDALE"]


# -- the firm's own party records ---------------------------------------------------------------------------


def test_the_records_are_cross_checked_and_never_change_the_order():
    """FALSIFIER: drop the cross-check and a defendant the records lack (or a record party the caption lacks)
    is not said; let it change the order and a party is dropped on a stale record."""
    record = ("Alpha Example Corp", "Beta Example LLC", "Omega Example Inc")
    made = order.plan(_req("SROGs to each defendant."), _admitted())
    assert len(made["lines"]) == 3
    made = order.plan(_req("SROGs to each defendant.", record), _admitted())
    assert [p["name_as_printed"] for p in made["parties"]] == THREE  # the block decides, never the record
    assert made["differences"] == [
        {"code": order.PARTY_NOT_IN_RECORDS, "party": "GAMMA EXAMPLE DISTRICT"},
        {"code": order.RECORD_PARTY_NOT_IN_CAPTION, "record": "Omega Example Inc"},
    ]
    assert [p["record_match"] for p in made["parties"]] == ["Alpha Example Corp", "Beta Example LLC", None]
    lines = order.reply_lines(made)
    assert lines[1].startswith("The complaint's first page names GAMMA EXAMPLE DISTRICT, who is not among")
    assert lines[2].startswith("The matter's records list Omega Example Inc as a party")


def test_a_surname_record_matches_its_caption_person():
    """Smokeball labels a person by surname: the shared ``same`` rule finds them on the block."""
    made = order.plan(_req("SROGs to each defendant.", ("Quillfeather", "Marrowdale")), _admitted(PEOPLE))
    assert made["differences"] == []


def test_the_cross_check_compares_the_whole_block_even_when_the_order_covers_one_party():
    made = order.plan(
        _req("SROGs to Beta Example LLC.", ("Alpha Example Corp", "Beta Example LLC", "Gamma Example District")),
        _admitted(),
    )
    assert made["ending"] == order.NOT_PLANNED and made["differences"] == []


def test_every_difference_code_has_a_sentence_and_no_dash():
    samples = [
        {"code": order.STATED_COUNT_DIFFERS, "stated": 12, "admitted": 1},
        {"code": order.PARTY_NOT_IN_RECORDS, "party": "X"},
        {"code": order.RECORD_PARTY_NOT_IN_CAPTION, "record": "Y"},
    ]
    assert {d["code"] for d in samples} == set(order.DIFFERENCES)
    said = [order.difference_line(d) for d in samples]
    assert said[0] == "Your request says 12 defendants; the complaint's first page names one."
    assert not any("—" in s or "–" in s for s in said)
    with pytest.raises(ValueError):
        order.difference_line({"code": "other"})
