"""Our own ids never reach a firm's document (2026-12-09): a real index of exhibits carried 15 file-id prefixes.

The seat lays each matter file out as "<file id> <name>" (document_deliverables/seat/calls/seat_calls.py op_pull_matter),
and the index cut the id only when it was all digits; the case system's ids are GUIDs and hex. Code now cuts
every id shape from a file's shown name, and checks every made Word file's visible text for any id, sending
it back once and holding it if it stays. Every id and name here is invented.
"""

from __future__ import annotations


import pytest

from packs.law_ca.documents import code_checks
from packs.law_ca.tests import revise_support as rs

GUID = "1f2e3d4c-5b6a-4789-a0b1-c2d3e4f5a6b7"
HEX24 = "6a1f0c9e2b7d4a3f8e5c1b0d"
SHA_PREFIX = "9c4e7a1b2f3d5e6a"
ULID = "01JF3Q8Z5K7M2N4P6R8T0V9W1X"


@pytest.mark.parametrize("found", [GUID, GUID.upper(), HEX24, SHA_PREFIX, "a" * 30 + "1" * 34, ULID])
def test_each_id_shape_the_runner_and_seat_write_is_found(found: str) -> None:
    data = rs.docx(rs.para(rs.run(f"1. {found} Mesa Clinic records.pdf (12 pages)")))
    assert code_checks.ids_in(data) == [found]


@pytest.mark.parametrize(
    "words",
    [
        "Bates ABC000123 through ABC000456",
        "Claim 12345678901234 dated 2026-12-01",
        "RESPONSE TO REQUEST FOR PRODUCTION NO. 12:",
        "Policy CA7781203 and case 24CV011823",
        "deadbeef is a word here, and so is facade",
    ],
)
def test_the_firms_own_numbers_and_words_are_no_id(words: str) -> None:
    assert code_checks.ids_in(rs.docx(rs.para(rs.run(words)))) == []
