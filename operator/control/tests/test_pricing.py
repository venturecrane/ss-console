"""What a read usually costs."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from control import pricing
from control.ports import Ask, Item, Limit
from workrunner_adapters.check_questions import Material

PRICES = {"near": pricing.Price(1e-6, 5e-6), "far": pricing.Price(3e-6, 15e-6)}


def _ask(chars: int = 3_000, items: int = 1, pictures: int = 0, key: str = "near") -> Ask:
    material = [
        Material("text", "a", "x" * chars),
        *(Material("picture", f"p{n}", "y" * 9_000) for n in range(pictures)),
    ]
    asked = [Item("ink", str(n), "Is it?") for n in range(items)]
    return Ask("checker", "one", asked, material, "items/1", Limit(5.0, 60, 1), key)


def test_it_grows_with_what_is_handed_over_and_asked() -> None:
    base = pricing.typical(_ask(), PRICES)
    assert base < pricing.typical(_ask(chars=60_000), PRICES)
    assert base < pricing.typical(_ask(items=20), PRICES)
    assert pricing.typical(_ask(key="far"), PRICES) == pytest.approx(3 * base)


def test_a_picture_is_priced_as_a_picture_and_not_by_its_path() -> None:
    one = pricing.typical(_ask(pictures=1), PRICES) - pricing.typical(_ask(), PRICES)
    assert one == pytest.approx(pricing.PICTURE * 1e-6, rel=0.01)


def test_it_is_what_is_usual_and_not_the_most_it_may_cost() -> None:
    assert pricing.typical(_ask(chars=45_000, items=20), PRICES) < 5.0 / 50


def test_a_model_with_no_price_is_an_error_never_free() -> None:
    with pytest.raises(pricing.Unpriced):
        pricing.typical(_ask(key="other"), PRICES)
    with pytest.raises(pricing.Unpriced):
        pricing.typical(_ask(key="near"))


def test_the_shipped_table_prices_a_model_by_name_and_by_a_packs_key() -> None:
    table = pricing.table()
    model, price = next((m, p) for m, p in table.items() if p.tokens_in)
    assert price.tokens_out > price.tokens_in > 0
    assert pricing.typical(_ask(key=model)) == pricing.typical(_ask(key="near"), pricing.by_key({"near": model}, table))


def test_a_folder_read_by_an_agent_is_priced_at_what_it_may_spend(tmp_path: Path) -> None:
    assert pricing.typical(replace(_ask(), material=tmp_path), PRICES) == 5.0
