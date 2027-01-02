"""A stub dry sitting that runs a batch window out (dry_sitting ``--batch-window-elapsed``): the $0 rehearsal of the
fallback-to-direct path.

The law pack's real chronology kind is first run for real on the shared fictional matter, on the direct route with
every batchable stage named in the firm's batch setting, its direct calls answered by the kind builder's stand-in
agents: that leaves the task home a workspace keeps, with its recorded answers. A stub dry sitting then replays it
with every round's window run out: each round's items come back ``window_elapsed``, each step asks them directly,
every answer is served from the recording, and the sitting files the same documents the real one did. A stage name
the firm's setting cannot hold is refused. Every name, date and value is invented; no model is called.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.core import kept
from document_deliverables.runs.ports.model import ModelReply
from document_deliverables.support import direct_model, dry_sitting
from document_deliverables.coordinator import seat_task
from document_deliverables.seat.calls import seat_chron_task
from document_deliverables.support.stub_worker import Answers, elapsed_stages
from document_deliverables.support.tests.chron_fakes import TASK
from document_deliverables.support.tests.test_dry_sitting import FixtureSeat, FixtureTools, _same_documents
from document_deliverables.support.tests.test_real_kind_case import KindAgents

#: Every stage the firm's batch setting can name for the workspace chronology.
FIRM_STAGES = ["vision", "facts", "write", "labels", "revise", "measure", "sort", "cite"]
_BLOCK = re.compile(r"^=== inputs/(.+?) ===\n?", re.S)


class BatchedSeat(FixtureSeat):
    """The fictional matter's seat, its firm batching every batchable stage."""

    def op_chron_facts(self, *a: Any, **k: Any) -> dict[str, Any]:
        return {**super().op_chron_facts(*a, **k), "levers": {"batch_stages": FIRM_STAGES}}


class StandInDirect:
    """The direct port of the recording run: each call (and each call of a batch round) answered by the kind
    builder's stand-in agents from the input files its message carries."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir, self.agents, self.batched = state_dir, KindAgents("new"), 0

    def price(self, request: dict[str, Any]) -> int:
        return 1_000

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        task, call_key = int(idem_key.split(":")[0]), ":".join(idem_key.split(":")[3:-1])
        files: dict[str, bytes] = {}
        name = ""
        for b in request["messages"][0]["content"]:
            if b["type"] == "image":
                files[name] = kept.read_kept(self.state_dir, task, b["kept"])
                continue
            m = _BLOCK.match(b["text"])
            assert m is not None
            name = m.group(1)
            files[name] = b["text"][m.end() :].encode()
        answer = re.search(r"write OUT/(\S+?), write no file", request["system"])
        assert answer is not None
        made = self.agents._made(call_key, files)[answer.group(1)]
        data = json.loads(made) if isinstance(made, bytes) else made
        return ModelReply({"text": json.dumps(data), "json": data, "stop_reason": "end_turn"}, 1_000, {})

    def call_many(self, pairs: list[tuple[str, dict[str, Any]]]) -> list[ModelReply]:
        self.batched += len(pairs)
        return [self.call(k, q) for k, q in pairs]


def _args(out: Path, answers_from: Path, elapsed: str | None) -> argparse.Namespace:
    base = {"task_id": TASK, "out": str(out), "cap_usd": 450.0, "worker": "stub", "ask_file": None, "revise": False}
    base |= {k: None for k in ("matter", "matter_number", "client", "birth_date", "chronology_file_id")}
    return argparse.Namespace(**base, answers_from=str(answers_from), batch_window_elapsed=elapsed)


def _recorded(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[BatchedSeat, list[StandInDirect]]:
    ports: list[StandInDirect] = []

    def for_workspace(state_dir: Path, batch_stages: list[str], *a: Any, chron_route: str = "direct", **k: Any) -> Any:
        ports.append(StandInDirect(state_dir))
        return ports[-1], direct_model.route(True, list(batch_stages), chron_route)

    real = BatchedSeat()
    with monkeypatch.context() as m:
        m.setattr(direct_model, "for_workspace", for_workspace)
        end = seat_task.run_task(TASK, home_root=tmp / "real", seat=real, make_worker=lambda: KindAgents("new"),
                               cap_usd=20.0)  # fmt: skip
    assert end == "delivered", end
    return real, ports


def test_a_stub_sitting_runs_every_batch_window_out_and_each_step_asks_its_calls_directly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FixtureTools)
    real, ports = _recorded(tmp_path, monkeypatch)
    assert sum(p.batched for p in ports) > 1, "the recording run made batch rounds"
    line = dry_sitting.run_with_worker(_args(tmp_path / "dry", tmp_path / "real" / TASK, "all"), BatchedSeat())
    assert line["ending"] == "delivered", line
    stub = line["stub"]
    elapsed = stub["window_elapsed_by_stage"]
    assert sum(elapsed.values()) > 1 and set(elapsed) <= set(FIRM_STAGES), elapsed
    assert "stubbed" not in stub, "every handed-back call was then asked directly, and served from the recording"
    _same_documents(real, tmp_path / "dry")


def test_without_the_option_no_window_runs_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FixtureTools)
    real, _ports = _recorded(tmp_path, monkeypatch)
    line = dry_sitting.run_with_worker(_args(tmp_path / "dry", tmp_path / "real" / TASK, None), BatchedSeat())
    assert line["ending"] == "delivered" and "window_elapsed_by_stage" not in line["stub"], line
    _same_documents(real, tmp_path / "dry")


def test_the_option_names_stages_as_the_firms_setting_does() -> None:
    assert elapsed_stages("all") == {"all"} and elapsed_stages("facts, cite") == {"facts", "cite"}
    assert elapsed_stages(None) is None
    with pytest.raises(ValueError, match="not a batchable stage"):
        elapsed_stages("citation")
    answers = Answers(None, batch_window_elapsed="cite")
    assert answers.elapsed_for({"stage": "images"}) and not answers.elapsed_for({"stage": "facts"})
    assert answers.report()["window_elapsed_by_stage"] == {"cite": 1}
    parsed = dry_sitting.build_parser().parse_args(
        [TASK, "--dry", "--seat-app", "x", "--repo", "/r", "--out", "/o", "--batch-window-elapsed", "vision,write"]
    )
    assert parsed.batch_window_elapsed == "vision,write"
