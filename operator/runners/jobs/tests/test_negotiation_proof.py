"""Which held negotiation rows page SMD when their hold is final (2026-10-13):
every kind of offer the paying side makes does, the firm's own demands and
the kinds that are not offers do not."""

from __future__ import annotations

import pytest

from jobs.negotiation import offer_check


@pytest.mark.parametrize("kind", sorted(offer_check.rows_mod.NOTICE_KINDS))
def test_every_offer_kind_pages_when_final(kind):
    assert offer_check.pages_smd({"kind": kind}) is True


@pytest.mark.parametrize("kind", ["demand", "998_offer_by_us", "acceptance", "other", ""])
def test_the_firms_own_and_non_offer_kinds_do_not_page(kind):
    assert offer_check.pages_smd({"kind": kind}) is False
