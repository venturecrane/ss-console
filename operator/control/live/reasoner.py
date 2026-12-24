"""Intake's one reader on the seat: ``control.reasoners.asks`` on the seat's own model key, which is the client's.

The broker keeps a copy of that key and its prices only where the mailbox keeper reads mail with a model. Everywhere
else they are taken from where that copy is made: root's own environment. The key is held in memory and written
nowhere by this module.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from control import live, pricing
from control.live.switch import Reader

if TYPE_CHECKING:
    from control.reasoners.asks import Asks

#: Sorting an email is a short answer to a short question.
EFFORT = "low"
MODEL_KEY = "first"
#: The broker's copy of the key and the prices, where there is one.
KEPT_ENV = "SMD_MODEL_CREDENTIAL_PATH"
KEPT = "/var/lib/smd-workspace-broker/model.json"


class NoKey(RuntimeError):
    """This seat has no model key, or no price for the model it names."""


def credential() -> tuple[str, dict[str, Any]]:
    """The seat's model key, and every model's prices."""
    from shared import model_call

    kept = Path(os.environ.get(KEPT_ENV) or KEPT)
    if kept.is_file():
        return model_call.load_credential(kept)
    key = (os.environ.get(model_call.KEY_ENV) or "").strip()
    if not key:
        raise NoKey("this seat has no model key")
    return key, model_call.pricing_table()


def price(rates: dict[str, Any], model: str) -> pricing.Price:
    said = rates.get(model)
    if not isinstance(said, dict):
        raise NoKey(f"no price for {model}")
    return pricing.Price(said["input_per_million_cents"] / 1e8, said["output_per_million_cents"] / 1e8)


def reasoner(home: Path, by: Reader) -> Asks:
    live.join_broker()
    from control.reasoners.asks import Asks, keyed

    key, rates = credential()
    prices = {MODEL_KEY: price(rates, by.model)}
    return Asks(home, {MODEL_KEY: by.model}, keyed(key), prices=prices, effort=EFFORT)


__all__ = ["EFFORT", "MODEL_KEY", "NoKey", "credential", "price", "reasoner"]
