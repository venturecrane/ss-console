"""A records request for the matter's own litigation papers is never ``for_another_person``.

2026-12-09: an attorney asked, on a litigation matter, for every request for
production served on a defendant company, its responses and the documents it
produced. The parse read the defendant as "another party" and held the job
``for_another_person``. Discovery served on, answered by or produced by another
party in the client's own case is this matter's file. The hold is for a person's
own records: a relative's, another patient's, a defendant driver's medical records.

Every name and number here is invented (Acme Logistics, matter 99-0001)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jobs.records import parse as P

REQUEST = (
    "Re matter 99-0001: please pull out and attach to an email all RFPD to Acme Logistics, "
    "all Acme Logistics responses, and all docs produced pursuant thereto. Thanks"
)
DISCOVERY = [
    "all RFPD to Acme Logistics",
    "all Acme Logistics responses",
    "all docs produced pursuant thereto",
]


def _answer(asked: list[str], *, other: bool) -> dict[str, Any]:
    """The model's answer, every item marked as it was on the held job."""
    return {
        "items": [
            {
                "asked": a,
                "hints": {"dates": [], "provider": "", "pages": ""},
                "for_another_person": other,
                "every": True,
            }
            for a in asked
        ]
    }


# ---- (a) the prompt the parse call is built with -------------------------------------------
def test_the_prompt_no_longer_calls_another_party_another_person() -> None:
    assert "another party)" not in P.INSTRUCTION
    assert "a different patient, another party" not in P.INSTRUCTION


def test_the_prompt_states_the_litigation_papers_exception() -> None:
    text = P.INSTRUCTION
    assert "litigation papers" in text
    for kind in ("discovery requests and responses", "documents produced", "pleadings", "deposition transcripts"):
        assert kind in text, kind
    assert "served on, answered by, produced by" in text
    # The hold's purpose stays in the prompt: a person's own records.
    assert "medical, billing, employment or personal records" in text
    assert "defendant driver's medical records" in text


# ---- (b) the code path, on a stubbed model answer ----------------------------------------
def test_discovery_with_another_party_is_not_held_even_when_the_model_says_so(tmp_path: Path) -> None:
    rows = P.parse(REQUEST, "m", lambda _m, _t: _answer(DISCOVERY, other=True), cache=tmp_path)
    assert [r["asked"] for r in rows] == DISCOVERY
    assert [r["for_another_person"] for r in rows] == [False, False, False]


@pytest.mark.parametrize(
    "asked",
    [
        "the deposition transcript of the Acme Logistics driver",
        "the complaint and the cross-complaint",
        "our correspondence with Acme Logistics counsel",
        "the subpoenaed records already in the file",
        "the interrogatories Acme Logistics answered",
    ],
)
def test_each_kind_of_litigation_paper_is_the_matters_own(asked: str) -> None:
    rows = P.check(_answer([asked], other=True), f"Please send {asked}.")
    assert rows[0]["for_another_person"] is False


@pytest.mark.parametrize(
    "asked",
    [
        "the Acme Logistics driver's medical records produced by subpoena",
        "the client's mother's billing records",
        "the defendant driver's employment records",
    ],
)
def test_a_persons_own_records_still_hold(asked: str) -> None:
    rows = P.check(_answer([asked], other=True), f"Please send {asked}.")
    assert rows[0]["for_another_person"] is True


def test_a_record_the_model_did_not_flag_stays_unflagged() -> None:
    rows = P.check(_answer(DISCOVERY, other=False), REQUEST)
    assert [r["for_another_person"] for r in rows] == [False, False, False]


def test_the_parse_cache_is_new_for_the_changed_prompt() -> None:
    assert P.PARSE_VERSION >= 4
