"""Review r32 (2026-12-02): what a picture read is priced at, and the ceiling with calls in flight.

M4: reads were priced at the firm's scanned-page rate whatever the read
model cost, and four calls at once each passed the exhibits' ceiling before
any of their costs landed. Every value is invented.
"""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest

import exhibits_build_kit as K
from jobs.budget import BudgetError
from jobs.drafting import exhibit_reads as R
from jobs.stages import whose_page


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


class SlowDoorway:
    """Looks that take a moment, so several are in flight at once; each adds
    ``cost`` to the ledger when it returns."""

    def __init__(self, cost: float) -> None:
        self.cost, self.spent, self.calls = cost, 0.0, 0
        self.lock = threading.Lock()

    def call(self, stage, **_kw):
        with self.lock:
            self.calls += 1
        time.sleep(0.2)
        with self.lock:
            self.spent += self.cost
        return SimpleNamespace(text=json.dumps({"subject": "client", "basis": "name"}), stop_reason="end_turn")


def test_the_ceiling_counts_the_calls_in_flight(tmp_path):
    """Price 2.00, each look 1.00, four asked at once. FALSIFIER: every call
    checked the ceiling before any cost landed, so all four ran (4.00 spent)."""
    p = tmp_path / "chart.pdf"
    p.write_bytes(K.pdf([K.SCANNED] * 4))
    door = SlowDoorway(1.0)

    def ceiling(reserved: float = 0.0) -> None:
        if door.spent + reserved > 2.0 + 1e-9:
            raise R.ReadFailed("over_price", "invented")

    readers = R.Readers(tmp_path, door, {"1": p}, read_model="r", look_model=whose_page.DEFAULT_MODEL,
                        log=lambda _m: None, ceiling=ceiling, call_usd=(1.0, 1.0))  # fmt: skip
    with pytest.raises(R.ReadFailed):
        readers.looks([("1", n) for n in range(1, 5)], K.CLIENT, K.CLIENT_DOB)
    assert door.calls == 2 and door.spent <= 2.0
