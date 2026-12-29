"""Review r32 (2026-12-02): what a picture read is priced at.

M4: reads were priced at the firm's scanned-page rate whatever the read
model cost. Every value is invented.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tasks.budget import BudgetError
from tasks.drafting import exhibit_reads as R


class Card:
    """A rate card with one row: ``cents`` (in, out) a million tokens."""

    def __init__(self, cents: tuple[int, int] | None) -> None:
        self.cents = cents

    def rate_for(self, model):
        if self.cents is None:
            raise BudgetError(f"model {model!r} has no row")
        return SimpleNamespace(input_per_million_cents=self.cents[0], output_per_million_cents=self.cents[1])


def test_a_read_is_priced_at_the_dearer_of_the_firms_rate_and_the_read_models_card():
    """FALSIFIER: at the firm's 0.001 a page, a 100-page read under a model the
    card prices at 0.0244 a page was priced at 0.10 USD."""
    dear = R.read_usd(Card((400, 2000)), 0.001, "read-model")
    assert dear == pytest.approx((R.READ_IN_TOKENS * 400 + R.READ_OUT_TOKENS * 2000) / 1e8)
    assert R.read_usd(Card((1, 1)), 0.05, "read-model") == 0.05  # the firm's rate when it is the larger
    assert R.read_usd(Card(None), 0.05, "read-model") == 0.05  # no row: the firm's rate, as before
    got = R.price(Card((400, 2000)), 0.001, "look", reads=100, looks=0, read_model="read-model")
    assert got["parts"]["reads"] == pytest.approx(100 * dear, abs=1e-4)
