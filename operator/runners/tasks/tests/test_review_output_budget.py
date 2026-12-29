"""The pre-delivery review must finish on a long update (2026-10-14): a
422-entry update's review stopped at max_tokens twice (138,138 in / 16,000
out, effort high), never reached its VERDICT line, and the retry resent the
identical request. Each test fails on the code before the fix (68689026).
Every value is invented."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from tasks.proof import review as proof_review


class Doorway:
    """A stub model: runs out of output (``max_tokens``, no verdict) whenever
    ``truncates`` says so, else answers with a verdict."""

    def __init__(
        self,
        truncates: Callable[[int, str], bool],
        answer: Callable[[str], str] = lambda user: "VERDICT: 0 MUST-FIX",
    ) -> None:
        self.truncates, self.answer = truncates, answer
        self.calls: list[dict[str, Any]] = []

    def call(self, stage: str, **kw: Any) -> SimpleNamespace:
        self.calls.append({"stage": stage, **kw})
        user = kw["messages"][0]["content"]
        if self.truncates(kw["max_tokens"], user):
            return SimpleNamespace(stop_reason="max_tokens", text="| SHOULD-FIX | 6 | half a table")
        return SimpleNamespace(stop_reason="end_turn", text=self.answer(user))

    def requests(self) -> list[str]:
        """Each request as sent, less its custom_id (the only field a retry
        varied before the fix)."""
        return [json.dumps({k: v for k, v in c.items() if k != "custom_id"}, sort_keys=True) for c in self.calls]


def _no_identical_request(d: Doorway) -> None:
    reqs = d.requests()
    assert len(reqs) == len(set(reqs)), "an identical review request was resent"


def test_a_review_that_needs_more_than_16000_output_tokens_completes() -> None:
    d = Doorway(lambda budget, user: budget <= 16_000)
    out = proof_review.run_model(d, "claude-opus-5-5", "sys", "material", "k", (1, 2, 3, 4))
    assert out == [] and d.calls[-1]["max_tokens"] >= 64_000
    _no_identical_request(d)


def test_a_max_tokens_stop_is_never_retried_with_the_identical_request() -> None:
    d = Doorway(lambda budget, user: True)
    with pytest.raises(proof_review.ReviewIncomplete):
        proof_review.run_model(d, "claude-opus-5-5", "sys", "material", "k", (1, 2, 3, 4))
    _no_identical_request(d)
    assert [c["max_tokens"] for c in d.calls] == [64_000, 128_000]
