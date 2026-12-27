"""Whether a value is in the quote it cites (packs/law_ca/documents/cited.py). Every name and date is invented."""

from __future__ import annotations

from packs.law_ca.documents import cited


def test_a_value_is_in_its_quote_however_the_page_spells_a_date() -> None:
    assert cited.holds("03/02/2026", "FILED March 2, 2026")
    assert cited.holds("Department 12", "in DEPARTMENT  12")
    assert not cited.holds("03/03/2026", "FILED March 2, 2026")
    assert not cited.holds("TOBIAS VANCE", "BRIGHTLINE HAULING, INC.")
