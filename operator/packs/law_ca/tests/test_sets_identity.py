"""Clear Word-only requests stay identical (design of #4611, section 7), with invented parties.

For words with no negation and no mention of the form, the one decision (documents/sets_decided.py) gives the
lines today's read gave, and the drafter is told exactly what main told it: the sha256 of ``told`` below is
main's own (08dfaf70a, probes/m9.txt), and the lines are pinned as sets x parties.
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from packs.law_ca.documents import planned, propounded, sets_decided

S, A, R = propounded.SROGS, propounded.RFAS, propounded.RFPS
ONE = [{"id": "p1", "name_as_printed": "SMITH, PAT", "role": {"value": "driver"}}]
TWO = [*ONE, {"id": "p2", "name_as_printed": "ACME EXAMPLE INC", "role": None}]
USUAL = "af9bd7786d9ac07bf331d453b7e7e7db154eeffcff77e4de03bb7c31194e1e0d"


def _s(set_type: str, quote: str) -> dict[str, Any]:
    return {"set_type": set_type, "for": "all", "for_quote": quote, "not_for": None, "not_for_quote": None}


@pytest.mark.parametrize(
    ("ask", "parties", "read", "sets", "told_sha"),
    [
        ("Please send the usual discovery to the defendant.", ONE,
         {"general": {"for": "all", "quote": "the usual discovery"}}, (S, A, R), USUAL),
        ("rogs, rfas, rfps to Smith", ONE, {"sets": [_s(x, "rogs, rfas, rfps to Smith") for x in (S, A, R)]}, (S, A, R),
         "bfbd4fb59854d75c7a987fe7004a3d6ee23eedadd2501438d24e7afa619ac839"),
        ("Send 125 to 150 special interrogatories and 50 RFAs to Acme, waive the 35 limit.",
         [{"id": "p1", "name_as_printed": "ACME EXAMPLE INC", "role": None}],
         {"sets": [_s(S, "125 to 150 special interrogatories"), _s(A, "50 RFAs to Acme")]}, (S, A),
         "615925a718e99af043f83a924722e031eca6c598606098b33314c713d212c719"),
        ("Please propound discovery to Jane Doe.", ONE,
         {"general": {"for": "all", "quote": "propound discovery to Jane Doe"}}, (S, A, R), USUAL),
        ("RFAs only to the driver", ONE, {"sets": [_s(A, "RFAs only to the driver")]}, (A,),
         "56f9e33599aebc4a1330f22a87b4183148bd41426ef062a0a5f6caf9c8cc036d"),
        ("Propound SROGs and RPDs (no more than 35 each) on all defendants", TWO,
         {"sets": [_s(S, "Propound SROGs and RPDs"), _s(R, "Propound SROGs and RPDs")]}, (S, R),
         "2c3d86ee9913e2a20c3a0627f3b56541b90f41247beca1bac76e505be6516b6b"),
        ("Please handle the Doe matter.", ONE, {}, (S, A, R), USUAL),
    ],
)  # fmt: skip
def test_clear_word_only_requests_tell_the_drafter_exactly_what_main_told(
    ask: str, parties: list[dict[str, Any]], read: dict[str, Any], sets: tuple[str, ...], told_sha: str
) -> None:
    decided = sets_decided.decide(read, ask, parties, False)
    assert decided.settled, decided.gaps
    got = sets_decided.lines_of(decided, parties)
    assert [(pid, st) for pid, st, _ in got] == [(str(p["id"]), st) for p in parties for st in sets]
    plan = [planned.Line(n, st, "X", None, src) for n, (_, st, src) in enumerate(got, 1)]
    assert hashlib.sha256(propounded.told(ask, {}, plan).encode()).hexdigest() == told_sha
    # A job with no order (a revision) is told the same from the words alone.
    assert hashlib.sha256(propounded.told(ask, {}).encode()).hexdigest() == told_sha


def test_the_one_intended_difference_interrogs_is_now_read_as_special_interrogatories() -> None:
    """Main read "interrogs" as no set at all and told the drafter all three (probes/m9.txt, sha USUAL); the one
    grammar reads it as special interrogatories (design section 4), so the drafter is told that set alone."""
    ask = "Send interrogs to Smith"
    decided = sets_decided.decide({"sets": [_s(S, ask)]}, ask, ONE, False)
    assert [st for _, st, _ in sets_decided.lines_of(decided, ONE)] == [S]
    said = propounded.told(ask, {}, [planned.Line(1, S, "SMITH, PAT", None, "named")])
    assert hashlib.sha256(said.encode()).hexdigest() != USUAL
    assert "(the request names them): special interrogatories." in said
