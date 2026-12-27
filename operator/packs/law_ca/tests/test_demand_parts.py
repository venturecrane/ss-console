"""The demand's checks before filing that the kept result check still calls (packs/law_ca/demand/checks.py).
Made-up names only."""

from __future__ import annotations


from packs.law_ca.demand import checks


# -- code's checks before filing -------------------------------------------------------------------------

WALLED = "the client told us the pain kept her awake every single night for weeks on end"


def test_words_from_a_walled_document_hold_the_letter() -> None:
    found = checks.walled_findings("L", "She said the pain kept her awake every single night for weeks.", [WALLED], ["a bill"], [])  # fmt: skip
    assert [f["code"] for f in found] == [checks.WALLED_TEXT]


def test_the_same_words_in_a_kept_document_are_exempt() -> None:
    kept = ["Her doctor wrote that the pain kept her awake every single night for weeks."]
    assert (
        checks.walled_findings("L", "The pain kept her awake every single night for weeks.", [WALLED], kept, []) == []
    )


def test_a_document_name_in_a_walled_email_is_not_its_content() -> None:
    walled = "Fw: Example Mutual Letter Of Coverage Position Dated January Fifth attached here for you"
    said = "We reviewed the Example Mutual Letter Of Coverage Position Dated January Fifth attached here"
    names = ["Example Mutual Letter Of Coverage Position Dated January Fifth.pdf"]
    assert checks.walled_findings("L", said, [walled], [], names) == []
