"""What propounded.py still reads from the firm's words (packs/law_ca/documents/propounded.py), and what it is told.

Since the design of #4611 which sets each party gets is the order's (documents/sets_decided.py); propounded.py
reads only the counts and a waiver, and, for a job with no order (a revision, a job past its draft before the
plan), the sets as before through the one grammar (``_legacy_sets``, records_contract/set_names.py). The
drafter is told the order's Word sets and why, from the lines' sources. Every phrasing here is invented.
"""

from __future__ import annotations

import pytest

from packs.law_ca.documents import planned
from packs.law_ca.documents import propounded as p

S, A, R, F = p.SROGS, p.RFAS, p.RFPS, p.FROGS


@pytest.mark.parametrize(
    ("words", "sets"),
    [
        ("Please send form rogs to the driver.", (F,)),
        ("Form/Special Interrogatories, RFAs, RFPDs", (S, A, R, F)),
        ("form and special interrogatories", (S, F)),
        ("Frogs, Srogs and RPDs to the owner", (S, R, F)),
        ("Please prepare interrogatories to the driver.", (S,)),
        ("Send roggs to Gamma Example Inc.", (S,)),
        # Not built from: the form's number, inspection demands, an apostrophe plural.
        ("DISC-001 and inspection demands", (R, F)),
        ("RFA's and SROG's", (S, A)),
    ],
)
def test_a_job_with_no_order_reads_its_named_sets_by_the_one_grammar(words: str, sets: tuple[str, ...]) -> None:
    assert p._legacy_sets(words) == (sets, True)


def test_a_job_with_no_order_and_no_set_named_means_the_default_sets() -> None:
    assert p._legacy_sets("Propound discovery to the owner.") == ((S, A, R), False)
    assert p._legacy_sets("Propound discovery to the owner.", True) == ((S, A, R, F), False)
    # An answer to the version 5 choice question spelled the set types as codes.
    assert p._legacy_sets("special_interrogatories, requests_for_admission") == ((S, A), True)


def test_a_count_belongs_to_its_set_and_the_form_has_none() -> None:
    said = p.read("40 specially prepared interrogatories and 125 to 150 RFAs, 40 form interrogatories")
    assert (said.counts[S].low, said.counts[S].high) == (40, 40)
    assert (said.counts[A].low, said.counts[A].high) == (125, 150)
    assert F not in said.counts
    assert p.read("no more than 10 RFPs").counts[R].high == 10


def test_the_counts_are_read_from_the_new_words_and_the_firms_answer() -> None:
    ask = "Send 20 RFAs to the driver please.\n\nOn Mon, Jan 5, 2026, Jane Example wrote:\n> 90 RFPs to the owner"
    said = p.read(p.words(ask, {}))
    assert R not in said.counts and said.counts[A].low == 20  # the quoted history's count is not this request's
    assert p.read(p.words(ask, {"set_unclear": "and 30 special interrogatories"})).counts[S].low == 30


def _line(n: int, set_type: str, source: str | None) -> planned.Line:
    return planned.Line(n, set_type, "BETA EXAMPLE LLC", None, source)


def test_the_drafter_is_told_the_orders_word_sets_and_why_from_their_source() -> None:
    usual = [_line(1, S, "general"), _line(2, A, "general"), _line(3, R, "general")]
    assert "a request that names no kind of set means all three" in p.told("Send discovery.", {}, usual)
    less = [_line(1, S, "general"), _line(2, R, "general")]
    said = p.told("Send discovery, but no RFAs.", {}, less)
    assert "less the ones it leaves out): special interrogatories; requests for production." in said
    named = [_line(1, A, "named"), _line(2, F, "named")]
    said = p.told("RFAs and FROGs to Beta.", {}, named)
    assert "(the request names them): requests for admission." in said and "code fills them" in said
    answered = [_line(1, A, "answer")]
    assert "the firm's answer to our question name them" in p.told("Send discovery.", {"set_unclear": "RFAs"}, answered)
    # The form the usual sets brought in is never said to be named by the firm.
    default = [*usual, _line(4, F, "default")]
    said = p.told("Send discovery.", {}, default)
    assert "Code also fills form interrogatories" in said and "also names form" not in said


def test_a_form_only_order_tells_the_drafter_to_make_no_document() -> None:
    said = p.told("Please send form rogs to the driver.", {}, [_line(1, F, "named")])
    assert "make no document" in said and '"set_unclear"' not in said


def test_the_words_never_change_the_sets_the_lines_hold() -> None:
    """A request naming all three, whose order holds one set, tells the drafter that one set only."""
    said = p.told("SROGs, RFAs and RFPs to Beta, but RFAs only for Beta.", {}, [_line(1, A, "named")])
    assert "(the request names them): requests for admission." in said
    assert "special interrogatories" not in said.split("A set of special")[0]
