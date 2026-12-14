"""The one invariant of which sets each party gets (packs/law_ca/documents/sets_decided.py), with invented parties.

Every cell (a party the request reaches, a set in play) ends with exactly one decision: made, backed by the firm's
words naming that set (or a general ask) and reaching that party; not made, backed by an agreed refusal; or the
standing default of a general ask ("just"/"only" limiting only the party it governs). A cell with no backing is a
gap and becomes the one question; a party the request names never ends silently "not covered"; and an answer
resolves only what its question was about. The second review's probes of #4611 (rvc/q1, q3, q4, q8, q9) are here as
cases, each with variations of our own, then a seeded property test over generated requests and planner reads.
"""

from __future__ import annotations

import random
from typing import Any

import pytest

from packs.law_ca.documents import propounded, sets_decided
from records_contract import order, set_names

S, A, R, F = propounded.SROGS, propounded.RFAS, propounded.RFPS, propounded.FROGS
SHORT = {S: "SROG", A: "RFA", R: "RFP", F: "FROG"}
DOE = {"id": "doe", "name_as_printed": "DOE, JANE", "role": {"value": "driver"}}
ACME = {"id": "acme", "name_as_printed": "ACME FREIGHT, LLC", "role": {"value": "owner"}}
PARK = {"id": "park", "name_as_printed": "LEE PARK", "role": None}
JS = {"id": "js", "name_as_printed": "JOHN SMITH", "role": None}
ST = {"id": "st", "name_as_printed": "SMITH TRUCKING, INC.", "role": None}
NOROLE = [{**DOE, "role": None}, {**ACME, "role": None}]
TWO = [DOE, ACME]
THREE = [JS, ST, {**ACME, "role": None}]


def s(t: str, for_: Any = None, fq: str | None = None, not_for: Any = None, nq: str | None = None) -> dict[str, Any]:
    return {"set_type": t, "for": for_, "for_quote": fq, "not_for": not_for, "not_for_quote": nq}


def g(quote: str, for_: Any = "all") -> dict[str, Any]:
    return {"for": for_, "quote": quote}


def show(d: sets_decided.Decision, parties: list[dict[str, Any]]) -> str:
    if not d.settled:
        return "ASK"
    return " ".join(f"{SHORT[st]}>{pid}" for pid, st, _ in sets_decided.lines_of(d, parties))


W3 = "SROG>{p} RFA>{p} RFP>{p}"


# -- q1: a refused set, a pronoun for another party, and negators that refuse nothing ------------------------

PARK_ONLY = [PARK]


@pytest.mark.parametrize(
    ("words", "parties", "read"),
    [
        ("Acme was already served form interrogatories; send them to Lee Park.", [{**ACME, "role": None}, PARK],
         {"sets": [s(F, None, None, ["ACME FREIGHT, LLC"], "Acme was already served form interrogatories")]}),
        ("Form rogs were already served on Acme. Please send them to Park too.", [{**ACME, "role": None}, PARK],
         {"sets": [s(F, None, None, ["ACME FREIGHT, LLC"], "Form rogs were already served on Acme")]}),
        ("Send discovery to Park. No FROGs were served last time, so include them.", PARK_ONLY,
         {"general": g("Send discovery to Park", ["LEE PARK"]), "sets": [s(F, None, None, "all", "No FROGs were served last time")]}),
        ("Send discovery to Park. We never served form rogs, so include them this round.", PARK_ONLY,
         {"general": g("Send discovery to Park", ["LEE PARK"]), "sets": [s(F, None, None, "all", "We never served form rogs")]}),
        ("Send discovery to Park, and don't skip the form rogs this time.", PARK_ONLY,
         {"general": g("Send discovery to Park", ["LEE PARK"]), "sets": [s(F, None, None, "all", "don't skip the form rogs this time")]}),
        ("Send discovery to Park, no need to hold off on the FROGs.", PARK_ONLY,
         {"general": g("Send discovery to Park", ["LEE PARK"]), "sets": [s(F, None, None, "all", "no need to hold off on the FROGs")]}),
        ("Send everything to Park, we haven't already served RFAs.", PARK_ONLY,
         {"general": g("Send everything to Park", ["LEE PARK"]), "sets": [s(A, None, None, "all", "we haven't already served RFAs")]}),
        ("Send discovery to Park. Without RFAs we cannot prove the case, so make sure they go out.", PARK_ONLY,
         {"general": g("Send discovery to Park", ["LEE PARK"]), "sets": [s(A, None, None, "all", "Without RFAs we cannot prove the case")]}),
        ("Please send discovery to Park. No RFAs? Please include them.", PARK_ONLY,
         {"general": g("Please send discovery to Park", ["LEE PARK"]), "sets": [s(A, None, None, "all", "No RFAs?")]}),
        ("Send discovery to Park. We already served RFAs on Acme but not on Park.", PARK_ONLY,
         {"general": g("Send discovery to Park", ["LEE PARK"]), "sets": [s(A, None, None, "all", "We already served RFAs on Acme")]}),
        # Variations of our own.
        ("RFPs already went to Acme; do them for Park too.", [{**ACME, "role": None}, PARK],
         {"sets": [s(R, None, None, ["ACME FREIGHT, LLC"], "RFPs already went to Acme")]}),
        ("Send discovery to Park. Don't leave out the RFAs.", PARK_ONLY,
         {"general": g("Send discovery to Park", ["LEE PARK"]), "sets": [s(A, None, None, "all", "Don't leave out the RFAs")]}),
    ],
)  # fmt: skip
def test_a_refusal_code_does_not_read_or_a_party_left_with_no_cell_asks(
    words: str, parties: list[dict[str, Any]], read: dict[str, Any]
) -> None:
    assert show(sets_decided.decide(read, words, parties, True), parties) == "ASK"


# -- q3, q4: role words with no verified role; a name two parties share; party-only answers -----------------


@pytest.mark.parametrize(
    ("words", "parties", "read"),
    [
        ("FROGs to the owner", NOROLE, {"sets": [s(F, "all", "FROGs to the owner")]}),
        ("FROGs to the owner", NOROLE[1:], {"sets": [s(F, "all", "FROGs to the owner")]}),
        ("Send discovery to the driver.", NOROLE[:1], {"general": g("Send discovery to the driver")}),
        ("Send discovery to the defendant.", TWO, {"general": g("Send discovery to the defendant")}),
        ("Send discovery to Smith.", [JS, ST], {"general": None}),
        # Variations of our own.
        ("RFAs to the employer.", NOROLE, {"sets": [s(A, "all", "RFAs to the employer")]}),
        ("Please send the usual discovery to the driver.", [{**DOE, "role": {"value": "driver"}}, {**ACME, "role": {"value": "driver"}}],
         {"general": g("the usual discovery to the driver")}),
    ],
)  # fmt: skip
def test_a_role_no_party_is_verified_to_hold_or_a_shared_name_asks(
    words: str, parties: list[dict[str, Any]], read: dict[str, Any]
) -> None:
    assert show(sets_decided.decide(read, words, parties, True), parties) == "ASK"


def test_a_verified_role_reaches_its_one_party() -> None:
    employer = [{**DOE, "role": None}, {**ACME, "role": None, "roles": [{"value": "employer"}]}]
    assert show(sets_decided.decide({"sets": [s(A, ["ACME FREIGHT, LLC"], "RFAs to the employer")]},
                                    "RFAs to the employer.", employer, False), employer) == "RFA>acme"  # fmt: skip


@pytest.mark.parametrize(
    ("request_words", "read", "answer", "want"),
    [
        # R2: the answer resolves the shared name only; Acme keeps its cell.
        ("RFAs to Smith and Acme.", {"sets": [s(A, ["John Smith", "Acme"], "RFAs to Smith and Acme")]}, "John Smith.",
         "RFA>js RFA>acme"),
        ("Send discovery to Smith and Acme.", {"general": g("Send discovery to Smith and Acme", ["John Smith", "Acme"])},
         "John Smith.", f"{W3.format(p='js')} {W3.format(p='acme')}"),
        # Variations: the other Smith, and the answer naming the company by its kind of name.
        ("RFAs to Smith and Acme.", {"sets": [s(A, ["Smith Trucking", "Acme"], "RFAs to Smith and Acme")]},
         "Smith Trucking.", "RFA>st RFA>acme"),
        ("FROGs to Smith, RFAs to Acme.", {"sets": [s(F, ["John Smith"], "FROGs to Smith"), s(A, ["Acme"], "RFAs to Acme")]},
         "John Smith", "FROG>js RFA>acme"),
    ],
)  # fmt: skip
def test_an_answer_to_which_party_resolves_that_name_only(
    request_words: str, read: dict[str, Any], answer: str, want: str
) -> None:
    assert show(sets_decided.decide(read, request_words, THREE, False), THREE) == "ASK"
    assert show(sets_decided.settle_answer(read, request_words, answer, THREE, False), THREE) == want


@pytest.mark.parametrize(
    ("answer", "want"),
    [
        ("Jane Doe.", f"{W3.format(p='doe')} FROG>doe"),
        ("Both.", f"{W3.format(p='doe')} FROG>doe {W3.format(p='acme')} FROG>acme"),
        # Variations: the company by name; an answer naming nobody.
        ("Acme Freight.", f"{W3.format(p='acme')} FROG>acme"),
        ("Whichever you think.", "ASK"),
    ],
)
def test_a_party_only_answer_settles_the_usual_sets_question(answer: str, want: str) -> None:
    """R5: "Send discovery to the driver." with no verified role asks; the answer names who gets the usual sets."""
    read = {"general": g("Send discovery to the driver", ["DOE, JANE"])}
    assert show(sets_decided.decide(read, "Send discovery to the driver.", NOROLE, True), NOROLE) == "ASK"
    got = sets_decided.settle_answer(read, "Send discovery to the driver.", answer, NOROLE, True)
    assert show(got, NOROLE) == want


# -- q8, q9: a general ask and named sets combine; "just/only" limits only its party ------------------------


@pytest.mark.parametrize(
    ("words", "read", "want"),
    [
        ("Send the usual discovery to the driver, and just RFAs to the owner.",
         {"general": g("Send the usual discovery to the driver", ["DOE, JANE"]), "sets": [s(A, ["ACME FREIGHT, LLC"], "just RFAs to the owner")]},
         f"{W3.format(p='doe')} RFA>acme"),
        ("Standard discovery to Jane Doe. RFAs only to Acme.",
         {"general": g("Standard discovery to Jane Doe", ["DOE, JANE"]), "sets": [s(A, ["ACME FREIGHT, LLC"], "RFAs only to Acme")]},
         f"{W3.format(p='doe')} RFA>acme"),
        ("Send discovery to both defendants. FROGs to the driver as well.",
         {"general": g("Send discovery to both defendants"), "sets": [s(F, ["DOE, JANE"], "FROGs to the driver as well")]},
         f"{W3.format(p='doe')} FROG>doe {W3.format(p='acme')}"),
        ("Send discovery to both defendants and include RFAs.",
         {"general": g("Send discovery to both defendants"), "sets": [s(A, "all", "include RFAs")]},
         f"{W3.format(p='doe')} {W3.format(p='acme')}"),
        ("Full set of discovery to Doe, plus document requests to Acme.",
         {"general": g("Full set of discovery to Doe", ["DOE, JANE"]), "sets": [s(R, ["ACME FREIGHT, LLC"], "document requests to Acme")]},
         f"{W3.format(p='doe')} RFP>acme"),
        ("RFAs and SROGs to Doe; RFPs to everyone.",
         {"sets": [s(A, ["DOE, JANE"], "RFAs and SROGs to Doe"), s(S, ["DOE, JANE"], "RFAs and SROGs to Doe"), s(R, "all", "RFPs to everyone")]},
         "SROG>doe RFA>doe RFP>doe RFP>acme"),
        # Variations of our own.
        ("Send discovery to both. Only RFPs to Acme.",
         {"general": g("Send discovery to both"), "sets": [s(R, ["ACME FREIGHT, LLC"], "Only RFPs to Acme")]},
         f"{W3.format(p='doe')} RFP>acme"),
        ("The usual discovery to Doe, and RFAs to Acme as well.",
         {"general": g("The usual discovery to Doe", ["DOE, JANE"]), "sets": [s(A, ["ACME FREIGHT, LLC"], "RFAs to Acme as well")]},
         f"{W3.format(p='doe')} RFA>acme"),
    ],
)  # fmt: skip
def test_a_general_ask_and_named_sets_combine_and_only_limits_its_own_party(
    words: str, read: dict[str, Any], want: str
) -> None:
    # The library is not ready, so no form comes with the usual sets (a named form still does).
    assert show(sets_decided.decide(read, words, TWO, False), TWO) == want


def test_no_party_the_request_names_is_silently_not_covered() -> None:
    """q9: the general ask's party keeps its sets; the reply names both parties."""
    words = "Send the usual discovery to the driver, and just RFAs to the owner."
    read = {"general": g("Send the usual discovery to the driver", ["DOE, JANE"]),
            "sets": [s(A, ["ACME FREIGHT, LLC"], "just RFAs to the owner")]}  # fmt: skip
    made = {"ending": order.PLANNED, "parties": TWO, "excluded": [], "lines": []}
    out = sets_decided.with_lines(made, sets_decided.decide(read, words, TWO, False), "discovery_set", "m")
    assert order.reply_lines(out) == ["This covers: 1. DOE, JANE; 2. ACME FREIGHT, LLC."]
    # A variation: the planner forgets the general ask: asked, never a silent drop of the driver.
    forgot = {"sets": read["sets"]}
    assert not sets_decided.decide(forgot, words, TWO, False).settled


# -- the property test ----------------------------------------------------------------------------------------

POOL = [JS, ST, {**ACME, "role": {"value": "owner"}}, {**DOE, "role": None}, PARK]
#: How a request may name each party: by a name all its own, a surname another party shares, or a role.
WHO = {"js": ["John Smith", "Smith"], "st": ["Smith Trucking", "Smith"], "acme": ["Acme", "the owner"],
       "doe": ["Jane Doe", "the driver"], "park": ["Lee Park", "Park"]}  # fmt: skip
SPELL = {S: ["SROGs", "special interrogatories"], A: ["RFAs", "requests for admission"],
         R: ["RFPs", "document requests"], F: ["FROGs", "form rogs"]}  # fmt: skip


def _clause(rng: random.Random, parties: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    """One clause of a request and the honest planner's read of it."""
    p = rng.choice(parties)
    who = rng.choice([*WHO[p["id"]], "both defendants"]) if len(parties) > 1 else rng.choice(WHO[p["id"]])
    target: Any = "all" if who == "both defendants" else [p["name_as_printed"]]
    st = rng.choice([S, A, R, F])
    word = rng.choice(SPELL[st])
    kind = rng.choice(["general", "named", "only", "refused", "pronoun"])
    if kind == "general":
        text = f"Send the usual discovery to {who}"
        return text, {"general": g(text, target)}
    if kind == "named":
        text = f"{word} to {who}"
        return text, {"sets": [s(st, target, text)]}
    if kind == "only":
        text = f"just {word} to {who}"
        return text, {"sets": [s(st, target, text)]}
    if kind == "refused":
        text = f"no {word} for {who}"
        return text, {"sets": [s(st, None, None, target, text)]}
    return f"send them to {who}", {}


def _request(rng: random.Random) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    parties = rng.sample(POOL, rng.randint(1, 3))
    texts, read = [], {"sets": [], "general": None}
    for _ in range(rng.randint(1, 3)):
        text, part = _clause(rng, parties)
        texts.append(text)
        read["sets"] += part.get("sets", [])
        read["general"] = part.get("general") or read["general"]
    return ". ".join(t[0].upper() + t[1:] for t in texts) + ".", read, parties


def _wrong(rng: random.Random, read: dict[str, Any], parties: list[dict[str, Any]]) -> dict[str, Any]:
    """The same read with one claim's parties or direction changed."""
    bad = {"sets": [dict(e) for e in read["sets"]], "general": read["general"]}
    if bad["sets"]:
        e = rng.choice(bad["sets"])
        other = [q["name_as_printed"] for q in parties]
        e["for"], e["not_for"] = (e["not_for"], e["for"]) if rng.random() < 0.5 else ([rng.choice(other)], e["not_for"])
        e["for_quote"], e["not_for_quote"] = e["for_quote"] or e["not_for_quote"], e["not_for_quote"]
    return bad


def _backed(cell: tuple[str, str], src: str, read: dict[str, Any], words: str, parties: list[dict[str, Any]]) -> bool:
    """A made cell is backed: a claim for its set quoting words that name it and naming its party (or all), or a
    general ask (or a request naming no set), for a default set."""
    pid, st = cell
    if src in (sets_decided.GENERAL, sets_decided.DEFAULT):
        return st in (*propounded.WORD_SETS, F) and (bool(sets_decided._general_asks(sets_decided.Words(words, ())))
                                                     or not set_names.types(words))  # fmt: skip
    for e in read["sets"]:
        quote = e.get("for_quote")
        if e["set_type"] != st or not quote or st not in set_names.types(quote) or order.quoted(quote, words) is False:
            continue
        ids = sets_decided._named_ids(e.get("for"), parties) or set()
        if pid in ids:
            return True
    return False


@pytest.mark.parametrize("seed", range(6))
def test_the_invariant_holds_over_generated_requests_and_reads(seed: int) -> None:
    rng = random.Random(seed)
    for _ in range(120):
        words, read, parties = _request(rng)
        for planner in (read, _wrong(rng, read, parties)):
            got = sets_decided.decide(planner, words, parties, rng.random() < 0.5)
            if not got.settled:
                continue
            named = sets_decided._ids_in(words, parties)[0]
            decided = {pid for pid, _ in (*got.made, *got.refused)}
            assert named <= decided, (words, planner, got)  # no named party silently dropped
            for cell, src in got.made.items():
                assert _backed(cell, src, planner, words, parties), (words, planner, cell, src)
            if planner is not read:  # a wrong read makes no cell the honest read does not
                honest = sets_decided.decide(read, words, parties, False)
                if honest.settled:
                    word_cells = {c for c in got.made if c[1] != F}
                    assert word_cells <= set(honest.made), (words, planner, got, honest)


@pytest.mark.parametrize("seed", range(3))
def test_an_answer_never_changes_a_cell_outside_its_question(seed: int) -> None:
    rng = random.Random(100 + seed)
    for _ in range(150):
        words, read, parties = _request(rng)
        first = sets_decided.decide(read, words, parties, False)
        if first.settled:
            continue
        p = rng.choice(parties)
        answer = rng.choice(WHO[p["id"]]) + "."
        got = sets_decided.settle_answer(read, words, answer, parties, False)
        if not got.settled:
            continue
        # A party sharing a surname with another had its cells in question until the answer said which it is.
        words_of = {q["id"]: set(q["name_as_printed"].lower().replace(",", " ").split()) for q in parties}
        shared = {i for i in words_of for j in words_of if i != j and words_of[i] & words_of[j] - {"inc.", "llc"}}
        kept = {q["id"] for q in sets_decided.resolved(words, answer, parties)} - shared
        opened = first.opened()
        for (pid, st), src in first.made.items():
            if st not in opened and sets_decided.USUAL not in opened and pid in kept:
                assert got.made.get((pid, st)) is not None, (words, answer, (pid, st), first, got)
