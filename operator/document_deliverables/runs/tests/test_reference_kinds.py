"""Each reference kind's kind.toml declares what its KIND_SKETCHES, AGENT_KIND_SKETCHES or BATCH_KIND_SKETCHES entry says the rows need."""

from __future__ import annotations

from pathlib import Path

import pytest

from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.reference.scenarios.schema_second import SECOND_TABLE_KIND_SKETCHES as KIND_SKETCHES

KINDS = Path(__file__).resolve().parents[1] / "reference" / "kinds"


@pytest.mark.parametrize("kind", sorted(KIND_SKETCHES))
def test_declaration_matches_its_sketch(kind: str) -> None:
    found = Registry([KINDS]).get(kind)
    assert found is not None
    decl, sketch = found.decl, KIND_SKETCHES[kind]
    assert decl.order == tuple(s.id for s in sketch.steps)
    assert set(decl.questions) == set(sketch.questions)
    assert (decl.cap_micros, decl.max_attempts, decl.max_round_trips) == (
        sketch.cap_micros,
        sketch.max_attempts,
        sketch.max_round_trips,
    )
    assert decl.retry_backoff_s == 0  # D18: retried at once
    for s in sketch.steps:
        d = decl.step(s.id)
        assert (d.mode, d.paid, d.fresh, d.after, d.effects, d.asks, d.check, d.timeout_s) == (
            s.mode,
            s.paid,
            s.fresh,
            s.after,
            s.effects,
            s.asks,
            s.check,
            s.timeout_s,
        ), s.id
        assert set(d.reads) == set(s.reads), s.id
