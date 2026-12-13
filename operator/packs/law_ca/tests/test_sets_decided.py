"""Which sets each party gets: the one decision (packs/law_ca/documents/sets_decided.py), with invented parties.

A set is made only when the planner's declared read and code's own readers agree: the quote in the words, in one
sentence, naming the set by the one grammar, in no negated clause, for the parties code reads from that set's
own words. A set is left out only by a refusal both read. Anything else asks the firm once; its answer is
settled the same way. Every request, name and answer here is invented.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import types
from typing import Any

import pytest

from packs.law_ca.documents import propounded, sets_decided
from records_contract import set_names

S, A, R, F = propounded.SROGS, propounded.RFAS, propounded.RFPS, propounded.FROGS
SHORT = {S: "SROG", A: "RFA", R: "RFP", F: "FROG"}
DOE = {"id": "doe", "name_as_printed": "DOE, JANE", "role": {"value": "driver"}}
ACME = {"id": "acme", "name_as_printed": "ACME FREIGHT, LLC", "role": {"value": "owner"}}
JS = {"id": "js", "name_as_printed": "JOHN SMITH", "role": None}
ST = {"id": "st", "name_as_printed": "SMITH TRUCKING, INC.", "role": None}
NOROLE = [{**DOE, "role": None}, {**ACME, "role": None}]
TWO, ONE, SMITHS = [DOE, ACME], [DOE], [JS, ST]


def s(t: str, for_: Any = None, fq: str | None = None, not_for: Any = None, nq: str | None = None) -> dict[str, Any]:
    return {"set_type": t, "for": for_, "for_quote": fq, "not_for": not_for, "not_for_quote": nq}


def g(quote: str, for_: Any = "all") -> dict[str, Any]:
    return {"for": for_, "quote": quote}


def lines(d: sets_decided.Decision, parties: list[dict[str, Any]]) -> str:
    """The decision as "SET>party ...", or "ASK" when it is not settled."""
    if not d.settled:
        return "ASK"
    return " ".join(f"{SHORT[st]}>{pid}" for pid, st, _ in sets_decided.lines_of(d, parties))


def decide(read: dict[str, Any], words: str, parties: list[dict[str, Any]], ready: bool = False) -> str:
    return lines(sets_decided.decide(read, words, parties, ready), parties)


# -- refusals of a Word set (design4611/main_f7.py: each of these got the refused set on main) -------------------


@pytest.mark.parametrize(
    ("words", "parties", "read", "want"),
    [
        ("Send discovery to Jane Doe, but no RFAs this time.", ONE,
         {"general": g("Send discovery to Jane Doe"), "sets": [s(A, None, None, "all", "no RFAs this time")]},
         "SROG>doe RFP>doe"),
        ("Everything except requests for admission.", ONE,
         {"general": g("Everything"), "sets": [s(A, None, None, "all", "except requests for admission")]},
         "SROG>doe RFP>doe"),
        ("Usual discovery to Acme without the RFPs or RFAs", [ACME],
         {"general": g("Usual discovery to Acme"),
          "sets": [s(R, None, None, "all", "without the RFPs or RFAs"), s(A, None, None, "all", "without the RFPs or RFAs")]},
         "SROG>acme"),
        ("SROGs and RFPs to Doe, skip the RFAs", ONE,
         {"sets": [s(S, "all", "SROGs and RFPs to Doe"), s(R, "all", "SROGs and RFPs to Doe"),
                   s(A, None, None, "all", "skip the RFAs")]},
         "SROG>doe RFP>doe"),
        ("Send discovery to Doe. Not sure we need RFAs.", ONE,
         {"general": g("Send discovery to Doe"), "sets": [s(A, None, None, "all", "Not sure we need RFAs")]}, "ASK"),
        ("Please send the usual, we already served RFPs.", ONE,
         {"general": g("Please send the usual"), "sets": [s(R, None, None, "all", "we already served RFPs")]},
         "SROG>doe RFA>doe"),
        ("Send SI, RFA, RFP, FI to Smith", [JS],
         {"sets": [s(x, "all", "Send SI, RFA, RFP, FI to Smith") for x in (S, A, R, F)]},
         "SROG>js RFA>js RFP>js FROG>js"),
        ("RFAs to the driver and RFPs to the owner", TWO,
         {"sets": [s(A, ["DOE, JANE"], "RFAs to the driver"), s(R, ["ACME FREIGHT, LLC"], "RFPs to the owner")]},
         "RFA>doe RFP>acme"),
    ],
)  # fmt: skip
def test_a_word_set_refused_is_not_made(
    words: str, parties: list[dict[str, Any]], read: dict[str, Any], want: str
) -> None:
    assert decide(read, words, parties) == want


def test_a_refusal_only_one_reader_finds_asks() -> None:
    """The planner reads a refusal the words do not say, or the words refuse a set the planner wants: asked."""
    words = "Send discovery to Jane Doe, but no RFAs this time."
    assert (
        decide({"general": g("Send discovery to Jane Doe"), "sets": [s(A, "all", "no RFAs this time")]}, words, ONE)
        == "ASK"
    )
    assert decide({"general": g("Send discovery to Jane Doe")}, words, ONE) == "ASK"  # the refusal unaccounted


# -- the form ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "parties", "read", "want"),
    [
        ("FROGs to the owner", TWO, {"sets": [s(F, ["ACME FREIGHT, LLC"], "FROGs to the owner")]}, "FROG>acme"),
        ("FROGs to the owner; RFAs and RFPs to both defendants.", TWO,
         {"sets": [s(F, ["Acme Freight"], "FROGs to the owner"), s(A, "all", "RFAs and RFPs to both defendants"),
                   s(R, "all", "RFAs and RFPs to both defendants")]},
         "RFA>doe RFP>doe RFA>acme RFP>acme FROG>acme"),
        ("FROGs to all defendants except Acme.", TWO,
         {"sets": [s(F, "all", "FROGs to all defendants", ["Acme"], "except Acme")]}, "FROG>doe"),
        ("RFAs and RFPs to both defendants, no form rogs.", TWO,
         {"sets": [s(A, "all", "RFAs and RFPs to both defendants"), s(R, "all", "RFAs and RFPs to both defendants"),
                   s(F, None, None, "all", "no form rogs")]},
         "RFA>doe RFP>doe RFA>acme RFP>acme"),
        ("Send discovery to the driver", TWO, {"general": g("Send discovery to the driver", ["DOE, JANE"])},
         "SROG>doe RFA>doe RFP>doe FROG>doe"),
        ("Send the usual discovery including FROGs to both defendants.", TWO,
         {"general": g("the usual discovery"), "sets": [s(F, "all", "including FROGs to both defendants")]},
         "SROG>doe RFA>doe RFP>doe FROG>doe SROG>acme RFA>acme RFP>acme FROG>acme"),
        ("Send discovery to Jane Doe. Don't forget the form rogs.", ONE,
         {"general": g("Send discovery to Jane Doe"), "sets": [s(F, "all", "Don't forget the form rogs")]}, "ASK"),
        ("SROGs, RFAs and FROGs to the defendants; FROGs only to whoever was driving.", SMITHS,
         {"sets": [s(S, "all", "SROGs, RFAs and FROGs to the defendants"),
                   s(A, "all", "SROGs, RFAs and FROGs to the defendants")]}, "ASK"),
    ],
)  # fmt: skip
def test_the_form_is_decided_by_both_readers(
    words: str, parties: list[dict[str, Any]], read: dict[str, Any], want: str
) -> None:
    assert decide(read, words, parties, ready=True) == want


def test_a_quote_in_the_wrong_direction_or_for_the_wrong_party_asks() -> None:
    """probes/p3.py A, B, C: each read on main's per-party form check passed; here each asks."""
    # A: the refusal's own words declared as asking for the form.
    a = {"general": g("Send discovery to Jane Doe"), "sets": [s(F, "all", "no form rogs")]}
    assert decide(a, "Send discovery to Jane Doe, but no form rogs.", ONE, True) == "ASK"
    # B: parties swapped, the same quote in both lists.
    b = {"sets": [s(F, ["Acme Freight"], "FROGs to Jane Doe", ["Jane Doe"], "FROGs to Jane Doe")]}
    assert decide(b, "FROGs to Jane Doe, not to Acme.", TWO, True) == "ASK"
    # C: "No form rogs." declared as asking for the form.
    c = {"sets": [s(A, "all", "Send RFAs to Doe"), s(F, "all", "No form rogs")]}
    assert decide(c, "Send RFAs to Doe. Use the form we used last time. No form rogs.", ONE, True) == "ASK"
    # Not built from: "for all" declared on words that name one party.
    assert decide({"sets": [s(F, "all", "FROGs to the owner")]}, "FROGs to the owner", TWO, True) == "ASK"


def test_a_name_two_parties_share_asks_and_a_full_name_settles() -> None:
    """probes/p3.py D and L: "Smith" of two Smiths asks; "Smith Trucking" picks the company."""
    assert (
        decide({"sets": [s(F, ["Smith"], "Form rogs to Smith only")]}, "Form rogs to Smith only.", SMITHS, True)
        == "ASK"
    )
    read = {"sets": [s(F, ["Smith Trucking"], "FROGs to Smith Trucking only")]}
    assert decide(read, "FROGs to Smith Trucking only.", SMITHS, True) == "FROG>st"
    # Not built from: a given name and surname picks the person, though the company shares the surname.
    assert decide({"sets": [s(A, ["John Smith"], "RFAs to John Smith")]}, "RFAs to John Smith.", SMITHS) == "RFA>js"


def test_count_and_limit_words_are_not_negation() -> None:
    """Risk 7: "no more than", "not to exceed", "no limit" state a count or waive a limit; they refuse nothing."""
    cases = [
        ("Send no more than 35 RFAs to Doe.", {"sets": [s(A, "all", "Send no more than 35 RFAs to Doe")]}, "RFA>doe"),
        ("Propound SROGs and RPDs (no more than 35 each) on the defendant",
         {"sets": [s(S, "all", "Propound SROGs and RPDs"), s(R, "all", "Propound SROGs and RPDs")]}, "SROG>doe RFP>doe"),
        ("Special interrogatories, not to exceed 50, to Doe.",
         {"sets": [s(S, "all", "Special interrogatories, not to exceed 50, to Doe")]}, "SROG>doe"),
        ("RFAs to Doe with no limit on the number.", {"sets": [s(A, "all", "RFAs to Doe with no limit")]}, "RFA>doe"),
    ]  # fmt: skip
    for words, read, want in cases:
        assert decide(read, words, ONE) == want, words


@pytest.mark.parametrize(
    ("words", "parties", "read", "want"),
    [
        # Risk 3: an unknown compound is never the bare noun.
        ("Send the P-ROGs to Doe.", ONE, {"sets": [s(S, "all", "Send the P-ROGs to Doe")]}, "ASK"),
        # Risk 4: the exception read by the refusal reader, the parties only from un-negated words.
        ("FROGs to Jane Doe, not to Acme.", TWO, {"sets": [s(F, ["Jane Doe"], "FROGs to Jane Doe", ["Acme"], "not to Acme")]},
         "FROG>doe"),
        # Risk 5: each set's own words.
        ("FROGs to John Smith, RFAs to both.", SMITHS,
         {"sets": [s(F, ["John Smith"], "FROGs to John Smith"), s(A, "all", "RFAs to both")]}, "RFA>js FROG>js RFA>st"),
        # Risk 6: "already served" is a refusal.
        ("Send discovery to the defendants. We already served form interrogatories last month.", TWO,
         {"general": g("Send discovery to the defendants"), "sets": [s(F, None, None, "all", "already served form interrogatories")]},
         "SROG>doe RFA>doe RFP>doe SROG>acme RFA>acme RFP>acme"),
        # Risk 8: a party's name is never a set-like word.
        ("Send discovery to Rogers.", [{"id": "r", "name_as_printed": "ROGERS, DANA", "role": None}],
         {"general": g("Send discovery to Rogers")}, "SROG>r RFA>r RFP>r FROG>r"),
        # Risk 9: no set read inside a party's printed name.
        ("Send RFAs to SI Trucking.", [{"id": "si", "name_as_printed": "SI TRUCKING, INC.", "role": None}],
         {"sets": [s(A, "all", "Send RFAs to SI Trucking")]}, "RFA>si"),
        # Risk 11: a role no party is verified to hold asks.
        ("FROGs to the owner", NOROLE, {"sets": [s(F, ["the owner"], "FROGs to the owner")]}, "ASK"),
        # Risk 12: a negated set that is the subject of a statement is not a refusal.
        ("No FROGs were served last time, so include them for Doe.", ONE,
         {"sets": [s(F, None, None, "all", "No FROGs were served last time")]}, "ASK"),
        ("No FROGs yet? Please send them to Doe.", ONE, {"sets": [s(F, "all", "No FROGs yet")]}, "ASK"),
    ],
)  # fmt: skip
def test_the_designs_risks(words: str, parties: list[dict[str, Any]], read: dict[str, Any], want: str) -> None:
    assert decide(read, words, parties, ready=True) == want


def test_a_request_naming_no_set_gets_the_usual_sets_with_no_read_at_all() -> None:
    assert decide({}, "Please handle the Doe matter.", ONE) == "SROG>doe RFA>doe RFP>doe"
    assert decide({}, "Please handle the Doe matter.", ONE, ready=True) == "SROG>doe RFA>doe RFP>doe FROG>doe"
    # A request that mentions the form is never given or refused it by the usual sets: asked.
    for words in ("Send discovery to Acme but no form rogs.", "Please get FROGs out to Smith.", "f rogs to the driver"):
        assert decide({}, words, ONE, ready=True) == "ASK", words


# -- the firm's answer to the one question (design4611/answers.py, corrected) ----------------------------------

Q1 = (
    "Send discovery to Jane Doe and Acme. Don't forget the form rogs.",
    {"sets": [s(F, "all", "Don't forget the form rogs")], "general": g("Send discovery to Jane Doe and Acme")},
)
Q2 = ("Form rogs to Smith only.", {"sets": [s(F, ["Smith"], "Form rogs to Smith only")]})
Q3 = (
    "SROGs, RFAs and FROGs to the defendants; FROGs only to whoever was driving.",
    {
        "sets": [
            s(S, "all", "SROGs, RFAs and FROGs to the defendants"),
            s(A, "all", "SROGs, RFAs and FROGs to the defendants"),
        ]
    },
)
WORDS_BOTH = "SROG>doe RFA>doe RFP>doe {d}SROG>acme RFA>acme RFP>acme{a}"


@pytest.mark.parametrize(
    ("q", "parties", "answer", "said", "want"),
    [
        (Q1, TWO, "Yes, send the form rogs too.", {"sets": [s(F, "all", "send the form rogs too")]},
         WORDS_BOTH.format(d="FROG>doe ", a=" FROG>acme")),
        (Q1, TWO, "Jane Doe", {"sets": [s(F, ["Jane Doe"], "Jane Doe")]}, WORDS_BOTH.format(d="FROG>doe ", a="")),
        (Q1, TWO, "Both.", {"sets": [s(F, "all", "Both")]}, WORDS_BOTH.format(d="FROG>doe ", a=" FROG>acme")),
        (Q1, TWO, "the driver", {}, WORDS_BOTH.format(d="FROG>doe ", a="")),
        (Q1, TWO, "No FROGs.", {"sets": [s(F, None, None, "all", "No FROGs")]}, WORDS_BOTH.format(d="", a="")),
        # Risk 1: "only" after the party keeps the Word sets.
        (Q1, TWO, "FROGs to Acme only.", {"sets": [s(F, ["Acme"], "FROGs to Acme only")]},
         WORDS_BOTH.format(d="", a=" FROG>acme")),
        # Risk 2: says nothing usable about sets or parties.
        (Q1, TWO, "Whatever you think is best.", {}, "ASK"),
        (Q1, TWO, "Don't skip them.", {"sets": [s(F, "all", "Don't skip them")]}, "ASK"),
        # Risk 10 (a known limit): a party named only to leave it out settles nothing.
        (Q1, TWO, "Not for Acme.", {"sets": [s(F, ["Jane Doe"], "Not for Acme", ["Acme"], "Not for Acme")]}, "ASK"),
        (Q2, SMITHS, "John Smith", {"sets": [s(F, ["John Smith"], "John Smith")]}, "FROG>js"),
        (Q2, SMITHS, "Smith", {"sets": [s(F, ["Smith"], "Smith")]}, "ASK"),
        (Q2, SMITHS, "The trucking company.", {}, "FROG>st"),
        (Q2, SMITHS, "Both of them.", {}, "FROG>js FROG>st"),
        (Q2, SMITHS, "FROGs to John Smith, RFAs to both.",
         {"sets": [s(F, ["John Smith"], "FROGs to John Smith"), s(A, "all", "RFAs to both")]}, "RFA>js FROG>js RFA>st"),
        (Q3, SMITHS, "Just the RFAs and the FROGs, to John Smith only. No SROGs.",
         {"answer_mode": "replaces", "sets": [s(A, ["John Smith"], "Just the RFAs and the FROGs, to John Smith only"),
                                               s(F, ["John Smith"], "Just the RFAs and the FROGs, to John Smith only"),
                                               s(S, None, None, "all", "No SROGs")]}, "RFA>js FROG>js"),
        # The planner declares the answer replaces, code finds no "just"/"only" before the list: asked no more, held.
        (Q3, SMITHS, "RFAs and FROGs to John Smith.",
         {"answer_mode": "replaces", "sets": [s(A, ["John Smith"], "RFAs and FROGs to John Smith"),
                                               s(F, ["John Smith"], "RFAs and FROGs to John Smith")]}, "ASK"),
        (Q3, SMITHS, "FROGs to John Smith.", {"sets": [s(F, ["John Smith"], "FROGs to John Smith")]},
         "SROG>js RFA>js FROG>js SROG>st RFA>st"),
    ],
)  # fmt: skip
def test_answers(
    q: tuple[str, dict[str, Any]], parties: list[dict[str, Any]], answer: str, said: dict[str, Any], want: str
) -> None:
    request, read = q
    assert lines(sets_decided.decide(read, request, parties, True), parties) == "ASK"  # the question was asked
    one = {"sets": [*read.get("sets", []), *said.get("sets", [])], "general": read.get("general"),
           "answer_mode": said.get("answer_mode")}  # fmt: skip
    assert lines(sets_decided.settle_answer(one, request, answer, parties, True), parties) == want


def test_an_answer_that_changes_who_gets_a_settled_set_with_no_only_holds() -> None:
    request, read = Q1
    one = {**read, "sets": [*read["sets"], s(F, "all", "FROGs too"), s(A, ["Acme"], "RFAs to Acme alone")]}
    got = sets_decided.settle_answer(one, request, "FROGs too, and RFAs to Acme alone.", TWO, True)
    assert lines(got, TWO) == "ASK"


# -- one home ------------------------------------------------------------------------------------------------

#: The modules that may read set names from words, and why: the decision; the counts and a job with no order;
#: a mention for the library check and a revision's stop (no order exists there); a revision's own targets.
MAY_READ = {
    "packs.law_ca.documents.sets_decided": "the one decision",
    "packs.law_ca.documents.propounded": "the counts, and _legacy_sets for a job with no order",
    "packs.law_ca.documents.forms_step": "library (a mention, never a decision) and revise_stop (no order)",
    "packs.law_ca.documents.revise.named": "a revision's targets (no order)",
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
