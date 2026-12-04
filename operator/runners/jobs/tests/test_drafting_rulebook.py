"""The firm-rules stage's parts (``drafting/rulebook``): the book, the sentence
reader, the rule read, the grid and the makers. Every
value here is invented; every refusal path has a test.
"""

from __future__ import annotations

import json

import pytest

from jobs.drafting.paper import target as rs
from jobs.drafting.rulebook import book as book_mod, grid, makers, parts, reading
from jobs.drafting.rulebook.types import Cell, Clause

BOOK_ROWS = [
    {"key": "overbroad", "kind": "objection", "names": ["overbroad"], "sets": [], "source": "invented",
     "text": "Responding Party objects to this {item} on the ground that it is overbroad."},
    {"key": "privacy", "kind": "objection", "names": ["privacy"], "sets": [], "source": "invented",
     "text": "Responding Party objects to this {item} on the ground that it invades the privacy of Responding Party."},
    {"key": "trans", "kind": "transition", "names": [], "sets": [], "source": "invented",
     "text": "Without waiving said objections, Responding Party responds as follows:"},
    {"key": "prod", "kind": "disposition", "names": ["produce"], "sets": [], "source": "invented",
     "text": "Responding Party will produce all documents, which can be found at Exhibit {exhibit}."},
    {"key": "nodocs", "kind": "disposition", "names": ["no documents"], "sets": [], "source": "invented",
     "text": "Responding Party has no documents responsive to this Request."},
]  # fmt: skip
BOOK = book_mod.parse(json.dumps(BOOK_ROWS))

MD = """PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION

REQUEST FOR PRODUCTION NO. 1:

All photographs of the scene.

RESPONSE TO REQUEST FOR PRODUCTION NO. 1:

Responding Party objects to this Request on the ground that it is overbroad. Without waiving said objections, \
Responding Party responds as follows: Responding Party will produce all documents, which can be found at Exhibit A.

REQUEST FOR PRODUCTION NO. 2:

All bills from Invented Clinic.

RESPONSE TO REQUEST FOR PRODUCTION NO. 2:

Responding Party will produce the bills he has.

INDEX OF EXHIBITS

EXHIBIT A: PHOTOGRAPHS

EXHIBIT B: MEDICAL BILLS
"""


def says(answer: dict):
    """A model call that always answers ``answer``."""

    def ask(stage: str, system: str, user: str, max_tokens: int) -> str:
        return json.dumps(answer)

    return ask


def _doc() -> rs.Document:
    return rs.read(MD)


def _own(doc: rs.Document | None = None) -> dict[str, tuple]:
    doc = doc or _doc()
    return {r.number: parts.item_parts(doc, r, BOOK) for r in doc.responses}


# ---- book -------------------------------------------------------------------------------
def test_the_book_finds_a_sentence_with_its_slots_filled():
    assert BOOK.find("Responding Party objects to this Request on the ground that it is overbroad") == "overbroad"
    assert BOOK.find("responding party will produce all documents, which can be found at Exhibits A and B.") == "prod"
    assert BOOK.find("Responding Party will produce the bills he has.") is None


def test_the_objection_lead_is_what_every_objection_entry_starts_with():
    assert BOOK.objection_lead() == "Responding Party objects to this {item} on the ground that it"
    one = book_mod.Book({"overbroad": BOOK.entries["overbroad"]})
    assert one.objection_lead() == ""


def test_stated_words_keep_their_casing_with_a_capital_first_letter_and_a_full_stop():
    assert BOOK.cased("the responding party will not respond further") == (
        "The responding party will not respond further."
    )


def test_an_entry_already_in_the_book_keeps_its_words():
    other = book_mod.Entry("prod", "disposition", "Invented other words.")
    assert BOOK.with_entries([other]).entries["prod"].text == BOOK.entries["prod"].text


# ---- parts -------------------------------------------------------------------------------
def test_a_response_is_read_into_sentences_with_roles_keys_and_places():
    got = parts.read(MD, "rfp_response", None, BOOK)
    one = got.items["1"]
    assert [p.role for p in one] == ["objection", "transition", "disposition"]
    assert [p.key for p in one] == ["overbroad", "trans", "prod"]
    assert one[0].ground == "overbroad"
    doc = _doc()
    for p in one:
        assert doc.blocks[p.block][p.at : p.at + len(p.text)] == p.text
    assert [p.role for p in got.items["2"]] == ["other"]


def test_without_a_book_the_lead_ins_still_give_the_roles():
    got = parts.read(MD, "rfp_response")
    assert [p.role for p in got.items["1"]] == ["objection", "transition", "other"]


def test_a_document_that_is_not_responses_reads_as_nothing():
    assert parts.read("Invented prose only.", "rfp_response").items == {}


# ---- the rule read ---------------------------------------------------------------------
RULES = [
    {"rule_id": "r1", "doc_kinds": ["discovery_response"],
     "text": "Anytime a request asks for photographs, add the privacy objection."},
    {"rule_id": "r2", "doc_kinds": ["discovery_response"],
     "text": "When a request asks for tax returns, state that the responding party will not respond further."},
    {"rule_id": "r3", "doc_kinds": ["discovery_response"],
     "text": "Response #9: no coverage claim here. #10: add the cumulative objection."},
]  # fmt: skip


def _clause(**kw) -> dict:
    base = {"quote": "add the privacy objection", "standing": True, "standing_quote": "", "act": "add_objection",
            "doc_types": ["rfp_response"], "keys": ["privacy"], "grounds": ["privacy"], "words": "", "kind": "",
            "when": "judged"}  # fmt: skip
    return {**base, **kw}


def _answer(r1=None, r2=None, r3=None) -> dict:
    return {
        "rules": [
            {"rule": "r1", "clauses": [r1 or _clause()]},
            {"rule": "r2", "clauses": [r2 or _clause(
                quote="state that the responding party will not respond further", act="use_phrase", keys=[],
                grounds=[], words="the responding party will not respond further", kind="statement")]},
            {"rule": "r3", "clauses": [r3 or _clause(quote="add the cumulative objection", keys=[],
                                                     grounds=["cumulative"])]},
        ]
    }  # fmt: skip


def test_a_good_read_is_kept_with_the_rules_own_words_as_an_entry():
    got, problems = reading.check(_answer(), RULES, BOOK)
    assert problems == []
    c1, c2, c3 = (got[r]["clauses"][0] for r in ("r1", "r2", "r3"))
    assert c1.standing and c1.keys == ("privacy",) and c1.grounds == ("privacy",)
    entry = got["r2"]["entries"][0]
    assert entry.key == "r2#1" and c2.keys == ("r2#1",)
    assert entry.text == "The responding party will not respond further." and entry.source == "rule:r2"
    assert not c3.standing and c3.numbers == ("10",)  # a part labelled for one response is one matter's


def test_a_one_matter_part_is_standing_only_with_its_own_standing_quote():
    rules = [{"rule_id": "r3", "text": "Response #9: add the cumulative objection, make this a rule."}]
    ans = {"rules": [{"rule": "r3", "clauses": [_clause(quote="add the cumulative objection", keys=[],
                                                         grounds=["cumulative"], standing_quote="make this a rule")]}]}  # fmt: skip
    got, problems = reading.check(ans, rules, BOOK)
    assert problems == [] and got["r3"]["clauses"][0].standing
    ans["rules"][0]["clauses"][0]["standing_quote"] = "every matter"
    got, _ = reading.check(ans, rules, BOOK)
    assert not got["r3"]["clauses"][0].standing


def test_a_quoted_passage_in_the_quote_is_taken_as_the_words():
    rules = [{"rule_id": "q", "text": 'For phone bills respond "Subject to the objections, none will be produced".'}]
    ans = {"rules": [{"rule": "q", "clauses": [_clause(
        quote='respond "Subject to the objections, none will be produced"', act="use_phrase", keys=[], grounds=[])]}]}  # fmt: skip
    got, problems = reading.check(ans, rules, BOOK)
    assert problems == []
    assert got["q"]["entries"][0].text == "Subject to the objections, none will be produced."


@pytest.mark.parametrize(
    "clause, fragment",
    [
        (_clause(quote="add the relevance objection"), "not copied exactly"),
        (_clause(keys=["overbroad"]), "none of its short names"),
        (_clause(keys=["invented"]), "not in the phrase book"),
        (_clause(grounds=["relevance"]), "not named in the quote"),
        (_clause(doc_types=["memo"]), "doc_types"),
        (_clause(doc_types=[]), "doc_types"),
        (_clause(act="rewrite"), "act is one of"),
        (_clause(when="sometimes"), "act is one of"),
        ("not an object", "a clause is an object"),
    ],
)
def test_every_unverifiable_clause_is_refused(clause, fragment):
    _got, problems = reading.check(_answer(r1=clause), RULES, BOOK)
    assert any(fragment in p for p in problems), problems


@pytest.mark.parametrize(
    "clause",
    [
        _clause(quote="add the privacy objection;"),  # end punctuation the rule does not have
        _clause(quote="Anytime a request asks ... add the privacy objection"),  # words left out, pieces in order
        _clause(doc_types=["rfp_response", "rfp_set"]),  # a stray type beside one the rule's kinds allow
        _clause(doc_types=["rfp_response", "memo"]),
    ],
)
def test_a_correct_clause_in_another_shape_is_kept(clause):
    """2026-12-03 (rule_unchecked): each of these was a correct reading the
    check refused, and one refused clause refused the whole read."""
    got, problems = reading.check(_answer(r1=clause), RULES, BOOK)
    assert problems == [] and got["r1"]["clauses"][0].doc_types == ("rfp_response",)


def test_a_ground_named_by_another_word_of_the_same_ground_is_kept():
    rules = [{"rule_id": "p", "text": "For tax returns, add the privilege objection."}]
    clause = _clause(quote="add the privilege objection", keys=[], grounds=["attorney-client"])
    got, problems = reading.check({"rules": [{"rule": "p", "clauses": [clause]}]}, rules, BOOK)
    assert problems == [] and got["p"]["clauses"][0].grounds == ("attorney-client",)


def test_a_work_product_rule_never_carries_the_attorney_client_ground():
    """Review R4 (2026-12-03): "work product privilege" shares the word
    privilege with attorney-client, so the synonym check let a work-product
    rule carry the attorney-client ground. It is read as ``entry_groups``
    reads a book entry: work product only."""
    rules = [{"rule_id": "p", "text": "For tax returns, add the work product privilege objection."}]
    clause = _clause(quote="add the work product privilege objection", keys=[], grounds=["attorney-client"])
    _got, problems = reading.check({"rules": [{"rule": "p", "clauses": [clause]}]}, rules, BOOK)
    assert problems


def test_a_quote_leaving_out_words_across_a_semicolon_is_refused():
    """Review R5 (2026-12-03): a gap crossing ";" reaches into the rule's next
    clause, the same as one crossing "."."""
    rules = [{"rule_id": "g", "text": "For photos add the overbroad objection; for bills add the privacy objection."}]
    clause = _clause(quote="For photos ... add the privacy objection")
    _got, problems = reading.check({"rules": [{"rule": "g", "clauses": [clause]}]}, rules, BOOK)
    assert any("not copied exactly" in p for p in problems)


def test_a_quote_leaving_out_another_sentence_of_the_rule_is_still_refused():
    rules = [{"rule_id": "g", "text": "For photos add the overbroad objection. For bills add the privacy objection."}]
    clause = _clause(quote="For photos ... add the privacy objection")
    _got, problems = reading.check({"rules": [{"rule": "g", "clauses": [clause]}]}, rules, BOOK)
    assert any("not copied exactly" in p for p in problems)


def test_a_rule_named_as_the_ask_wrote_it_is_that_rule():
    ans = _answer()
    ans["rules"][0]["rule"] = "[rule r1]"
    assert reading.check(ans, RULES, BOOK)[1] == []


def test_words_left_out_of_a_quote_never_reach_the_firms_wording():
    rules = [{"rule_id": "w", "text": 'For bills respond "Responding Party will produce the bills it has located".'}]
    clause = _clause(quote='For bills ... "Responding Party will produce', act="use_phrase", keys=[], grounds=[],
                     words="Responding Party ... has located")  # fmt: skip
    got, problems = reading.check({"rules": [{"rule": "w", "clauses": [clause]}]}, rules, BOOK)
    assert problems == [] and got["w"]["entries"] == []  # a gapped wording is no wording; the quote alone is kept


def test_a_rule_read_right_is_kept_and_only_the_refused_rule_is_asked_again(tmp_path):
    """Before: one rule's bad clause refused the batch, the retry asked every
    rule again, and a rule the first answer had right could break."""
    good = {r["rule"]: r for r in _answer()["rules"]}
    calls: list[str] = []

    def ask(stage, system, user, max_tokens):
        calls.append(user)
        if len(calls) == 1:
            return json.dumps(
                {"rules": [good["r1"], good["r2"], {"rule": "r3", "clauses": [_clause(quote="invented")]}]}
            )
        return json.dumps({"rules": [good["r3"]]})

    clauses, _bk = reading.read(tmp_path, RULES, BOOK, ask)
    assert {c.rule for c in clauses} == {"r1", "r2", "r3"} and len(calls) == 2
    assert "[rule r3]" in calls[1] and "[rule r1]" not in calls[1] and "[rule r2]" not in calls[1]


def test_doc_types_outside_the_rules_kinds_are_refused():
    rules = [{**RULES[0], "doc_kinds": ["discovery_set"]}]
    _got, problems = reading.check({"rules": [{"rule": "r1", "clauses": [_clause()]}]}, rules, BOOK)
    assert any("outside the rule's recorded" in p for p in problems)


@pytest.mark.parametrize(
    "answer, fragment",
    [
        ({}, 'an object {"rules"'),
        ({"rules": [{"rule": "r1", "clauses": []}]}, "at least one clause"),
        ({"rules": [{"rule": "zz", "clauses": [_clause()]}]}, "not one of the rules"),
        ({"rules": [{"rule": "r1", "clauses": [_clause()]}]}, "r2: missing"),
    ],
)
def test_an_incomplete_read_is_refused(answer, fragment):
    _got, problems = reading.check(answer, RULES, BOOK)
    assert any(fragment in p for p in problems), problems


def test_the_read_is_asked_once_more_then_refused(tmp_path):
    calls = []

    def ask(stage, system, user, max_tokens):
        calls.append(user)
        return "{}"

    with pytest.raises(reading.ReadRefused):
        reading.read(tmp_path, RULES, BOOK, ask)
    assert len(calls) == reading.ROUNDS and all("REFUSED BY CODE" in c for c in calls[1:])


def test_a_read_is_cached_by_rule_text_and_never_asked_again(tmp_path):
    calls = []

    def ask(stage, system, user, max_tokens):
        calls.append(stage)
        return json.dumps(_answer())

    clauses, bk = reading.read(tmp_path, RULES, BOOK, ask)
    again, _ = reading.read(tmp_path, RULES, BOOK, None)
    assert calls == [reading.STAGE] and again == clauses and "r2#1" in bk.entries
    assert reading.plan_chars(RULES, BOOK, tmp_path) == 0
    with pytest.raises(reading.ReadRefused):
        reading.read(tmp_path, [*RULES, {"rule_id": "r4", "text": "Invented new rule."}], BOOK, None)


def test_many_rules_are_read_a_batch_at_a_time_and_each_batch_is_kept(tmp_path, monkeypatch):
    """One call for every rule outgrew the answer's token cap once the firm had
    enough rules: the cut-off answer parsed as no object and every drafting job
    failed rule_unchecked. Rules go a batch per call, each batch saved."""
    monkeypatch.setattr(reading, "BATCH", 2)
    full = {r["rule"]: r for r in _answer()["rules"]}
    asked: list[list[str]] = []

    def ask(stage, system, user, max_tokens):
        ids = [rid for rid in full if f"[rule {rid}]" in user]
        asked.append(ids)
        return json.dumps({"rules": [full[r] for r in ids]})

    clauses, _bk = reading.read(tmp_path, RULES, BOOK, ask)
    assert [len(a) for a in asked] == [2, 1] and sorted(sum(asked, [])) == ["r1", "r2", "r3"]
    assert {c.rule for c in clauses} == {"r1", "r2", "r3"}


def test_a_refused_batch_keeps_the_batches_before_it(tmp_path, monkeypatch):
    monkeypatch.setattr(reading, "BATCH", 2)
    full = {r["rule"]: r for r in _answer()["rules"]}

    def ask(stage, system, user, max_tokens):
        if "[rule r3]" in user and "[rule r1]" not in user:
            return '{"rules": [ {"rule": "r3", "clau'  # cut off mid-answer
        return json.dumps({"rules": [full["r1"], full["r2"]]})

    with pytest.raises(reading.ReadRefused):
        reading.read(tmp_path, RULES, BOOK, ask)
    assert len(reading._cache(tmp_path)) == 2  # r1 and r2 are kept; a retry asks only r3


# ---- the grid ------------------------------------------------------------------------------
C_PRIV = Clause(
    "r1", 1, "add the privacy objection", True, ("rfp_response",), "add_objection", ("privacy",), ("privacy",)
)
C_PROD = Clause("r5", 1, "use the production phrase", True, ("rfp_response",), "use_phrase", ("prod",))
C_CUT = Clause("r6", 1, "remove sentences about what he has", True, ("rfp_response",), "remove_part")
CLAUSES = [C_PRIV, C_PROD, C_CUT]


def _items(**over) -> dict:
    rows = {
        "1": {"item": "1", "marks": "YNN", "cells": {"1": {"state": "apply", "keys": ["privacy"]}}},
        "2": {"item": "2", "marks": "NYN", "cells": {"2": {"state": "apply", "keys": ["prod"], "exhibits": ["Medical Bills"],
                                                         "sentences": ["Responding Party will produce the bills he has."]}}},
    }  # fmt: skip
    rows.update(over)
    return {"items": [r for r in rows.values() if r is not None]}


def test_a_complete_grid_is_kept():
    cells, problems = grid.check(_items(), CLAUSES, _own(), BOOK)
    assert problems == []
    assert cells[0] == Cell("1", "r1#1", "apply", ("privacy",))
    assert cells[1].exhibits == ("Medical Bills",)


@pytest.mark.parametrize(
    "over, fragment",
    [
        ({"2": None}, "item 2: missing"),
        ({"9": {"item": "9", "marks": "NNN"}}, "not one of the document's responses"),
        ({"1": {"item": "1", "marks": "YN"}}, "marks is 3 characters"),
        ({"1": {"item": "1", "marks": "YNX"}}, "marks is 3 characters"),
        ({"1": {"item": "1", "marks": "YNN", "cells": {}}}, "state is one of"),
        ({"1": {"item": "1", "marks": "YNN", "cells": {"1": {"state": "apply", "keys": ["prod"]}}}}, "not one of the clause"),
        ({"1": {"item": "1", "marks": "NYN", "cells": {"2": {"state": "apply", "keys": ["prod", "nodocs"]}}}}, "not one of the clause"),
        ({"1": {"item": "1", "marks": "NNY", "cells": {"3": {"state": "apply"}}}}, "names the response's own sentences"),
        ({"1": {"item": "1", "marks": "NNY", "cells": {"3": {"state": "apply", "sentences": ["Invented."]}}}}, "not one of the response's own"),
        ({"1": {"item": "1", "marks": "NYN", "cells": {"2": {"state": "apply", "keys": ["prod"], "exhibits": ["B"]}}}}, "never by its letter"),
        ({"1": {"item": "1", "marks": "YNN", "cells": {"1": {"state": "apply", "keys": [5]}}}}, "lists of text"),
        ({"1": {"item": "1", "marks": "NYN", "cells": {"2": {"state": "apply", "keys": ["prod"], "exhibits": ["Exhibit Q"]}}}}, "never by its letter"),
        ({"1": {"item": "1", "marks": "YNN", "cells": {"1": {"state": "apply", "grounds": ["relevance"]}}}}, "not one of the clause"),
    ],
)  # fmt: skip
def test_every_incomplete_or_unverifiable_grid_is_refused(over, fragment):
    _cells, problems = grid.check(_items(**over), CLAUSES, _own(), BOOK)
    assert any(fragment in p for p in problems), problems


def test_a_repeated_item_is_refused():
    raw = _items()
    raw["items"].append(raw["items"][0])
    assert any("listed twice" in p for p in grid.check(raw, CLAUSES, _own(), BOOK)[1])


def test_a_clause_for_some_numbers_never_reaches_another_whatever_the_mark():
    only2 = Clause(
        "email", 1, "for No. 2", True, ("rfp_response",), "add_objection", ("privacy",), (), "judged", ("2",)
    )
    raw = {"items": [{"item": "1", "marks": "Y", "cells": {"1": {"state": "apply", "keys": ["privacy"]}}},
                     {"item": "2", "marks": "N"}]}  # fmt: skip
    assert grid.check(raw, [only2], _own(), BOOK) == ([], [])


# ---- the grid: what code settles for itself (2026-12-03, rule_unchecked) ----------------------
C_TWO = Clause("r7", 1, "add the overbroad or privacy objection", True, ("rfp_response",), "add_objection",
               ("overbroad", "privacy"))  # fmt: skip


def test_nine_marks_with_separators_read_as_nine():
    """12-01 (rule_unchecked): a 9-clause grid on 17 interrogatory responses
    refused every row for its marks' shape."""
    want = "YNNYNNNNY"
    for raw in ("Y,N,N,Y,N,N,N,N,Y", "Y N N Y N N N N Y", "y|n|n|y|n|n|n|n|y", "Y/N/N/Y/N/N/N/N/Y",
                "1:Y, 2:N, 3:N, 4:Y, 5:N, 6:N, 7:N, 8:N, 9:Y", "1. Y 2. N 3. N 4. Y 5. N 6. N 7. N 8. N 9. Y",
                list(want), {str(n): m for n, m in enumerate(want, 1)}):  # fmt: skip
        assert grid._marks(raw) == want, raw
    for bad in ("YNX", "", {"1": "Y", "3": "N"}, [1.5], None):
        assert grid._marks(bad) is None, bad


def test_numbered_marks_go_to_their_own_clauses_and_a_wrong_numbering_is_refused():
    """Re-review A (2026-12-03): numbers were stripped and the marks read in
    order, so "2:Y 1:N" gave clause 1 the Y. Numbered marks are read as pairs:
    each number from 1 to the count, once, in any order."""
    assert grid._marks("2:Y 1:N") == "NY"
    assert grid._marks({"2": "Y", "1": "N"}) == "NY"
    assert grid._marks("3. N, 1. Y, 2. N") == "YNN"
    for bad in ("1:Y 1:N", "1:Y 3:N", "Y N 3", "N1:Y", "1:Y N", "1:YES 2:N", ["YN"], "yes no"):
        assert grid._marks(bad) is None, bad


@pytest.mark.parametrize(
    "row, want",
    [
        # the response number as "No. 1", as a number, or "Request No. 1:"
        ({"item": "No. 1", "marks": "YNN", "cells": {"1": {"state": "apply", "keys": ["privacy"]}}}, ("privacy",)),
        ({"item": 1, "marks": "YNN", "cells": {"1": {"state": "apply", "keys": ["privacy"]}}}, ("privacy",)),
        ({"item": "Request No. 1:", "marks": "YNN", "cells": {"1": {"state": "apply", "keys": ["privacy"]}}}, ("privacy",)),
        # the marks as a list, spaced, or in lower case
        ({"item": "1", "marks": ["Y", "N", "N"], "cells": {"1": {"state": "apply", "keys": ["privacy"]}}}, ("privacy",)),
        ({"item": "1", "marks": "y, n, n", "cells": {"1": {"state": "apply", "keys": ["privacy"]}}}, ("privacy",)),
        # numbered marks, an object keyed by clause, true/false, yes/no (2026-12-01: every row refused)
        ({"item": "1", "marks": "1:Y 2:N 3:N", "cells": {"1": {"state": "apply", "keys": ["privacy"]}}}, ("privacy",)),
        ({"item": "1", "marks": {"1": "Y", "2": "N", "3": "N"}, "cells": {"1": {"state": "apply", "keys": ["privacy"]}}}, ("privacy",)),
        ({"item": "1", "marks": [True, False, False], "cells": {"1": {"state": "apply", "keys": ["privacy"]}}}, ("privacy",)),
        ({"item": "1", "marks": ["yes", "no", "No"], "cells": {"1": {"state": "apply", "keys": ["privacy"]}}}, ("privacy",)),
        # a key by its short name, one key as a bare string
        ({"item": "1", "marks": "YNN", "cells": {"1": {"state": "apply", "keys": ["Privacy"]}}}, ("privacy",)),
        ({"item": "1", "marks": "YNN", "cells": {"1": {"state": "apply", "keys": "privacy"}}}, ("privacy",)),
        # the ground its key already says, beside the key or alone
        ({"item": "1", "marks": "YNN", "cells": {"1": {"state": "apply", "keys": ["privacy"], "grounds": ["Privacy"]}}}, ("privacy",)),
        # the clause's one objection, named by neither key nor ground
        ({"item": "1", "marks": "YNN", "cells": {"1": {"state": "apply"}}}, ("privacy",)),
    ],
)  # fmt: skip
def test_a_correct_row_in_another_shape_is_kept(row, want):
    raw = _items(**{"1": row})
    cells, problems = grid.check(raw, CLAUSES, _own(), BOOK)
    assert problems == [], problems
    assert cells[0].item == "1" and cells[0].keys == want and cells[0].grounds == ()


def test_a_phrase_clause_with_one_key_needs_no_key_named_and_a_letter_the_index_names_is_its_title():
    row = {"item": "1", "marks": "NYN", "cells": {"2": {"state": "apply", "exhibits": ["Exhibit B"]}}}
    letters = {e.letter.upper(): e.title for e in _doc().index.exhibits}
    cells, problems = grid.check(_items(**{"1": row}), CLAUSES, _own(), BOOK, letters)
    assert problems == [] and cells[0].keys == ("prod",) and cells[0].exhibits == ("MEDICAL BILLS",)


def test_an_objection_clause_with_two_choices_and_none_named_is_still_refused():
    raw = {"items": [{"item": "1", "marks": "Y", "cells": {"1": {"state": "apply"}}}, {"item": "2", "marks": "N"}]}
    assert any("names a key or a ground" in p for p in grid.check(raw, [C_TWO], _own(), BOOK)[1])


def test_a_decimal_number_names_the_one_heading_it_equals_and_never_a_twin():
    assert grid.item_of(2.1, ["2.1", "3.1"]) == "2.1"
    assert grid.item_of(2.1, ["2.1", "2.10"]) == ""  # JSON 2.10 reads as 2.1: neither is named
    assert grid.item_of("2.10", ["2.1", "2.10"]) == "2.10"


def test_a_removal_with_no_sentence_named_removes_the_clauses_own_key():
    cut = Clause("r8", 1, "remove the overbroad objection", True, ("rfp_response",), "remove_part", ("overbroad",))
    raw = {"items": [{"item": "1", "marks": "Y", "cells": {"1": {"state": "apply"}}}, {"item": "2", "marks": "N"}]}
    cells, problems = grid.check(raw, [cut], _own(), BOOK)
    assert problems == [] and cells[0].keys == ("overbroad",) and cells[0].sentences == ()


def test_a_kept_row_is_never_asked_again_and_a_refused_one_is_asked_alone(tmp_path):
    """Before: one bad row refused the whole document, and the retry asked every
    response again, so a row the first answer had right could break."""
    good = _items()["items"]
    calls: list[str] = []

    def ask(stage, system, user, max_tokens):
        calls.append(user)
        if len(calls) == 1:  # row 2 names a sentence the response does not hold
            return json.dumps(
                {"items": [good[0], {**good[1], "cells": {"2": {**good[1]["cells"]["2"], "sentences": ["Invented."]}}}]}
            )
        return json.dumps({"items": [good[1]]})

    cells = grid.ask(tmp_path, CLAUSES, _doc(), _own(), BOOK, ask)
    assert [c.item for c in cells] == ["1", "2"] and len(calls) == 2
    assert "RESPONSE 1 ---" not in calls[1] and "RESPONSE 2 ---" in calls[1]


def test_the_grid_is_asked_again_then_refused_and_cached_when_kept(tmp_path):
    calls = []

    def bad(stage, system, user, max_tokens):
        calls.append(user)
        return "not json"

    with pytest.raises(grid.GridRefused):
        grid.ask(tmp_path, CLAUSES, _doc(), _own(), BOOK, bad)
    assert len(calls) == grid.ROUNDS
    first = grid.ask(tmp_path, CLAUSES, _doc(), _own(), BOOK, says(_items()))
    assert grid.ask(tmp_path, CLAUSES, _doc(), _own(), BOOK, None) == first
    with pytest.raises(grid.GridRefused):
        grid.ask(tmp_path / "other", CLAUSES, _doc(), _own(), BOOK, None)
    assert grid.ask(tmp_path, [], _doc(), _own(), BOOK, None) == []


# ---- makers -------------------------------------------------------------------------------
PRIV = "Responding Party objects to this Request on the ground that it invades the privacy of Responding Party."


def test_an_objection_goes_before_the_transition():
    doc = _doc()
    blocks, why = makers.add(doc.blocks, _own(doc)["1"], PRIV, BOOK)
    assert why == ""
    got = rs.Document(blocks, doc.responses, doc.index, doc.notes)
    assert [p.key for p in _own(got)["1"]] == ["overbroad", "privacy", "trans", "prod"]


def test_an_objection_already_there_changes_nothing():
    doc = _doc()
    sentence = "Responding Party objects to this Request on the ground that it is overbroad."
    assert makers.add(doc.blocks, _own(doc)["1"], sentence, BOOK) == (doc.blocks, makers.ALREADY)


def test_with_no_objection_or_transition_the_books_transition_follows_it():
    doc = _doc()
    blocks, why = makers.add(doc.blocks, _own(doc)["2"], PRIV, BOOK)
    assert why == ""
    got = rs.Document(blocks, doc.responses, doc.index, doc.notes)
    assert [p.role for p in _own(got)["2"]] == ["objection", "transition", "other"]
    bare = book_mod.Book({k: v for k, v in BOOK.entries.items() if k != "trans"})
    assert makers.add(doc.blocks, _own(doc)["2"], PRIV, bare)[1] == makers.NO_TRANSITION
    assert makers.add(doc.blocks, (), PRIV, BOOK)[1] == makers.NO_PARAGRAPH


def test_a_phrase_takes_the_place_of_the_named_sentence_with_its_exhibit_letter():
    doc = _doc()
    sentence, why = makers.words(BOOK, "prod", "Request", doc, ("Medical Bills",))
    assert why == "" and sentence.endswith("found at Exhibit B.")
    blocks, why = makers.put(doc.blocks, _own(doc)["2"], sentence, ("Responding Party will produce the bills he has.",))
    assert why == "" and blocks[doc.by_number()["2"].body[0]] == sentence
    two, _ = makers.words(BOOK, "prod", "Request", doc, ("Photographs", "Medical Bills"))
    assert two.endswith("found at Exhibits A and B.")
    assert makers.words(BOOK, "prod", "Request", doc, ("Invented",)) == ("", makers.EXHIBIT)


def test_a_phrase_replaces_the_disposition_or_ends_a_response_without_one():
    doc = _doc()
    blocks, _ = makers.put(doc.blocks, _own(doc)["1"], BOOK.text("nodocs"), ())
    assert blocks[doc.by_number()["1"].body[0]].endswith("as follows: " + BOOK.text("nodocs"))
    plain = rs.read(MD.replace("Responding Party will produce the bills he has.", "Invented answer."))
    blocks, _ = makers.put(plain.blocks, _own(plain)["2"], BOOK.text("nodocs"), ())
    assert blocks[plain.by_number()["2"].body[0]] == "Invented answer. " + BOOK.text("nodocs")


def test_a_phrase_takes_the_place_of_an_answer_left_for_the_attorney():
    """FALSIFIER: append after "[ATTORNEY TO CONFIRM]" and the recheck cannot find the phrase (r4, 2026-11-24)."""
    marked = rs.read(MD.replace("Responding Party will produce the bills he has.", "[ATTORNEY TO CONFIRM]"))
    blocks, why = makers.put(marked.blocks, _own(marked)["2"], BOOK.text("nodocs"), ())
    body = blocks[marked.by_number()["2"].body[0]]
    assert why == "" and "ATTORNEY" not in body and body.endswith(BOOK.text("nodocs"))


def test_a_cut_removes_the_sentence_and_never_empties_a_paragraph():
    doc = _doc()
    first = "Responding Party objects to this Request on the ground that it is overbroad."
    blocks, why = makers.cut(doc.blocks, _own(doc)["1"], (first,))
    assert why == "" and blocks[doc.by_number()["1"].body[0]].startswith("Without waiving")
    only = ("Responding Party will produce the bills he has.",)
    assert makers.cut(doc.blocks, _own(doc)["2"], only) == (doc.blocks, makers.EMPTIES)
