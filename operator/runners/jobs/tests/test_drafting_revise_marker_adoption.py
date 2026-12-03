"""The firm's revise lane settling a draft's candidate-objection markers, on the
six causes measured 2026-11-25 (three real revision requests, the seat's live
rules and phrase book: 1 of 23 required changes made). Every entry, rule and
response here is invented, shaped like the real ones: the firm keeps a short
and a long form of the attorney-client and work product objections, a rule
says "Privilege", and a rule says to adopt the candidate objections."""

from __future__ import annotations

import json

from jobs.drafting.revise import markers as M
from jobs.drafting.rulebook import book as book_mod, makers
from jobs.drafting.rulebook.book import fold
from jobs.drafting.rulebook.reading import _named
from jobs.drafting.rulebook.types import Part

LEAD = "Responding Party objects to this {item}"
AC_SHORT = f"{LEAD} to the extent it seeks attorney-client privileged information."
AC_LONG = (
    f"{LEAD} to the extent it seeks information protected by the attorney-client privilege, which "
    "protects confidential communications between a client and the client's attorney."
)
WP_SHORT = f"{LEAD} to the extent it seeks attorney work product."
WP_LONG = (
    f"{LEAD} to the extent it seeks information protected by the attorney work product doctrine, "
    "including the impressions, conclusions and opinions of counsel."
)
OVERBROAD = f"{LEAD} on the ground that it is overbroad as to time and scope and not limited to the incident."
ROWS = [
    {"key": "obj_031", "kind": "objection", "text": OVERBROAD, "names": ["overbroad"], "sets": [], "source": ""},
    {"key": "obj_033", "kind": "objection", "text": AC_SHORT, "names": ["attorney-client"], "sets": [], "source": ""},
    {"key": "obj_034", "kind": "objection", "text": AC_LONG, "names": ["attorney-client"], "sets": [], "source": ""},
    {"key": "obj_030", "kind": "objection", "text": WP_SHORT, "names": ["work product"], "sets": [], "source": ""},
    {
        "key": "obj_036",
        "kind": "objection",
        "text": WP_LONG,
        "names": ["work product privilege"],
        "sets": [],
        "source": "",
    },  # fmt: skip
    {
        "key": "tr",
        "kind": "transition",
        "text": "Without waiving these objections, Responding Party responds:",
        "names": [],
        "sets": [],
        "source": "",
    },  # fmt: skip
    {
        "key": "start",
        "kind": "statement",
        "text": "The request is answered as follows.",
        "names": [],
        "sets": [],
        "source": "",
    },  # fmt: skip
]
BOOK = book_mod.parse(json.dumps(ROWS))
RFP = "requests_for_production"


def _fill(text: str) -> str:
    return text.replace("{item}", "request")


def _marker(ground: str, words: str = "the documents are privileged") -> str:
    return f"{{{{ATTORNEY: CANDIDATE OBJECTION: {ground} | {words}}}}}"


# ---- 1. a ground two entries match is settled in code, and the choice recorded ----


def _counted(**sources: str):
    return book_mod.parse(json.dumps([{**r, "source": sources.get(r["key"], r["source"])} for r in ROWS]))


def test_a_ground_two_entries_match_takes_the_one_the_firms_finals_use_most_and_records_it():
    blocks = [f"{_marker('attorney-client')} Responding Party will produce the file."]
    counted = _counted(obj_033="final-a.docx; final-b.docx; final-c.docx", obj_034="seen in 1 final")
    out, done = M.settle("4", blocks, counted, RFP, {"obj_033", "obj_034"})
    assert out == [f"{_fill(AC_SHORT)} Responding Party will produce the file."]
    assert (done[0].key, done[0].how, done[0].among) == ("obj_033", M.MOST_USED, ("obj_033", "obj_034"))
    later = _counted(obj_033="seen in 2 finals", obj_034="seen in 9 finals")
    assert M.choose(["obj_033", "obj_034"], "", later) == ("obj_034", M.MOST_USED)


def test_with_no_count_in_the_book_the_first_entry_in_book_order_is_the_firms_primary_form():
    blocks = [f"{_marker('attorney-client')} Responding Party will produce the file."]
    out, done = M.settle("4", blocks, BOOK, RFP, {"obj_033", "obj_034"})
    assert out == [f"{_fill(AC_SHORT)} Responding Party will produce the file."]
    assert (done[0].key, done[0].how) == ("obj_033", M.BOOK_ORDER)
    one_counted = _counted(obj_034="seen in 9 finals")  # a count for one entry only says nothing of the other
    assert M.choose(["obj_033", "obj_034"], "", one_counted) == ("obj_033", M.BOOK_ORDER)


def test_a_source_says_how_many_finals_carry_the_entry_or_nothing():
    for source, n in (
        ("seen in 7 finals", 7),
        ("12 of 40 documents", 12),
        ("x3", 3),
        ("count: 4", 4),
        ("rfp-final-1.docx; rfp-final-2.docx", 2),
        ("invented", None),
        ("rule:r-include", None),
        ("", None),
    ):
        assert book_mod.source_uses(source) == n, source


def test_the_entry_the_marker_already_holds_is_chosen():
    held = _marker("work product", _fill(WP_SHORT))
    out, done = M.settle("5", [held], BOOK, RFP, {"obj_030", "obj_036"})
    assert out == [_fill(WP_SHORT)] and (done[0].key, done[0].how) == ("obj_030", M.HELD)


def test_two_entries_of_one_length_take_the_first_in_book_order():
    twin = book_mod.parse(json.dumps([{**ROWS[1], "key": "a"}, {**ROWS[1], "key": "b"}, ROWS[5]]))
    key, how = M.choose(["a", "b"], "", twin)
    assert (key, how) == ("a", M.BOOK_ORDER)


# ---- 2. a ground no entry names: never the draft's own words (r22, 2026-12-02) ----


def test_a_rule_adopting_the_candidates_never_takes_the_markers_own_sentence():
    """The draft's own candidate sentence is left (the job holds,
    ``book_run._settle``); its words that ARE a book entry's are that entry.
    FALSIFIER: adopt the own sentence and the first marker files the model's words."""
    marker = _marker("equal access", "the information is equally available to Propounding Party")
    blocks = [f"{marker} Responding Party will produce the file."]
    for adopt in (True, False):
        left, done = M.settle("7", blocks, BOOK, RFP, set(), adopt_own=adopt)
        assert left == blocks and done[0].left == M.PHRASE_MISSING
    book_words = _marker("equal access", _fill(WP_LONG)[:-1])
    out, done = M.settle("7", [book_words], BOOK, RFP, set(), adopt_own=True)
    assert out == [_fill(WP_LONG)] and done[0].how == M.BOOK_WORDS and not done[0].left
    rules = [{"rule_id": "r-adopt", "wording": ["Adopt the candidate objections in the draft."]}]
    assert M.adopts(rules) and not M.adopts([{"rule_id": "r", "wording": ["Object on privacy."]}])


# ---- 3. a rule's ground names entries through one table of synonyms ----


def test_a_rule_saying_privilege_names_the_attorney_client_entries_and_not_work_product():
    assert M.named_by(["Privilege"], BOOK) == {"obj_033", "obj_034"}
    assert M.named_by(["work product"], BOOK) == {"obj_030", "obj_036"}
    keys, _grounds, why = _named(fold("object on privilege where it applies"), BOOK, ["obj_034"], [])
    assert keys == ("obj_034",) and why == ""
    out, done = M.settle("2", [_marker("privilege")], BOOK, RFP, M.named_by(["Privilege"], BOOK))
    assert out == [_fill(AC_SHORT)] and done[0].key == "obj_033"


# ---- 4. a ground the response already states is never written twice ----


def test_a_marker_whose_ground_the_response_already_states_goes_even_when_not_allowed():
    blocks = [_fill(AC_LONG), f"{_marker('attorney-client')} Responding Party will produce the file."]
    out, done = M.settle("3", blocks, BOOK, RFP, set())
    assert out == [_fill(AC_LONG), "Responding Party will produce the file."]
    assert done[0].how == M.ALREADY and not done[0].left
    own = "the information is equally available to Propounding Party"
    stated = ["The information is equally available to Propounding Party.", _marker("equal access", own)]
    out, _done = M.settle("3", stated, BOOK, RFP, set(), adopt_own=True)
    assert out == ["The information is equally available to Propounding Party."]


# ---- 5. the long-form objection takes the short-form clause out of the old sentence ----


def test_adding_the_long_form_overbroad_objection_removes_the_short_clause():
    old = "Responding Party objects to this Request on the ground that it is vague and ambiguous, and that it is overbroad."
    trans = "Without waiving these objections, Responding Party responds:"
    block = f"{old} {trans} Yes."
    own = (Part(old, "objection", block=0, at=0), Part(trans, "transition", block=0, at=len(old) + 1))
    out, why = makers.add([block], own, _fill(OVERBROAD), BOOK, ("overbroad",))
    assert why == ""
    assert out == [
        "Responding Party objects to this Request on the ground that it is vague and ambiguous. "
        f"{_fill(OVERBROAD)} {trans} Yes."
    ]
    assert out[0].count("overbroad") == 1
    only = "Responding Party objects to this Request on the ground that it is overbroad."
    assert makers.short_clause(only, ("overbroad",)) == only  # its only ground: never emptied


# ---- 6. a rule's stated words keep the firm's casing ----


def test_stated_words_keep_their_own_casing_and_only_the_first_letter_is_capitalised():
    assert BOOK.cased("Responding Party objects to this interrogatory and the request as stated") == (
        "Responding Party objects to this interrogatory and the request as stated."
    )
    assert BOOK.cased("each response is verified") == "Each response is verified."


# ---- the second rehearsal, 2026-11-25: the firm's own rule wording, and markers with no "|" ----

INCLUDE_RULE = {
    "rule_id": "r-include",
    "wording": ["Include all legally applicable California objections for each response."],
}
NO_PIPE = (
    "Responding Party objects to this interrogatory on the ground that it seeks information protected by the "
    "right of privacy of third parties under Article I, section 1 of the California Constitution."
)


def test_a_rule_that_tells_the_draft_to_include_objections_is_an_adopt_rule():
    assert M.adopts([INCLUDE_RULE])
    assert M.adopts([{"rule_id": "r", "wording": ["Assert any applicable objection to each request."]}])
    assert not M.adopts([{"rule_id": "r", "wording": ["Add a privacy objection where it applies."]}])
    assert not M.adopts([{"rule_id": "r", "wording": ["Do not include boilerplate objections."]}])


#: The book with the third-party privacy objection the marker states.
NO_PIPE_BOOK = book_mod.parse(
    json.dumps([*ROWS, {"key": "obj_077", "kind": "objection", "text": NO_PIPE.replace("interrogatory", "{item}"),
                        "names": [], "sets": [], "source": ""}])
)  # fmt: skip


def test_a_marker_with_no_pipe_takes_its_sentence_only_when_the_book_states_it():
    marker = f"{{{{ATTORNEY: CANDIDATE OBJECTION: {NO_PIPE}}}}}"
    blocks = [f"{marker} Answer one."]
    out, done = M.settle("1", blocks, NO_PIPE_BOOK, "special_interrogatories", set(), adopt_own=True)
    assert out == [f"{NO_PIPE} Answer one."] and done[0].how == M.BOOK_WORDS
    out, done = M.settle("1", blocks, BOOK, "special_interrogatories", set(), adopt_own=True)
    assert out == blocks and done[0].left == M.PHRASE_MISSING  # not the book's: left, the job holds


def test_a_marker_with_no_pipe_drops_its_trailing_note_to_the_attorney():
    for note in (
        "Note: confirm with the client whether the third parties consented.",
        "Consider whether the tax returns are relevant. [Attorney: decide]",
        "[ATTORNEY: confirm the date range]",
    ):
        marker = f"{{{{ATTORNEY: CANDIDATE OBJECTION: {NO_PIPE} {note}}}}}"
        out, _done = M.settle("17", [marker], NO_PIPE_BOOK, "special_interrogatories", set(), adopt_own=True)
        assert out == [NO_PIPE], note


def test_a_marker_with_no_pipe_and_no_objection_sentence_is_left_and_recorded():
    marker = "{{ATTORNEY: CANDIDATE OBJECTION: privacy of third parties may apply here}}"
    out, done = M.settle("9", [marker], BOOK, "special_interrogatories", set(), adopt_own=True)
    assert out == [marker] and done[0].left == M.NO_SENTENCE


def test_the_item_word_is_lower_case_mid_sentence_and_capitalised_only_at_a_sentence_start():
    assert book_mod.fill_item("Responding Party objects to this {item} as vague.", "Interrogatory") == (
        "Responding Party objects to this interrogatory as vague."
    )
    assert book_mod.fill_item("{item} No. 4 is compound. {item} No. 5: this {item} too.", "Request") == (
        "Request No. 4 is compound. Request No. 5: this request too."
    )
    assert BOOK.text("obj_031", item="Interrogatory").startswith("Responding Party objects to this interrogatory on")
    out, _done = M.settle("1", [_marker("overbroad")], BOOK, "special_interrogatories", {"obj_031"})
    assert out == [OVERBROAD.replace("{item}", "interrogatory")]


def test_objection_sentences_do_not_end_inside_a_citation() -> None:
    from jobs.drafting.revise.markers import objection_sentences

    run = (
        "Responding Party objects to this request to the extent it seeks information protected "
        "by the attorney-client privilege (Evid. Code, § 954) and the attorney work product "
        "doctrine (Code Civ. Proc., § 2018.030). Responding Party further objects that the "
        "request is overbroad. Note: confirm with the client."
    )
    got = objection_sentences(run)
    assert got.endswith("is overbroad.")
    assert "(Evid. Code, § 954)" in got and "(Code Civ. Proc., § 2018.030)." in got
    assert "Note" not in got


# ---- the third rehearsal, 2026-11-25: "expressly asserts" after an adopted work product objection ----

EXPRESS = "Responding Party expressly asserts the attorney work product doctrine as to this {item}."


def test_an_adopted_work_product_objection_is_followed_by_the_books_express_assertion():
    row = {"key": "stmt_041", "kind": "statement", "text": EXPRESS, "names": [], "sets": [], "source": ""}
    express = book_mod.parse(json.dumps([*ROWS, row]))
    blocks = [f"{_marker('work product')} Responding Party will produce the file."]
    out, _done = M.settle("3", blocks, express, RFP, set(), adopt_own=True)
    said = _fill(EXPRESS)
    assert out == [f"{_fill(WP_SHORT)} {said} Responding Party will produce the file."]
    again, _done = M.settle("3", [*blocks, said], express, RFP, set(), adopt_own=True)
    assert again[0].count("expressly") == 0 and again[1] == said  # already stated: never twice
    ac, _done = M.settle("3", [_marker("attorney-client")], express, RFP, set(), adopt_own=True)
    assert "expressly" not in ac[0]  # it asserts work product only
    named, _done = M.settle("3", [_marker("work product")], express, RFP, {"obj_030"})
    assert "expressly" not in named[0]  # written only under a rule that includes the objections


def test_an_express_assertion_serves_only_the_sets_its_entry_names() -> None:
    row = {"key": "stmt_048", "kind": "statement", "text": EXPRESS, "names": [], "sets": [RFP], "source": ""}
    express = book_mod.parse(json.dumps([*ROWS, row]))
    blocks = [_marker("work product")]
    rfp, _done = M.settle("3", blocks, express, RFP, set(), adopt_own=True)
    assert "expressly" in rfp[0]
    srog, _done = M.settle("3", blocks, express, "special_interrogatories", set(), adopt_own=True)
    assert "expressly" not in srog[0]


def test_adopted_own_words_the_firm_states_in_full_are_put_back_whole() -> None:
    first = "Responding Party objects to this {item} to the extent it seeks information protected by the marital communications privilege."
    second = "The privilege protects confidential communications between spouses during the marriage."
    row = {"key": "obj_090", "kind": "objection", "text": f"{first} {second}", "names": [], "sets": [], "source": ""}
    book = book_mod.parse(json.dumps([*ROWS, row]))
    marker = "{{ATTORNEY: CANDIDATE OBJECTION: " + _fill(first) + " Note: confirm with the client.}}"
    out, _done = M.settle("3", [marker], book, RFP, set(), adopt_own=True)
    assert out == [f"{_fill(first)} {second}"]
    short = "{{ATTORNEY: CANDIDATE OBJECTION: Responding Party objects to this request as vague.}}"
    kept, done = M.settle("3", [short], book, RFP, set(), adopt_own=True)
    assert kept == [short] and done[0].left == M.PHRASE_MISSING  # under 8 words, no entry: never as written


def test_an_express_assertion_follows_the_objection_it_asserts() -> None:
    row = {"key": "stmt_041", "kind": "statement", "text": EXPRESS, "names": [], "sets": [], "source": ""}
    express = book_mod.parse(json.dumps([*ROWS, row]))
    blocks = [_marker("attorney-client and work product"), f"{_fill(WP_SHORT)} Responding Party will produce the file."]
    out, _done = M.settle("3", blocks, express, RFP, set(), adopt_own=True)
    said = _fill(EXPRESS)
    para = next(p for p in out if "will produce" in p)
    assert sum(p.count("expressly") for p in out) == 1
    assert para.index(_fill(WP_SHORT)) < para.index(said) < para.index("will produce")


def test_own_words_calling_the_request_a_demand_are_not_written_twice() -> None:
    first = "Responding Party objects to this {item} to the extent it seeks information protected by the marital communications privilege."
    row = {"key": "obj_091", "kind": "objection", "text": first, "names": [], "sets": [], "source": ""}
    book = book_mod.parse(json.dumps([*ROWS, row]))
    demand = first.replace("{item}", "demand")
    marker = "{{ATTORNEY: CANDIDATE OBJECTION: " + demand + "}}"
    out, _done = M.settle("8", [_fill(first), marker], book, RFP, set(), adopt_own=True)
    assert out == [_fill(first)]


def test_a_book_with_no_express_assertion_adds_nothing():
    out, _done = M.settle("3", [_marker("work product")], BOOK, RFP, set(), adopt_own=True)
    assert out == [_fill(WP_SHORT)]


def test_source_uses_reads_the_phrase_book_provenance_line() -> None:
    from jobs.drafting.rulebook.book import source_uses

    assert source_uses("plan-9 phrase-book rec:7: verbatim in 4 filed finals (2 matters); tier A") == 4
    assert source_uses("plan-9 phrase-book rec:8: verbatim in 2 served finals (1 matter)") == 2
