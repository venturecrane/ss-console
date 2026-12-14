"""Which sets each party gets: two reads checked by code (packs/law_ca/documents/sets_decided.py), with invented parties.

Each check (a, b, c, d, f) on one read, the agreement of two (e), the tiebreak, the frozen cells of the answer
round, and the over-ask count on the reviewer's 59 requests and 16 answers (tests/fixtures/sets_phrasings.json):
code never causes a question on a request a careful reader finds clear. Every request, name and answer is invented.
"""

from __future__ import annotations

import copy
import importlib
import importlib.util
import inspect
import json
import pkgutil
import types
from pathlib import Path
from typing import Any

import pytest


from packs.law_ca.documents import propounded, sets_decided as sd
from packs.law_ca.tests.test_sets_invariant import Read
from records_contract import set_names

S, A, R, F = propounded.SROGS, propounded.RFAS, propounded.RFPS, propounded.FROGS
W3 = propounded.WORD_SETS
DOE = {"id": "doe", "name_as_printed": "DOE, JANE", "role": {"value": "driver"}}
ACME = {"id": "acme", "name_as_printed": "ACME FREIGHT, LLC", "role": {"value": "owner"}}
JS = {"id": "js", "name_as_printed": "JOHN SMITH", "role": None}
ST = {"id": "st", "name_as_printed": "SMITH TRUCKING, INC.", "role": None}
TWO, SMITHS = [DOE, ACME], [JS, ST]
NOROLE = [{**DOE, "role": None}, {**ACME, "role": None}]
CASES = json.loads((Path(__file__).parent / "fixtures" / "sets_phrasings.json").read_text())["cases"]


def lines(d: sd.Decision, parties: list[dict[str, Any]]) -> list[list[str]] | str:
    return [list(x) for x in sd.lines_of(d, parties)] if d.settled else "ASK"


def named(parties: list[dict[str, Any]], quote: str, who: list[str], sets: tuple[str, ...], ref: str = "") -> Read:
    r = Read(parties)
    i = r.ref(ref or quote, who)
    for pid in who:
        for st in sets:
            r.put(pid, st, "made", "named", quote, i)
    return r


def usual(parties: list[dict[str, Any]], quote: str, who: list[str], ref: str = "") -> Read:
    r = Read(parties)
    i = r.ref(ref or quote, who)
    for pid in who:
        for st in W3:
            r.put(pid, st, "made", "usual", quote, i)
    return r


def check(read: Read | dict[str, Any], words: Any, parties: list[dict[str, Any]], defaults: Any = W3) -> str:
    """ "ok", or the letter of the first check the read fails."""
    got = sd.table(read.read() if isinstance(read, Read) else read, words, parties, tuple(defaults))
    return "ok" if isinstance(got, sd.Table) else got.check


# -- the over-ask count on the reviewer's phrasings -------------------------------------------------------------


def _first(case: dict[str, Any]) -> sd.Decision:
    return sd.settle([case["read"], case["read"]], case["words"], case["parties"], tuple(case["defaults"]))


def test_code_never_causes_a_question_on_a_clear_request() -> None:
    """Honest reads from the key: no question on any clear request (59 requests, 16 answers' requests), the key's
    lines exactly. A request keyed unclear is one with more than one fair reading, and is the question."""
    requests = [c for c in CASES if "answer" not in c]
    assert len(requests) == 59 and len([c for c in CASES if "answer" in c]) == 16
    asked = [c["id"] for c in requests if c["clear"] and not _first(c).settled]
    assert asked == [], asked
    for c in requests:
        assert lines(_first(c), c["parties"]) == c["key"], c["id"]
    assert [c["id"] for c in requests if not c["clear"]] == ["e02", "e25", "e50", "e51", "e52"]


def test_no_clear_answer_holds() -> None:
    """Every answer to a question that was asked settles to its key: 0 holds. An answer whose request was clear
    was never asked; one that restates round one settles, and one that would change a settled cell holds."""
    holds = []
    for c in (c for c in CASES if "answer" in c):
        first = _first(c)
        assert first.settled == c["clear"], c["id"]
        frozen, opened = sd.restored(sd.stored(first))
        then = sd.settle([c["answer_read"], c["answer_read"]], (c["words"], c["answer"]), c["parties"],
                         tuple(c["defaults"]), frozen or first.agreed, opened)  # fmt: skip
        got = lines(then, c["parties"])
        if got == "ASK":
            holds.append(c["id"])
        assert got == ("ASK" if c["key"] == "HOLD" else c["key"]), c["id"]
    assert holds == ["A16"]  # its request was clear, so it is never asked; changed anyway, it holds
    assert all(not c["clear"] for c in CASES if "answer" in c and c["id"] not in ("A1", "A2", "A3", "A4", "A14",
                                                                                  "A15", "A16"))  # fmt: skip


# -- each check ---------------------------------------------------------------------------------------------


def test_a_quote_must_be_the_firms_words_after_norm() -> None:
    r = named(TWO, "Send “RFAs”  to Doe", ["doe"], (A,))
    assert check(r, 'Send "RFAs" to Doe.', TWO) == "ok"  # curly quotes and spacing are the same words
    assert check(named(TWO, "Send RFAs to Dough", ["doe"], (A,)), "Send RFAs to Doe.", TWO) == "a"
    refused = usual([DOE], "Send discovery to Doe", ["doe"])
    refused.cells[("doe", A)] = {"state": "not_made", "basis": "refused", "quotes": [], "ref": None}
    assert check(refused, "Send discovery to Doe, but no RFAs.", [DOE]) == "a"  # a refusal with no quote


def test_b_a_set_by_name_is_named_and_the_usual_party_is_whole() -> None:
    assert check(named(TWO, "Send discovery to Doe", ["doe"], (A,)), "Send discovery to Doe.", TWO) == "b"
    form = usual(TWO, "Send discovery to Doe", ["doe"])
    form.put("doe", F, "made", "usual", "Send discovery to Doe", 0)
    assert (
        check(form, "Send discovery to Doe.", TWO) == "b"
    )  # the form is not a usual set when the library is not ready
    assert check(form, "Send discovery to Doe.", TWO, (*W3, F)) == "ok"
    gap = usual(TWO, "Send discovery to Doe", ["doe"])
    gap.cells[("doe", R)] = {"state": "not_made", "basis": "not_asked", "quotes": [], "ref": None}
    assert check(gap, "Send discovery to Doe.", TWO) == "b"  # a usual party with a default neither made nor closed
    wrong = usual([DOE], "Send discovery to Doe", ["doe"])
    wrong.put("doe", A, "not_made", "refused", "no RFPs", None)
    assert check(wrong, "Send discovery to Doe, no RFPs.", [DOE]) == "b"  # refused by words naming another set


def test_c_a_ref_resolves_tells_shared_names_apart_and_a_role_points_at_its_holder() -> None:
    assert check(named(SMITHS, "Send RFAs to Smith", ["js"], (A,)), "Send RFAs to Smith.", SMITHS) == "c"
    assert check(named(SMITHS, "Send RFAs to Smith", ["js", "st"], (A,)), "Send RFAs to Smith.", SMITHS) == "ok"
    told = named(SMITHS, "Send RFAs to Smith", ["js"], (A,))
    told.put("st", A, "not_made", "refused", "not the company", told.ref("not the company", ["st"]))
    assert check(told, "Send RFAs to Smith, not the company.", SMITHS) == "ok"
    assert check(named(TWO, "RFAs to the owner", ["acme"], (A,)), "RFAs to the owner.", TWO) == "ok"
    assert check(named(TWO, "RFAs to the owner", ["doe"], (A,)), "RFAs to the owner.", TWO) == "c"
    assert check(named(NOROLE, "RFAs to the owner", ["acme"], (A,)), "RFAs to the owner.", NOROLE) == "c"
    # One defendant is not the owner by default: the owner may be no party at all.
    one = [{**ACME, "role": None}]
    assert check(named(one, "RFAs to the owner", ["acme"], (A,)), "RFAs to the owner.", one) == "c"
    # A ref cited by a party it does not hold fails.
    outside = named(TWO, "RFAs to Doe", ["doe"], (A,))
    outside.put("acme", A, "made", "named", "RFAs to Doe", 0)
    assert check(outside, "RFAs to Doe.", TWO) == "c"
    nowho = named(TWO, "RFAs to Doe", ["doe"], (A,))
    nowho.cells[("doe", A)]["ref"] = None
    assert check(nowho, "RFAs to Doe.", TWO) == "c"


@pytest.mark.parametrize(
    ("words", "quote", "who", "want"),
    [
        # The words name one party, the ref holds another: the read has the wrong party (both reads alike).
        ("RFAs to Doe.", "RFAs to Doe", ["acme"], "c"),
        ("Send RFAs to Acme Freight.", "Send RFAs to Acme Freight", ["doe"], "c"),
        # "All" for one: the words name Doe alone and point at no one else.
        ("RFAs to Doe.", "RFAs to Doe", ["doe", "acme"], "c"),
        # A group less the parties its words leave out, by name or by verified role.
        ("RFAs to everyone except Acme.", "RFAs to everyone except Acme", ["doe"], "ok"),
        (
            "RFAs to all defendants other than the driver.",
            "RFAs to all defendants other than the driver",
            ["acme"],
            "ok",
        ),
        ("RFAs to all defendants other than the owner.", "RFAs to all defendants other than the owner", ["doe"], "ok"),
        ("RFAs, but not to Acme.", "RFAs, but not to Acme", ["doe"], "ok"),
        # Words that point at no one reach everyone; a group word reaches whom the read says.
        ("RFAs to both.", "RFAs to both", ["doe", "acme"], "ok"),
        ("No RFAs at all.", "No RFAs at all", ["doe", "acme"], "ok"),
    ],
)
def test_c_the_ref_holds_exactly_the_parties_its_words_point_at(
    words: str, quote: str, who: list[str], want: str
) -> None:
    r = named(TWO, quote, who, (A,))
    for p in TWO:
        if p["id"] not in who:  # a party the words leave out is refused by those words
            r.put(str(p["id"]), A, "not_made", "refused", quote, None)
    assert check(r, words, TWO) == want


def test_an_answer_round_whose_reads_fail_a_check_holds_and_frozen_cells_never_settle_it() -> None:
    """The reviewer's A16 class: round one settled every cell; both answer reads fail a check. Nothing verified the
    answer, so it holds, whatever the frozen cells say."""
    words = "Send Doe the RFAs and Acme the RFPs."
    r = named(TWO, "Send Doe the RFAs", ["doe"], (A,))
    r.put("acme", R, "made", "named", "Acme the RFPs", r.ref("Acme the RFPs", ["acme"]))
    first = sd.settle([r.read(), r.read()], words, TWO, W3)
    assert first.settled
    frozen, opened = sd.restored(sd.stored(first))
    bad = copy.deepcopy(r)
    bad.put("acme", S, "not_made", "limited", "Just SROGs, nothing else", None)  # not the firm's words: check a
    for answer_reads in ([bad.read(), bad.read()], [bad.read(), r.read()]):
        held = sd.settle(answer_reads, (words, "Just RFAs to Doe."), TWO, W3, frozen, opened)
        assert not held.settled and held.gaps
    calm = sd.settle([r.read(), r.read()], (words, "Yes, as written."), TWO, W3, frozen, opened)
    assert lines(calm, TWO) == [["doe", A, sd.NAMED], ["acme", R, sd.NAMED]]


def test_d_and_f_every_named_party_and_every_set_name_is_accounted_for() -> None:
    r = named(TWO, "RFAs to Doe", ["doe"], (A,))
    assert check(r, "RFAs to Doe. Acme was there.", TWO) == "d"
    r.passing.append({"party": "ACME FREIGHT, LLC", "quote": "Acme was there"})
    assert check(r, "RFAs to Doe. Acme was there.", TWO) == "ok"
    assert check(named(TWO, "RFAs to Doe", ["doe"], (A,)), "RFAs to Doe. No FROGs.", TWO) == "f"
    assert check(named(TWO, "RFAs to Doe", ["doe"], (A,)), "RFAs to Doe and RFIs.", TWO) == "f"


def test_a_malformed_or_partial_read_is_read_again_never_the_firm() -> None:
    good = named(TWO, "RFAs to Doe", ["doe"], (A,)).read()
    partial = {**good, "cells": good["cells"][1:]}
    for bad in (None, {}, partial, {**good, "cells": [{**good["cells"][0], "state": "maybe"}, *good["cells"][1:]]}):
        got = sd.settle([bad, good], "RFAs to Doe.", TWO, W3)
        assert not got.settled and got.again == (0,) and got.disagreed
    assert sd.from_cells(partial, "RFAs to Doe.", TWO, W3).again == (0,)


# -- agreement and the tiebreak --------------------------------------------------------------------------------


def test_two_reads_agree_cell_by_cell_and_unsure_never_agrees() -> None:
    words = "RFAs to Doe."
    good = named(TWO, "RFAs to Doe", ["doe"], (A,)).read()
    got = sd.settle([good, copy.deepcopy(good)], words, TWO, W3)
    assert lines(got, TWO) == [["doe", A, sd.NAMED]] and not got.disagreed
    unsure = copy.deepcopy(good)
    unsure["cells"][1]["state"], unsure["cells"][1]["basis"] = "unsure", None
    both = sd.settle([unsure, copy.deepcopy(unsure)], words, TWO, W3)
    assert not both.settled and both.open == frozenset({("doe", A)}) and ("doe", S) in both.agreed


def test_the_tiebreak_settles_only_by_a_whole_table_never_mixed_cells() -> None:
    words = "RFAs to Doe and RFPs to Acme."
    ra = named(TWO, "RFAs to Doe", ["doe"], (A,))
    i = ra.ref("RFPs to Acme", ["acme"])
    ra.put("acme", R, "made", "named", "RFPs to Acme", i)
    a = ra.read()
    b = named(TWO, "RFAs to Doe and RFPs to Acme", ["doe", "acme"], (A, R)).read()  # both sets to both: wrong
    first = sd.settle([a, b], words, TWO, W3)
    assert first.disagreed and not first.settled
    assert lines(sd.settle([a, b, copy.deepcopy(a)], words, TWO, W3), TWO) == [
        ["doe", A, "named"],
        ["acme", R, "named"],
    ]
    mixed = named(TWO, "RFAs to Doe and RFPs to Acme", ["doe", "acme"], (A,)).read()  # A's RFAs, B's... neither whole
    assert sd.settle([a, b, mixed], words, TWO, W3).settled is False
    assert sd.TIEBREAK is True


# -- the answer round -------------------------------------------------------------------------------------------


def test_frozen_cells_never_change_and_an_answer_speaking_to_one_holds() -> None:
    words, answer = "Send discovery to Smith.", "The individual. And form rogs to the company too."
    r = Read(SMITHS)
    for pid in ("js", "st"):
        for st in W3:
            r.cells[(pid, st)] = {"state": "unsure", "basis": None, "quotes": ["Send discovery to Smith"], "ref": None}
    first = sd.settle([r.read(), r.read()], words, SMITHS, W3)
    frozen, opened = sd.restored(sd.stored(first))
    assert frozen == {(p, F): sd.OUT_NOT for p in ("js", "st")} and len(opened or ()) == 6
    ans = usual(SMITHS, "Send discovery to Smith", ["js"], ref="The individual")
    calm = sd.settle([ans.read(), ans.read()], (words, "The individual."), SMITHS, W3, frozen, opened)
    assert lines(calm, SMITHS) == [["js", st, sd.ANSWER] for st in W3]
    ans.put("st", F, "made", "named", "form rogs to the company too", ans.ref("form rogs to the company too", ["st"]))
    held = sd.settle([ans.read(), ans.read()], (words, answer), SMITHS, W3, frozen, opened)
    assert not held.settled and "round one settled" in held.gaps[0].why


ALPHA = {"id": "alpha", "name_as_printed": "ALPHA HAULING, INC.", "role": None}
BETA = {"id": "beta", "name_as_printed": "BETA LOGISTICS LLC", "role": None}
GAMMA = {"id": "gamma", "name_as_printed": "GAMMA ROE", "role": None}


def _answered(words: str, parties: list[dict[str, Any]], first: Read, answer: str, then: Read, **kw: Any) -> Any:
    """Round one, order.json's round trip, and the answer round: the answer's decision."""
    one = sd.settle([first.read(), first.read()], words, parties, W3, **kw)
    assert not one.settled and one.open == frozenset((str(p["id"]), st) for p in parties for st in sd.ALL_SETS)
    frozen, opened = sd.restored(sd.stored(one))
    assert frozen == {}  # nothing is frozen: every cell is the answer's to change
    return sd.settle([then.read(), then.read()], (words, answer), parties, W3, frozen, opened)


@pytest.mark.parametrize(
    ("words", "answer", "who"),
    [
        ("RFAs to the City.", "I meant Beta Logistics.", ["beta"]),
        ("Please send RFAs to the county.", "Sorry, Alpha Hauling and Beta.", ["alpha", "beta"]),
    ],
)
def test_a_question_where_no_party_gets_a_set_leaves_every_cell_open_and_a_correcting_answer_settles(
    words: str, answer: str, who: list[str]
) -> None:
    """The reads agree no eligible party gets a set (the request names no defendant): the question is who, so the
    answer may give any party a set; it must never meet a table frozen with nothing made."""
    parties = [ALPHA, BETA]
    quote = words.rstrip(".")
    first = Read(parties)
    for p in parties:  # not asked for any eligible party, quoting the words that name the set
        first.cells[(str(p["id"]), A)]["quotes"] = [quote]
    then = Read(parties)
    i = then.ref(answer.rstrip("."), who)
    for pid in who:
        then.put(pid, A, "made", "named", quote, i)
    got = _answered(words, parties, first, answer, then)
    assert lines(got, parties) == [[pid, A, sd.ANSWER] for pid in who]


def test_a_question_on_the_stated_count_leaves_every_cell_open_and_a_correcting_answer_settles() -> None:
    """The request states two parties, the reads give sets to one: the question is who, every cell open."""
    words, parties = "Send RFAs to the two trucking defendants, Alpha among them.", [ALPHA, BETA, GAMMA]
    first = named(parties, "Send RFAs to the two trucking defendants, Alpha among them", ["alpha"], (A,))
    assert sd.settle([first.read(), first.read()], words, parties, W3).settled  # with no count stated: settled
    then = named(parties, "Send RFAs to the two trucking defendants, Alpha among them", ["alpha", "beta"], (A,),
                 ref="Alpha and Beta")  # fmt: skip
    got = _answered(words, parties, first, "Alpha and Beta.", then, stated=2)
    assert lines(got, parties) == [["alpha", A, sd.ANSWER], ["beta", A, sd.ANSWER]]
    assert sd.settle([first.read(), first.read()], words, parties, W3, stated=1).settled  # the count agrees


def test_a_v6_job_waiting_on_its_answer_has_every_cell_open() -> None:
    assert sd.restored(None) == ({}, None) and sd.restored({}) == ({}, None)
    words, answer = "Send discovery to Smith.", "John."
    ans = usual(SMITHS, "Send discovery to Smith", ["js"], ref="John").read()
    got = sd.settle([ans, ans], (words, answer), SMITHS, W3, {}, None)
    assert lines(got, SMITHS) == [["js", st, sd.ANSWER] for st in W3]


def test_from_cells_checks_once_and_needs_no_agreement() -> None:
    good = usual(TWO, "Send discovery to Doe", ["doe"]).read()
    got = sd.from_cells(good, "Send discovery to Doe.", TWO, W3)
    assert lines(got, TWO) == [["doe", st, sd.GENERAL] for st in W3]
    assert not sd.from_cells(good, "Send discovery to Doe. RFAs to Acme.", TWO, W3).settled  # check f


def test_the_meaning_readers_are_gone() -> None:
    gone = ("_ALL_WORD", "_GENERAL", "_REPLACES", "_NOTHING_ELSE", "_APPOSITIVE_BEFORE", "_APPOSITIVE_AFTER",
            "_ONLY_AFTER", "REFUSALS_SETTLE", "Words", "_reach", "named_in", "_segment", "refused", "_list_end",
            "_limits", "_asked_for", "_excepted", "_left_out", "_general_asks", "_usual", "_entries",
            "_every_party_decided", "decide", "_split", "resolved", "_replaces", "_changed", "settle_answer",
            "_merged", "_party_only", "negated")  # fmt: skip
    assert [g for g in gone if hasattr(sd, g)] == []
    assert importlib.util.find_spec("records_contract.set_clauses") is None  # the clause reader is deleted


# -- one home ------------------------------------------------------------------------------------------------

#: The modules that may read set names from words, and why: the decision; the counts and a job with no order;
#: a mention for the library check and a revision's stop (no order exists there); a revision's own targets.
MAY_READ = {
    "packs.law_ca.documents.sets_decided": "the one decision",
    "packs.law_ca.documents.propounded": "the counts, and _legacy_sets for a job with no order",
    "packs.law_ca.documents.forms_step": "library (a mention, never a decision) and revise_stop (no order)",
    "packs.law_ca.documents.revise.named": "a revision's targets (no order)",
    "packs.law_ca.documents.reply_read": "the reply step's two reads, each quote and set name checked as here",
}


def _names_used(mod: types.ModuleType) -> set[str]:
    """Every global and attribute name the module's own functions and classes use (their code objects)."""
    out: set[str] = set()
    todo = [
        getattr(v, "__code__", None)
        for v in [*vars(mod).values(), *(m for c in vars(mod).values() if inspect.isclass(c) for m in vars(c).values())]
        if getattr(v, "__module__", None) == mod.__name__
    ]
    while todo:
        code = todo.pop()
        if code is None:
            continue
        out |= set(code.co_names)
        todo += [c for c in code.co_consts if isinstance(c, types.CodeType)]
    return out


def _reads_sets(mod: types.ModuleType) -> bool:
    """It holds the grammar of set names and calls one of its readers, or reads the sets of a job with no order."""
    holds = any(v is set_names for v in vars(mod).values())
    used = _names_used(mod)
    return (holds and bool(used & {"mentions", "types", "residue", "filed"})) or "_legacy_sets" in used


def test_no_module_reads_sets_from_words_but_the_decision() -> None:
    import packs.law_ca.documents as documents

    names = [m.name for m in pkgutil.walk_packages(documents.__path__, "packs.law_ca.documents.")]
    readers = {n for n in names if _reads_sets(importlib.import_module(n))}
    assert readers <= set(MAY_READ), sorted(readers - set(MAY_READ))
    assert "packs.law_ca.documents.sets_decided" in readers  # the instrument can find a reader
    # The order step reads the decision, never the words: the retired readers are gone for good.
    from packs.law_ca.documents import planned

    for gone in ("form_wanted", "_asked_sets", "_quoted", "_rebuilt", "SETS_DIFFER", "set_names"):
        assert not hasattr(planned, gone), gone
    assert not hasattr(propounded, "answered") and not hasattr(propounded, "Asked")
    assert set(propounded.read("RFAs").__dataclass_fields__) == {"counts", "untied", "waived"}  # no sets here
