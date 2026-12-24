"""What one read usually costs: every token in at the plain rate, and a short answer for each item. Never the most it
could cost, which would leave work unread that there is money for (decisions.md, Checklist item 1).

The prices are handed in, by model key: :func:`by_key` makes them of the price table and a pack's own models.
:func:`typical` without any reads the price table under the models' own names. A key with no price is an error: at
nought it would be read without limit.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from control.ports import Ask

TABLE = Path(__file__).resolve().parents[1] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"
#: Characters to a token, tokens to a page's picture and to the frame of a call.
CHARS, PICTURE, FRAME = 3, 4_800, 200
#: Tokens out: what a reader thinks before it answers, and one item's answer.
THINKS, ANSWER = 1_500, 90


class Unpriced(KeyError):
    """No price is known for this model key."""


@dataclass(frozen=True)
class Price:
    """In dollars a token."""

    tokens_in: float
    tokens_out: float


def table(path: Path = TABLE) -> dict[str, Price]:
    rows = json.loads(path.read_text(encoding="utf-8"))["models"]
    return {
        name: Price(r["input_per_million_cents"] / 1e8, r["output_per_million_cents"] / 1e8) for name, r in rows.items()
    }


def by_key(models: Mapping[str, str], prices: Mapping[str, Price]) -> dict[str, Price]:
    """The prices by the keys a pack names its models by."""
    return {key: prices[model] for key, model in models.items() if model in prices}


def typical(ask: Ask, prices: Mapping[str, Price] | None = None) -> float:
    price = (table() if prices is None else prices).get(ask.model_key)
    if price is None:
        raise Unpriced(ask.model_key)
    if isinstance(ask.material, Path):
        return ask.limit.usd  # a folder read by an agent has no usual size: what it may spend is the one figure given
    chars = sum(len(i.text) + len(i.item) + len(i.property) for i in ask.items)
    chars += sum(len(m.label) + (len(m.text) if m.kind == "text" else len(m.layer)) for m in ask.material)
    pictures = sum(m.kind == "picture" for m in ask.material)
    tokens_in = FRAME + chars / CHARS + pictures * PICTURE
    return tokens_in * price.tokens_in + (THINKS + ANSWER * len(ask.items)) * price.tokens_out


__all__ = ["Price", "Unpriced", "by_key", "table", "typical"]
