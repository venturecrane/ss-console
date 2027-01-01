"""A refusal's two texts: what is recorded, and what the model reads.

A refusal that names the date, matter number or figure it could not find lets the model clear it. Those values must not
be stored or logged: audit rows leave the seat every day and are kept for years, and log lines reach Sentry
(2026-12-31). So a gate's block carries the kinds-only sentence as its ``message``, which is what every caller, log and
row takes, and the values beside it. Only the hook Hermes calls for the model's own tool call puts them together
(:func:`answering_the_model`). Hermes hands that same text back with the call's result, and :func:`for_record` takes them off
again where a result is read for its failure (``shared.result_unwrap``).
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Iterable
from typing import Any

_NOT_FOUND = "not_found"
_MARK = " What was not found, for this step only: "
_MAX_NAMED = 5


def block(record: str, not_found: Iterable[str] = ()) -> dict[str, Any]:
    """The block a gate returns: ``record`` holds no value, ``not_found`` the values the model may be told."""
    values = list(dict.fromkeys(not_found))
    held: dict[str, Any] = {"action": "block", "message": record}
    return {**held, _NOT_FOUND: values} if values else held


def for_model(held: dict[str, Any] | None) -> dict[str, Any] | None:
    """``held`` as the model reads it, its values at the end of its message. Anything else is returned as it is."""
    if not held or not held.get(_NOT_FOUND):
        return held
    values = held[_NOT_FOUND]
    named = "; ".join(values[:_MAX_NAMED]) + (" and more" if len(values) > _MAX_NAMED else "")
    return {"action": held["action"], "message": f"{held['message']}{_MARK}{named}."}


def answering_the_model(
    gate: Callable[..., dict[str, Any] | None],
) -> Callable[..., dict[str, Any] | None]:
    """``gate`` as the runtime calls it for the model's own tool call: the one place the two texts part."""

    @functools.wraps(gate)
    def hook(**kwargs: Any) -> dict[str, Any] | None:
        return for_model(gate(**kwargs))

    return hook


def for_record(text: str) -> str:
    """``text`` as it may be stored or logged: with no value in it."""
    return text.partition(_MARK)[0]


__all__ = ["answering_the_model", "block", "for_model", "for_record"]
