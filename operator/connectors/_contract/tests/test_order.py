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


def _req(text: str, record: tuple[str, ...] = (), takes_party: bool = True, **more) -> order.Request:
    return order.Request(
        ref="r1", text=text, text_sha256="b" * 64, kind="discovery_set", matter="24-0001",
        takes_party=takes_party, sets=("special_interrogatories",), record=record, **more,
    )  # fmt: skip


# -- a stated number --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, want",
    [
        ("Please send RFAs to all four defendants.", [4]),
        ("Discovery to both defendants please.", [2]),
        ("Serve the three defendants.", [3]),
        ("Serve 2 named defendants.", [2]),
        ("Prepare all three sets for the City.", []),  # sets, not parties
        ("Both RFAs and SROGs to the City.", []),  # "both" of sets
        # review, 2026-12-09: a number not tied to "defendants" is no count of defendants
        ("Prepare sets for all three.", []),
        ("Both parties stipulated to a protective order.", []),
        ("Send them to both of them.", []),
        ("The other two were dismissed; serve the remaining defendant.", []),
        ("Draft RFAs to the City.", []),
    ],
)
def test_a_stated_number_of_parties_is_read_and_a_number_of_sets_is_not(text, want):
    """FALSIFIER: count "parties", "them" or a bare "all three" and a set count or a stipulation reads as a
    number of defendants."""
    assert order.stated_counts(text) == want


@pytest.mark.parametrize(
    "text, stated", [("SROGs to all four defendants.", 4), ("SROGs to the 2 defendants we discussed.", 2)]
)
def test_a_stated_number_that_is_not_the_admitted_count_holds(text, stated):
    """Review, 2026-12-09: "the 2 defendants we discussed" against three planned every defendant.
    FALSIFIER: let a differing number plan with a reply line and two of three are drafted for three."""
    made = order.plan(_req(text), _admitted())
    assert made["ending"] == order.STATED_COUNT_DIFFERS and made["lines"] == []
    assert made["differences"] == [{"code": order.STATED_COUNT_DIFFERS, "stated": stated, "admitted": 3}]
    assert order.difference_line(made["differences"][0]).startswith(
        f"Your request says {order._words_of(stated)} defendants"
    )


@pytest.mark.parametrize(
    "text",
    [
        "Please prepare SROGs to the remaining defendant; the other two were dismissed.",
        "Please prepare SROGs to the remaining defendant; the other two defendants were dismissed.",
        "SROGs to the defendant. Both parties stipulated to a protective order.",
        "SROGs please, all three.",
    ],
)
def test_words_that_are_no_count_of_defendants_never_plan_every_defendant(text):
    """Review, 2026-12-09: each of these planned every defendant. FALSIFIER: count "parties" or a bare
    "all three", or blank no "Both parties", and all three are drafted."""
    made = order.plan(_req(text), _admitted())
    assert made["ending"] in order.HELD and made["lines"] == []


def test_a_stated_number_never_skips_the_shared_stops():
    """FALSIFIER: take a stated number as every defendant before the shared rules and a near miss, an only
    line or "the defense" for our own side plans every defendant."""
    near = order.plan(_req("SROGs to the three defendants. The Gamma Example Board wrote."), _admitted())
    assert near["ending"] == order.PARTY_UNKNOWN
    only = order.plan(_req("SROGs to the three defendants, to Beta Example LLC only."), _admitted())
    assert [p["name_as_printed"] for p in only["parties"]] == [] and only["ending"] == order.STATED_COUNT_DIFFERS


def test_a_short_block_ending_et_al_is_never_every_defendant():
    """Review: _every compared the block with itself, so "ALPHA CORP, et al." passed as all of them. The
    block code admits never carries "et al." (block.py); a number of defendants is held to the count."""
    made = order.plan(_req("SROGs to all three defendants."), _admitted("ALPHA EXAMPLE CORP"))
    assert made["ending"] == order.STATED_COUNT_DIFFERS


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
        "SROGs to Alpha Corp and Beta LLC.",  # review: two names in the words, one record party
        "SROGs to Orson Quillfeather and Petra Marrowdale.",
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


def test_capitals_outside_the_sending_words_count_no_names():
    assert order.names_in_words("Thanks. Monday Morning works. SROGs to Alpha Example Corp.") == 1
    assert order.names_in_words("SROGs to the defendant and me.") == 0
    made = order.plan(_req("Per Judge Example Smith, SROGs to the defendant.", ("Alpha Example Corp",)), None)
    assert made["ending"] == order.NOT_PLANNED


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


def test_a_block_that_does_not_split_cleanly_says_nothing_about_the_records():
    """Review: the cross-check called printed parties missing when the block did not split. FALSIFIER: cross
    check the planned names of an unsplit block and the firm is told a printed party is not in the records."""
    block = "ALPHA EXAMPLE CORP, BETA EXAMPLE LLC, STATE OF CA, and DOES 1 - 100"
    made = order.plan(
        _req("SROGs to Alpha Example Corp and Beta Example LLC.", ("Alpha Example Corp",)), _admitted(block)
    )
    assert made["ending"] == order.PLANNED and made["differences"] == []


def test_our_own_client_is_never_a_party_the_order_covers():
    """Review: our client defends, and the plan covered our client. FALSIFIER: drop the client removal."""
    made = order.plan(_req("SROGs to each defendant.", ("Alpha Example Corp", "Gamma Example District"), ours_defend=True,
                           clients=("Beta Example LLC",)), _admitted())  # fmt: skip
    assert [p["name_as_printed"] for p in made["parties"]] == ["ALPHA EXAMPLE CORP", "GAMMA EXAMPLE DISTRICT"]
    assert made["differences"] == []  # our client is not "missing from the other side's records"
    lost = order.plan(_req("SROGs to each defendant.", ours_defend=True, clients=("Omega Example",)), _admitted())
    assert lost["ending"] == order.PARTY_UNKNOWN  # our client defends and is not on the block: never a guess


def test_a_name_still_carrying_a_stray_number_holds():
    """Review: layout text left line numbers in names ("BETA 10 LLC"). FALSIFIER: admit the name as cut."""
    made = order.plan(
        _req("SROGs to each defendant."), _admitted("ALPHA EXAMPLE CORP; BETA 10 EXAMPLE LLC; and DOES 1 to 5")
    )
    assert made["ending"] == order.PARTY_UNKNOWN


def test_a_doe_amendment_adds_its_defendant_and_an_unread_one_holds():
    made = order.plan(_req("SROGs to each defendant."), _admitted())
    added = order.plan(_req("SROGs to each defendant.", doe_names=("DELTA EXAMPLE INC",)), _admitted())
    assert [p["name_as_printed"] for p in added["parties"]] == [*THREE, "DELTA EXAMPLE INC"]
    assert len(made["parties"]) == 3
    named = order.plan(_req("SROGs to Delta Example Inc.", doe_names=("DELTA EXAMPLE INC",)), _admitted())
    assert [p["name_as_printed"] for p in named["parties"]] == ["DELTA EXAMPLE INC"]
    assert (
        order.plan(_req("SROGs to each defendant.", doe_unread=True), _admitted())["ending"]
        == order.DOE_AMENDMENT_UNREAD
    )


def test_a_dismissal_on_file_never_drops_a_party_and_is_named_in_the_reply():
    made = order.plan(
        _req("SROGs to each defendant still in the action.", dismissals=("Request for Dismissal.pdf",)), _admitted()
    )
    assert len(made["lines"]) == 3
    assert order.reply_lines(made)[-1] == (
        "The matter's file holds Request for Dismissal.pdf, a dismissal paper; this covers every defendant the complaint names.")  # fmt: skip


def test_every_difference_code_has_a_sentence_and_no_dash():
    samples = [
        {"code": order.STATED_COUNT_DIFFERS, "stated": 12, "admitted": 1},
        {"code": order.PARTY_NOT_IN_RECORDS, "party": "X"},
        {"code": order.RECORD_PARTY_NOT_IN_CAPTION, "record": "Y"},
        {"code": order.DISMISSAL_ON_FILE, "file": "Z.pdf"},
    ]
    assert {d["code"] for d in samples} == set(order.DIFFERENCES)
    said = [order.difference_line(d) for d in samples]
    assert said[0] == "Your request says 12 defendants; the complaint's first page names one."
    assert not any("—" in s or "–" in s for s in said)
    with pytest.raises(ValueError):
        order.difference_line({"code": "other"})
