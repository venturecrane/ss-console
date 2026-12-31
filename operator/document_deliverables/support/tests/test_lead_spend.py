"""lead_spend: what a lead's run that left no result spent, from its transcripts, priced by the console's one
table. Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path

from document_deliverables.support import lead_spend

SID = "11111111-2222-3333-4444-555555555555"


def _line(at: str, mid: str, tokens: int, model: str = "claude-opus-5-5") -> str:
    usage = {"input_tokens": tokens, "output_tokens": 0}
    return json.dumps({"timestamp": at, "message": {"id": mid, "model": model, "usage": usage}})


def test_a_run_is_charged_its_own_and_its_workers_messages_once_each_since_it_began(tmp_path: Path) -> None:
    """FALSIFIER: count a message streamed over two lines twice, or an earlier run's messages, and it overcharges."""
    own = tmp_path / "p" / f"{SID}.jsonl"
    worker = tmp_path / "p" / SID / "subagents" / "agent-1.jsonl"
    worker.parent.mkdir(parents=True)
    own.write_text(
        "\n".join(
            [
                _line("2026-12-15T09:00:00.000Z", "old", 1_000_000),  # an earlier run
                _line("2026-12-15T10:00:00.500Z", "a", 1_000_000),
                _line("2026-12-15T10:00:01.000Z", "a", 1_000_000),  # the same message, streamed on
                _line("2026-12-15T10:00:02.000Z", "s", 1_000_000, model="<synthetic>"),
                "not json",
            ]
        )
    )
    worker.write_text(_line("2026-12-15T10:05:00.000Z", "w", 500_000))
    got = lead_spend.spent(tmp_path, SID, "2026-12-15T10:00:00Z")
    assert got is not None and abs(got - 6.0) < 1e-9  # $4 + $2 at $4 a million in


def test_no_transcript_or_an_unpriced_model_is_unknown(tmp_path: Path) -> None:
    assert lead_spend.spent(tmp_path, SID, "2026-12-15T10:00:00Z") is None
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / f"{SID}.jsonl").write_text(_line("2026-12-15T10:00:01Z", "a", 10, model="model-unpriced"))
    assert lead_spend.spent(tmp_path, SID, "2026-12-15T10:00:00Z") is None
