"""The request planner's safety lines (records_contract.order): code checks an agent's read; it decides no case.

Each row is an answer an agent could return. A correct one passes; a wrong quote, a dropped defendant, our own
client covered, or a stated number that is not the count each fails its check. Invented names throughout.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from records_contract import order, order_rules

CAPTION = (
    "OMEGA EXAMPLE, an individual, Plaintiff, v. ALPHA EXAMPLE CORP, a corporation; BETA EXAMPLE LLC; "
    "GAMMA EXAMPLE DISTRICT, a public entity; and DOES 1 through 50, inclusive, Defendants."
)
BLOCK = (
    "v. ALPHA EXAMPLE CORP, a corporation; BETA EXAMPLE LLC; GAMMA EXAMPLE DISTRICT, a public entity; "
    "and DOES 1 through 50, inclusive, Defendants."
)
PAGES = {
    "c1": [f"SUPERIOR COURT\n{CAPTION}\nCase No. 24-0001\nCOMPLAINT", "1. Defendant ALPHA EXAMPLE CORP owns the lot."],
    "d1": ["REQUEST FOR DISMISSAL\nDismissal of GAMMA EXAMPLE DISTRICT only, with prejudice, entered 11/02/2026."],
    "e1": [
        "Email: Re: Omega v. Alpha\nFrom: defense@example.test\n\nAttached is the request for dismissal of BETA "
        "EXAMPLE LLC, signed by both sides. We will file it once the settlement check clears."
    ],
    "p2": ["3. Defendant BETA EXAMPLE LLC was the driver of the van; ALPHA EXAMPLE CORP owned it."],
}
REQUEST = "Please prepare special interrogatories to each defendant still in the action. Thanks"
THREE = ["ALPHA EXAMPLE CORP", "BETA EXAMPLE LLC", "GAMMA EXAMPLE DISTRICT"]
SROGS = "special_interrogatories"


def _facts(record: tuple[str, ...] = (), clients: tuple[str, ...] = ("Omega Example",), request: str = REQUEST,
           max_lines: int = 30, emails: tuple[str, ...] = ()) -> order.Facts:  # fmt: skip
    return order.Facts(
        request=request, pages=PAGES, sha256={k: k * 32 for k in PAGES}, record=record, clients=clients,
        set_types=(SROGS, "requests_for_admission", "requests_for_production"), max_lines=max_lines,
        roles=("driver", "owner", "employer"), emails=emails,
    )  # fmt: skip


def _cite(name: str) -> dict[str, Any]:
    return {"name": name, "file_id": "c1", "page": 1, "quote": name}


def _answer(**more: Any) -> dict[str, Any]:
    base = {
        "complaint": {"file_id": "c1", "page": 1, "quote": BLOCK},
        "caption_names": list(THREE),
        "defendants": [_cite(n) for n in THREE],
        "our_client": [{"name": "Omega Example"}],
        "scope": {
            "parties": "all",
            "set_types": [SROGS],
            "quote": "to each defendant still in the action",
            "stated_count": None,
        },  # fmt: skip
        "excluded": [],
        "dismissals": [],
        "doe_amendments": [],
        "unsure": [],
    }
    base.update(copy.deepcopy(more))
    return base


REQ = order.Request(ref="r1", text_sha256="b" * 64, kind="discovery_set", matter="24-0001")


def test_a_correct_answer_passes_and_plans_one_line_per_party_and_set_type():
    made = order.build(REQ, _answer(scope={**_answer()["scope"], "set_types": [SROGS, "requests_for_admission"]}),
                       _facts(record=("Alpha Example Corp", "Beta Example LLC", "Gamma Example District")))  # fmt: skip
    assert made["ending"] == order.PLANNED and made["problems"] == []
    assert [(ln["to_party"], ln["set_type"]) for ln in made["lines"]] == [
        ("p1", SROGS), ("p1", "requests_for_admission"), ("p2", SROGS), ("p2", "requests_for_admission"),
        ("p3", SROGS), ("p3", "requests_for_admission")]  # fmt: skip
    assert made["parties"][0]["source"] == {
        "file_id": "c1",
        "page": 1,
        "quote": "ALPHA EXAMPLE CORP",
        "sha256": "c1" * 32,
    }
    assert order.reply_lines(made) == [
        "This covers: 1. ALPHA EXAMPLE CORP; 2. BETA EXAMPLE LLC; 3. GAMMA EXAMPLE DISTRICT."
    ]


# -- (a) every quote on its cited page ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "wrong",
    [
        {"complaint": {"file_id": "c1", "page": 1, "quote": BLOCK.replace("BETA", "BETTA")}},  # not as printed
        {"complaint": {"file_id": "c1", "page": 2, "quote": BLOCK}},  # another page
        {"complaint": {"file_id": "zz", "page": 1, "quote": BLOCK}},  # a file code never opened
        {"defendants": [_cite("ALPHA EXAMPLE CORP"), _cite("BETA EXAMPLE LLC"),
                        {"name": "GAMMA EXAMPLE DISTRICT", "file_id": "c1", "page": 1, "quote": "ALPHA EXAMPLE CORP"}]},
        {"caption_names": [*THREE, "DELTA EXAMPLE INC"]},  # a caption name the caption does not print
        {"scope": {"parties": "all", "set_types": [SROGS], "quote": "to every defendant", "stated_count": None}},
    ],
)  # fmt: skip
def test_a_wrong_quote_fails_its_check(wrong):
    """FALSIFIER: trust a quote unread and a name the papers never print is served."""
    made = order.build(REQ, _answer(**wrong), _facts())
    assert made["ending"] == order.CHECK_FAILED and order.QUOTE_NOT_FOUND in made["problems"] and made["lines"] == []


# -- (b) no party dropped in silence -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "wrong, record",
    [
        ({"defendants": [_cite("ALPHA EXAMPLE CORP"), _cite("BETA EXAMPLE LLC")]}, ()),  # a caption name dropped
        ({"defendants": [_cite(n) for n in THREE]}, ("Alpha Example Corp", "Delta Example Inc")),  # a record party
        ({"doe_amendments": [{"name": "DELTA EXAMPLE INC", "file_id": "c1", "page": 2, "quote": "ALPHA EXAMPLE CORP owns"}]}, ()),
        ({"excluded": [{"name": "GAMMA EXAMPLE DISTRICT", "reason": "gone"}]}, ()),  # a reason the reply has no words for
    ],
)  # fmt: skip
def test_a_dropped_defendant_fails_its_check(wrong, record):
    """FALSIFIER: plan only what the read lists and a defendant the caption or the records name is never served
    and never mentioned."""
    made = order.build(REQ, _answer(**wrong), _facts(record=record))
    assert made["ending"] == order.CHECK_FAILED and order.PARTY_DROPPED in made["problems"]


#: The second read of each dismissal (two reads, design of #4611): the same act on the same words as read A.
SECONDS = {
    "GAMMA EXAMPLE DISTRICT": {"quote": "Dismissal of GAMMA EXAMPLE DISTRICT only, with prejudice", "act":
                               "request_for_dismissal", "signed_quote": None, "filed_quote": None},
    "BETA EXAMPLE LLC": {"quote": "Attached is the request for dismissal of BETA EXAMPLE LLC, signed by both sides.",
                         "act": "request_for_dismissal", "signed_quote": None, "filed_quote": None},
}  # fmt: skip


def test_a_party_left_out_with_its_reason_is_said_in_the_reply():
    dismissed = {"name": "GAMMA EXAMPLE DISTRICT", "reason": "dismissed", "file_id": "d1", "page": 1,
                 "quote": "Dismissal of GAMMA EXAMPLE DISTRICT only", "filed_quote": "entered 11/02/2026",
                 "act": "request_for_dismissal", "effect": "dismisses"}  # fmt: skip
    made = order.build(REQ, _answer(excluded=[dismissed]), _facts(), SECONDS)
    assert made["ending"] == order.PLANNED and len(made["lines"]) == 2
    assert (
        order.reply_lines(made)[-1]
        == "Not covered: GAMMA EXAMPLE DISTRICT, because the court file shows a dismissal for them."
    )
    unquoted = order.build(REQ, _answer(excluded=[{**dismissed, "quote": "Dismissal of everyone"}]), _facts(), SECONDS)
    assert order.QUOTE_NOT_FOUND in unquoted["problems"]  # a dismissal must be on its page
    # With no second read the dismissal is never believed: its filing could not be confirmed, so the party is
    # planned with that note, never left out (addendum B1), on a general ask too.
    alone = order.build(REQ, _answer(excluded=[dismissed]), _facts())
    assert alone["excluded"] == [] and "GAMMA EXAMPLE DISTRICT" in [p["name_as_printed"] for p in alone["parties"]]
    assert alone["notes"] == [order_rules.FILED_UNKNOWN_NOTE.format(name="GAMMA EXAMPLE DISTRICT")]
    # The note states only what holds whenever a dismissal is not confirmed (one read's claim, a request or an
    # order, filed or not): never that a request for dismissal is in the file (re-review of #4611, finding 50).
    assert alone["notes"] == [
        "A possible dismissal of GAMMA EXAMPLE DISTRICT was found in the file and could not be confirmed, so sets "
        "were prepared for GAMMA EXAMPLE DISTRICT."
    ]
    # The page prints the clerk's entry with its date ("entered 11/02/2026"): when only the second read quotes it,
    # the mark still verifies and the dismissal is filed; when neither read quotes a mark, its filing is unknown.
    gamma = {**SECONDS["GAMMA EXAMPLE DISTRICT"], "filed_quote": "entered 11/02/2026"}
    unquoted_mark = order.build(
        REQ, _answer(excluded=[{**dismissed, "filed_quote": None}]), _facts(), {**SECONDS, dismissed["name"]: gamma}
    )
    assert unquoted_mark["excluded"] == [{"name": "GAMMA EXAMPLE DISTRICT", "reason": "dismissed"}]
    no_mark = order.build(REQ, _answer(excluded=[{**dismissed, "filed_quote": None}]), _facts(), SECONDS)
    assert no_mark["excluded"] == [] and len(no_mark["parties"]) == 3  # not confirmed: planned, with the note
    # The reads naming different acts confirm nothing either.
    other = {**SECONDS, dismissed["name"]: {**gamma, "act": "court_order"}}
    differ = order.build(REQ, _answer(excluded=[dismissed]), _facts(), other)
    assert differ["excluded"] == [] and differ["notes"] == alone["notes"]


def test_a_dismissal_known_only_from_an_email_leaves_the_party_out_with_its_quote():
    """FALSIFIER: read filed papers only and a defendant whose signed dismissal is still unfiled is served."""
    unfiled = {"name": "BETA EXAMPLE LLC", "reason": "dismissal_unfiled", "file_id": "e1", "page": 1,
               "quote": "request for dismissal of BETA EXAMPLE LLC, signed by both sides",
               "act": "request_for_dismissal", "effect": "filed_said_no"}  # fmt: skip
    made = order.build(REQ, _answer(excluded=[unfiled]), _facts(), SECONDS)
    assert made["ending"] == order.PLANNED and [p["name_as_printed"] for p in made["parties"]] == [
        "ALPHA EXAMPLE CORP",
        "GAMMA EXAMPLE DISTRICT",
    ]
    assert made["excluded"] == [{"name": "BETA EXAMPLE LLC", "reason": "dismissal_unfiled"}]
    assert order.reply_lines(made)[-1] == (
        "Not covered: BETA EXAMPLE LLC, because a dismissal of them has been signed and is not yet filed."
    )
    for bad in ({**unfiled, "quote": "BETA EXAMPLE LLC was dismissed"}, {k: v for k, v in unfiled.items()
                                                                         if k != "quote"}):  # fmt: skip
        held = order.build(REQ, _answer(excluded=[bad]), _facts(), SECONDS)
        assert held["ending"] == order.CHECK_FAILED and held["problems"] == [order.QUOTE_NOT_FOUND]
    # Read A must say the words call it unfiled: without that, its filing is unknown, never unfiled, and the
    # party is planned with the "could not be confirmed" note.
    said = order.build(REQ, _answer(excluded=[{**unfiled, "effect": "dismisses"}]), _facts(), SECONDS)
    assert said["excluded"] == [] and said["notes"] == [order_rules.FILED_UNKNOWN_NOTE.format(name="BETA EXAMPLE LLC")]
    # The second read finds no dismissing sentence: the claim is dropped and BETA planned, nobody asked.
    none = {"BETA EXAMPLE LLC": {"quote": None, "act": "none"}}
    dropped = order.build(REQ, _answer(excluded=[unfiled]), _facts(), none)
    assert dropped["excluded"] == [] and dropped["dismissals_dropped"] == 1 and len(dropped["parties"]) == 3


def _roled(value: str, quote: str = "BETA EXAMPLE LLC was the driver of the van", **cite: Any) -> dict[str, Any]:
    beta = {**_cite("BETA EXAMPLE LLC"), "role": {"value": value, "file_id": "p2", "page": 1, "quote": quote, **cite}}
    return _answer(defendants=[_cite("ALPHA EXAMPLE CORP"), beta, _cite("GAMMA EXAMPLE DISTRICT")])


def test_a_role_from_the_kinds_list_with_its_quote_is_carried_on_the_party():
    made = order.build(REQ, _roled("driver"), _facts())
    assert made["ending"] == order.PLANNED and made["parties"][0]["role"] is None
    driver = {"value": "driver", "file_id": "p2", "page": 1, "quote": "BETA EXAMPLE LLC was the driver of the van",
              "sha256": "p2" * 32}  # fmt: skip
    assert made["parties"][1]["role"] == driver and made["parties"][1]["roles"] == [driver]
    assert made["roles_dropped"] == []


@pytest.mark.parametrize(
    "answer, why",
    [
        (_roled("driver", quote=""), "quote_not_found"),  # no quote
        (_roled("driver", quote="BETA EXAMPLE LLC drove"), "quote_not_found"),  # not on its page
        (_roled("driver", page=2), "quote_not_found"),  # a page the file lacks
        (_roled("passenger"), "not_a_role"),  # not on the kind's list
        (_roled("owner"), "role_word_missing"),  # on its page, but no word of that role sits with this party
        (_answer(defendants=[{**_cite("BETA EXAMPLE LLC"), "role": "driver"}, _cite("ALPHA EXAMPLE CORP"),
                             _cite("GAMMA EXAMPLE DISTRICT")]), "not_a_role"),  # a bare word, no source
    ],
)  # fmt: skip
def test_a_role_with_no_quote_or_not_on_the_list_is_dropped_never_carried_never_failed(answer, why):
    """FALSIFIER: take the read's role unchecked and a set goes to "the driver" on the agent's word alone. Design
    D (b): a bad role is dropped and counted, never a failed check that holds the request."""
    made = order.build(REQ, answer, _facts())
    assert made["ending"] == order.PLANNED and made["problems"] == []
    assert all(p["role"] is None and p["roles"] == [] for p in made["parties"])
    assert [(x["party"], x["why"]) for x in made["roles_dropped"]] == [("BETA EXAMPLE LLC", why)]


def test_no_role_is_accepted_where_the_kind_declares_none():
    facts = order.Facts(**{**_facts().__dict__, "roles": ()})
    made = order.build(REQ, _roled("driver"), facts)
    assert made["problems"] == [] and made["parties"][1]["roles"] == []
    assert made["roles_dropped"] == [{"party": "BETA EXAMPLE LLC", "value": "driver", "why": "not_a_role"}]


# -- (c) never our own client ---------------------------------------------------------------------------------


def test_our_own_client_covered_fails_its_check():
    """FALSIFIER: trust the read's scope and our own client is served discovery."""
    made = order.build(REQ, _answer(), _facts(clients=("Beta Example LLC",)))
    assert made["ending"] == order.CHECK_FAILED and order.CLIENT_PLANNED in made["problems"]
    ok = order.build(REQ, _answer(excluded=[{"name": "BETA EXAMPLE LLC", "reason": "our_client"}]),
                     _facts(clients=("Beta Example LLC",)))  # fmt: skip
    assert ok["ending"] == order.PLANNED and len(ok["parties"]) == 2
    assert order.reply_lines(ok)[-1] == "Not covered: BETA EXAMPLE LLC, because they are our client."


# -- (d) a stated number equals the count ---------------------------------------------------------------------


def test_a_stated_number_that_is_not_the_count_fails_its_check():
    """FALSIFIER: draft without comparing and "all four defendants" gets three sets in silence."""
    request = "Please prepare special interrogatories to all four defendants."
    scope = {"parties": "all", "set_types": [SROGS], "quote": "to all four defendants",
             "stated_count": {"n": 4, "quote": "all four defendants"}}  # fmt: skip
    made = order.build(REQ, _answer(scope=scope), _facts(request=request))
    assert made["ending"] == order.CHECK_FAILED and made["problems"] == [order.COUNT_DIFFERS]
    good = {**scope, "stated_count": {"n": 3, "quote": "all four defendants"}}
    assert order.build(REQ, _answer(scope=good), _facts(request=request))["ending"] == order.PLANNED


# -- (e) set types, the cap, and the agent's own doubt ---------------------------------------------------------


def test_an_unknown_or_repeated_set_type_fails_and_the_cap_and_doubt_hold():
    bad = order.build(REQ, _answer(scope={**_answer()["scope"], "set_types": ["form_interrogatories"]}), _facts())
    assert bad["problems"] == [order.SET_TYPE_UNKNOWN]
    twice = order.build(REQ, _answer(scope={**_answer()["scope"], "set_types": [SROGS, SROGS]}), _facts())
    assert twice["problems"] == [order.SET_TYPE_UNKNOWN]
    assert order.build(REQ, _answer(), _facts(max_lines=2))["ending"] == order.TOO_MANY_LINES
    assert order.build(REQ, _answer(unsure=["whether BETA was dismissed"]), _facts())["ending"] == order.AGENT_UNSURE


def test_a_malformed_answer_fails_its_shape_check():
    assert order.build(REQ, {"complaint": {}}, _facts())["problems"] == [order.SHAPE]
    assert order.build(REQ, _answer(scope={"parties": 3}), _facts())["problems"] == [order.SHAPE]


def test_one_named_party_is_not_planned_and_the_rest_are_said():
    scope = {"parties": ["Beta Example LLC"], "set_types": [SROGS], "quote": "to each defendant", "stated_count": None}
    left = [{"name": n, "reason": "not_requested"} for n in ("ALPHA EXAMPLE CORP", "GAMMA EXAMPLE DISTRICT")]
    made = order.build(REQ, _answer(scope=scope, excluded=left), _facts())
    assert made["ending"] == order.NOT_PLANNED and [p["name_as_printed"] for p in made["parties"]] == [
        "BETA EXAMPLE LLC"
    ]
    assert len(order.reply_lines(made)) == 3


def test_a_record_surname_names_its_caption_person():
    assert order.same("Quillfeather", "QUILLFEATHER, ORSON") and order.same("Jane Doe", "DOE, JANE")
    assert not order.same("Alpha Example Corp", "Beta Example LLC")
    assert order.spellings("DOE, JANE") == ["DOE, JANE", "JANE DOE"]


def test_the_reply_words_carry_no_dash():
    assert not any("—" in s or "–" in s for s in order.REASONS.values())


def test_a_delivery_records_reply_lines_are_only_ones_reply_lines_can_write():
    """The seat relays a planned job's reply lines (jobs/drafting/deliver_by_smd.py): only the fixed words."""
    good = ["This covers: 1. ALPHA EXAMPLE CORP; 2. GAMMA EXAMPLE DISTRICT.",
            f"Not covered: BETA EXAMPLE LLC, because {order.REASONS['dismissed']}."]  # fmt: skip
    assert order.checked_reply_lines(good) == good
    for bad in (
        [],
        good[1:],  # no "This covers" first
        [good[0], "Not covered: BETA EXAMPLE LLC, because we felt like it."],  # a reason not on the list
        [good[0], "Please call us about the other defendants."],  # free words
        [good[0] + "\nDear counsel"],  # a line break smuggled in
        "This covers: 1. ALPHA EXAMPLE CORP.",  # not a list
    ):
        with pytest.raises(ValueError):
            order.checked_reply_lines(bad)


# -- the caption read and a party's kind, for the court's form interrogatories (2026-12-13) -------------------
#
# Both optional and outside ANSWER_KEYS: an answer of briefs v2 passes as before. Each value is kept verified
# only when its quote is on its cited page and holds the value; an unverified value is kept unverified (the
# form that would print it holds) and never fails the order.


def _case(**fields: Any) -> dict[str, Any]:
    return {k: {"value": v[0], "file_id": "c1", "page": v[1], "quote": v[2]} for k, v in fields.items()}


def test_the_caption_read_is_kept_verified_only_where_its_page_holds_it_and_never_fails_the_order():
    case = _case(
        county=("EXAMPLE", 1, "SUPERIOR COURT"),  # the quote is on the page, but does not hold the value
        case_number=("24-0001", 1, "Case No. 24-0001"),
        plaintiff_first=("OMEGA EXAMPLE", 1, "OMEGA EXAMPLE, an individual, Plaintiff"),
        case_class=("other", 2, "owns the lot"),
    )
    made = order.build(REQ, _answer(case=case), _facts())
    assert made["ending"] == order.PLANNED and made["problems"] == []
    assert {k: v["verified"] for k, v in made["case"].items()} == {
        "county": False, "case_number": True, "plaintiff_first": True, "case_class": True,
    }  # fmt: skip
    assert "sha256" in made["case"]["case_number"] and "file_id" not in made["case"]["county"]
    assert made["caption"] == {"first_defendant": "ALPHA EXAMPLE CORP", "names": 3}
    # A kind of case off the list, or a quote on no page, is unverified; an answer with no case read has none.
    odd = order.case_of(_case(case_class=("premises", 2, "owns the lot"), case_number=("24-0001", 9, "x")), _facts())
    assert odd["case_class"]["verified"] is False and odd["case_number"]["verified"] is False
    assert order.build(REQ, _answer(), _facts())["case"] == {}


def test_a_defendants_kind_is_kept_only_from_the_list_and_its_page():
    def kind(value: str, quote: str) -> dict[str, Any]:
        return {"value": value, "file_id": "c1", "page": 1, "quote": quote}

    company = {**_cite("ALPHA EXAMPLE CORP"), "kind": kind("company", "a corporation")}
    unprinted = {**_cite("BETA EXAMPLE LLC"), "kind": kind("company", "not printed anywhere")}
    off_list = {**_cite("GAMMA EXAMPLE DISTRICT"), "kind": kind("public entity", "a public entity")}
    made = order.build(REQ, _answer(defendants=[company, unprinted, off_list]), _facts())
    assert made["ending"] == order.PLANNED and made["problems"] == []
    assert [p["kind"] for p in made["parties"]] == ["company", None, None]


# -- the v4 read: one entry per set the words mention, carried as given; one rule for a name (2026-12-13) --------


def _v4(sets: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    answer = _answer(**{"sets": sets, "general": None, "answer_mode": None, **more})
    answer["scope"] = {k: v for k, v in answer["scope"].items() if k != "set_types"}
    return answer


def _set(set_type: str, **more: Any) -> dict[str, Any]:
    return {"set_type": set_type, "for": None, "for_quote": None, "not_for": None, "not_for_quote": None, **more}


def test_a_v4_read_is_carried_as_given_and_its_lines_are_the_kinds_decision():
    """The order never decides which sets a party gets from a v4 read: it checks the set types, carries the
    read normalised, and leaves the lines to the kind (packs/law_ca/documents/sets_decided.py)."""
    asked = _set(SROGS, **{"for": "all", "for_quote": "special interrogatories to each"})
    made = order.build(REQ, _v4([asked]), _facts())
    assert made["v"] == order.SCHEMA == 3 and made["ending"] == order.PLANNED and made["lines"] == []
    assert made["read"] == {"sets": [asked], "general": None, "answer_mode": None}
    assert made["ambiguous"] == [] and len(made["parties"]) == 3
    assert order.reply_lines(made)[0].startswith("This covers: 1. ALPHA EXAMPLE CORP")
    # A request naming no set: no entry, a general ask; the cap is checked on every set the kind makes.
    general = order.build(REQ, _v4([], general={"for": "all", "quote": "each defendant"}), _facts(max_lines=8))
    assert general["ending"] == order.TOO_MANY_LINES  # 3 parties x 3 sets > 8
    assert order.build(REQ, _v4([_set("special_rogs")]), _facts())["problems"] == [order.SET_TYPE_UNKNOWN]
    assert order.build(REQ, _v4([_set(SROGS), _set(SROGS)]), _facts())["problems"] == [order.SET_TYPE_UNKNOWN]
    assert order.build(REQ, _v4([_set(SROGS, **{"for": 3})]), _facts())["problems"] == [order.SHAPE]
    # A v3 read is built as before (its lines), with no read carried.
    assert order.build(REQ, _answer(), _facts())["read"] is None


def test_planner_values_are_normalised():
    """p3 G, H, I, J: a quote across a line break or with a curly apostrophe is still the firm's words; "All"
    is "all"; "" is none. A wrong shape is None (the planner's run goes once more), never a question."""
    assert order.quoted("Please send FROGs to both defendants.", "Please send FROGs\nto both defendants.")
    assert order.quoted("Send FROG's to both defendants.", "Send FROG\u2019s to both defendants.")
    assert order.quoted("send frogs \u2013 both", "Send FROGs - both, thanks")
    assert not order.quoted("Send FROGs to Acme.", "Send FROGs to both defendants.")
    assert not order.quoted("", "anything") and not order.quoted(None, "anything")
    read = order.read_of(
        {"sets": [{"set_type": " form_interrogatories ", "for": "All", "for_quote": "FROGs to everyone",
                   "not_for": "", "not_for_quote": ""},
                  {"set_type": "requests_for_admission", "for": [" Jane  Doe ", "", "ACME"], "not_for": [],
                   "for_quote": "RFAs to Jane Doe and Acme"},
                  {"set_type": "requests_for_production", "for": " ALL ", "not_for": ["all"]}],
         "general": {"for": "", "quote": None}, "answer_mode": " Replaces "})  # fmt: skip
    assert read == {
        "sets": [
            {"set_type": "form_interrogatories", "for": "all", "for_quote": "FROGs to everyone", "not_for": None,
             "not_for_quote": None},
            {"set_type": "requests_for_admission", "for": ["Jane Doe", "ACME"],
             "for_quote": "RFAs to Jane Doe and Acme", "not_for": None, "not_for_quote": None},
            {"set_type": "requests_for_production", "for": "all", "for_quote": None, "not_for": "all",
             "not_for_quote": None},
        ],
        "general": {"for": None, "quote": None},
        "answer_mode": "replaces",
    }  # fmt: skip
    for wrong in (
        {"sets": "all"},
        {"sets": [{"for": "all"}]},
        {"sets": [{"set_type": "x", "for": 3}]},
        {"sets": [{"set_type": "x", "for": ["Doe", 2]}]},
        {"sets": [{"set_type": "x", "for": "everyone"}]},
        {"sets": [{"set_type": "x", "for": ["all", "Doe"]}]},
        {"sets": [], "general": "yes"},
        {"sets": [], "answer_mode": "sometimes"},
        {"sets": [{"set_type": "x", "for_quote": ["a"]}]},
    ):
        assert order.read_of(wrong) is None, wrong  # fmt: skip
    assert order.read_of({"sets": []}) == {"sets": [], "general": None, "answer_mode": None}


TWO_SMITHS = ["JOHN SMITH", "SMITH TRUCKING, INC."]


def test_a_name_two_parties_share_asks_and_a_full_name_settles():
    """p3 D and L: "Smith" fits both and picks neither (the firm is asked); "John Smith" and "Smith Trucking"
    each pick one. Variations the fix was not built from: a name every word of which is in a longer name, a
    "SURNAME, GIVEN" record, and a name that fits nobody."""
    assert order.only("Smith", TWO_SMITHS) is None
    assert order.only("John Smith", TWO_SMITHS) == "JOHN SMITH"
    assert order.only("Smith Trucking", TWO_SMITHS) == "SMITH TRUCKING, INC."
    assert order.only("smith trucking inc", TWO_SMITHS) == "SMITH TRUCKING, INC."
    assert order.only("Jane Doe", ["DOE, JANE", "JANE DOE TRUCKING"]) == "DOE, JANE"  # exact words settle
    assert order.only("Doe", ["DOE, JANE", "DOE, JOHN"]) is None
    assert order.only("Roe", TWO_SMITHS) is None and order.only("", TWO_SMITHS) is None
    assert order.only(None, TWO_SMITHS) is None
    # The same rule for the scope: "Smith" keeps both planned and is ambiguous; a full name plans one.
    pages = {"c1": ["v. JOHN SMITH, an individual; SMITH TRUCKING, INC., a corporation, Defendants."]}
    facts = order.Facts(request="Form rogs to Smith only. RFAs to John Smith.", pages=pages, sha256={"c1": "c" * 64},
                        record=(), clients=(), set_types=(SROGS, "form_interrogatories"), max_lines=30)  # fmt: skip
    base = _answer(complaint={"file_id": "c1", "page": 1, "quote": "v. JOHN SMITH"}, caption_names=[],
                   defendants=[{"name": n, "file_id": "c1", "page": 1, "quote": n} for n in TWO_SMITHS],
                   our_client=[])  # fmt: skip
    vague = {**base, "scope": {"parties": ["Smith"], "set_types": [SROGS], "quote": "to Smith only",
                               "stated_count": None}}  # fmt: skip
    made = order.build(REQ, vague, facts)
    assert made["ambiguous"] == ["Smith"] and [p["name_as_printed"] for p in made["parties"]] == TWO_SMITHS
    full = {**base, "scope": {"parties": ["John Smith"], "set_types": [SROGS], "quote": "to John Smith",
                              "stated_count": None},
            "excluded": [{"name": "SMITH TRUCKING, INC.", "reason": "not_requested"}]}  # fmt: skip
    made = order.build(REQ, full, facts)
    assert made["ambiguous"] == [] and [p["name_as_printed"] for p in made["parties"]] == ["JOHN SMITH"]


# -- the party rules called from the order (design D: records_contract.order_rules) -----------------------------

DOES = "DOES 1 through 50, inclusive"


def test_a_doe_is_never_planned_needs_no_exclusion_and_gets_one_note_never_a_reply_line():
    """FALSIFIER: read Does as parties and "DOES 1 through 50" is dropped in silence, or told "not covered"."""
    pages = {"c1": [f"v. ALPHA EXAMPLE CORP; BETA EXAMPLE LLC; and {DOES} Defendants."]}
    facts = order.Facts(**{**_facts().__dict__, "pages": pages, "sha256": {"c1": "c" * 64}})
    two = [_cite("ALPHA EXAMPLE CORP"), _cite("BETA EXAMPLE LLC")]
    base = _answer(complaint={"file_id": "c1", "page": 1, "quote": "v. ALPHA EXAMPLE CORP"},
                   caption_names=["ALPHA EXAMPLE CORP", "BETA EXAMPLE LLC", DOES], defendants=two)  # fmt: skip
    for variant in (base, _answer(**{**base, "defendants": [*two, _cite(DOES)]}),
                    _answer(**{**base, "excluded": [{"name": DOES, "reason": "not_a_defendant"}]})):  # fmt: skip
        made = order.build(REQ, variant, facts)
        assert made["ending"] == order.PLANNED and made["problems"] == []
        assert [p["name_as_printed"] for p in made["parties"]] == ["ALPHA EXAMPLE CORP", "BETA EXAMPLE LLC"]
        assert made["excluded"] == [] and made["does"] == [DOES]
        assert made["notes"] == ["No set was made for the unnamed Doe defendants."]
        assert order.reply_lines(made) == ["This covers: 1. ALPHA EXAMPLE CORP; 2. BETA EXAMPLE LLC."]
    # A stated count counts named parties only; a person named Doe is an ordinary party.
    counted = _answer(**{**base, "scope": {**base["scope"], "stated_count": {"n": 2, "quote": "each defendant"}}})
    assert order.build(REQ, counted, facts)["problems"] == []
    assert not order.planned(_answer(defendants=[_cite(DOES)], excluded=[]))
    assert order.planned(_answer(defendants=[_cite("DOE, JANE")], excluded=[])) == ["DOE, JANE"]


def test_a_party_holds_two_roles_each_with_its_own_source():
    pages = {**PAGES, "p3": ["4. Defendant ALPHA EXAMPLE CORP owned the van and employed its driver."]}
    facts = order.Facts(**{**_facts().__dict__, "pages": pages, "sha256": {**_facts().sha256, "p3": "3" * 64}})
    alpha = {**_cite("ALPHA EXAMPLE CORP"), "roles": [
        {"value": "owner", "file_id": "p3", "page": 1, "quote": "ALPHA EXAMPLE CORP owned the van"},
        {"value": "employer", "file_id": "p3", "page": 1, "quote": "ALPHA EXAMPLE CORP owned the van and employed"},
        {"value": "driver", "file_id": "p3", "page": 1, "quote": "ALPHA EXAMPLE CORP owned the van"},
    ]}  # fmt: skip
    made = order.build(REQ, _answer(defendants=[alpha, _cite("BETA EXAMPLE LLC"), _cite("GAMMA EXAMPLE DISTRICT")]),
                       facts)  # fmt: skip
    assert made["problems"] == [] and [r["value"] for r in made["parties"][0]["roles"]] == ["owner", "employer"]
    assert made["parties"][0]["role"]["value"] == "owner"
    assert made["roles_dropped"] == [{"party": "ALPHA EXAMPLE CORP", "value": "driver", "why": "role_word_missing"}]


def test_only_a_doubt_about_the_parties_or_an_untyped_one_holds():
    for unsure, held in (([{"about": "role", "text": "who drove"}], False), ([{"about": "doe", "text": "x"}], False),
                         ([{"about": "caption", "text": "cut off"}], False), ([{"about": "party", "text": "x"}], True),
                         (["a plain doubt"], True), ([{"about": "mood", "text": "x"}], True)):  # fmt: skip
        made = order.build(REQ, _answer(unsure=unsure), _facts())
        assert (made["ending"] == order.AGENT_UNSURE) is held, unsure
        assert made["unsure"][0]["about"] in ("role", "doe", "caption", "party", "other")


def test_a_name_code_saw_after_defendant_is_placed_or_sent_back():
    """Design D (f): a name code saw in the complaint that the read ignores is a dropped party (sent back once);
    placed as not a party with a reason, it passes and is carried."""
    facts = order.Facts(**{**_facts().__dict__, "seen": ("DELTA EXAMPLE COUNTY",)})
    assert order.build(REQ, _answer(), facts)["problems"] == [order.PARTY_DROPPED]
    placed = _answer(not_a_party=[{"name": "DELTA EXAMPLE COUNTY", "reason": "the county where the court sits"}])
    made = order.build(REQ, placed, facts)
    assert made["problems"] == [] and made["not_a_party"] == [
        {"name": "DELTA EXAMPLE COUNTY", "reason": "the county where the court sits"}
    ]
    no_reason = _answer(not_a_party=[{"name": "DELTA EXAMPLE COUNTY", "reason": ""}])
    assert order.build(REQ, no_reason, facts)["problems"] == [order.PARTY_DROPPED]


def test_a_signed_unfiled_dismissal_leaves_out_on_a_general_ask_and_plans_on_a_named_one():
    unfiled = {"name": "BETA EXAMPLE LLC", "reason": "dismissal_unfiled", "file_id": "e1", "page": 1,
               "quote": "request for dismissal of BETA EXAMPLE LLC, signed by both sides",
               "act": "request_for_dismissal", "effect": "filed_said_no"}  # fmt: skip
    general = order.build(REQ, _answer(excluded=[unfiled]), _facts(emails=("e1",)), SECONDS)
    assert general["excluded"] == [{"name": "BETA EXAMPLE LLC", "reason": "dismissal_unfiled"}]
    request = "Please prepare special interrogatories to Beta Example and Alpha Example."
    scope = {"parties": ["Beta Example", "Alpha Example"], "set_types": [SROGS], "quote": "to Beta Example and Alpha",
             "stated_count": None}  # fmt: skip
    # Read A lists BETA only as left out (the brief: a party is in "defendants" or in "excluded"): the request's
    # "Beta Example" still picks it, so it is planned with its note (reviewer 1 on #4611, finding 70).
    two = [_cite("ALPHA EXAMPLE CORP"), _cite("GAMMA EXAMPLE DISTRICT")]
    named = _answer(defendants=two, excluded=[unfiled, {"name": "GAMMA EXAMPLE DISTRICT", "reason": "not_requested"}],
                    scope=scope)  # fmt: skip
    made = order.build(REQ, named, _facts(request=request, emails=("e1",)), SECONDS)
    assert made["problems"] == [] and [p["name_as_printed"] for p in made["parties"]] == [
        "ALPHA EXAMPLE CORP", "BETA EXAMPLE LLC"]  # fmt: skip
    assert made["notes"] == [
        "A dismissal of BETA EXAMPLE LLC appears signed and not yet filed; a set was made because your request "
        "names them."
    ]
    # An email can show a dismissal signed, never filed, whatever reason the read gives.
    as_filed = order.build(REQ, _answer(excluded=[{**unfiled, "reason": "dismissed", "filed_quote": "signed"}]),
                           _facts(emails=("e1",)), SECONDS)  # fmt: skip
    assert as_filed["excluded"] == [{"name": "BETA EXAMPLE LLC", "reason": "dismissal_unfiled"}]


def test_a_name_that_ends_in_its_own_period_ends_the_reply_sentence_once():
    made = {
        "ending": order.PLANNED,
        "excluded": [],
        "parties": [{"name_as_printed": "ALPHA EXAMPLE CORP"}, {"name_as_printed": "ROE EXAMPLE HAULING, INC."}],
    }
    assert order.reply_lines(made) == ["This covers: 1. ALPHA EXAMPLE CORP; 2. ROE EXAMPLE HAULING, INC."]
    assert order.checked_reply_lines(order.reply_lines(made))
