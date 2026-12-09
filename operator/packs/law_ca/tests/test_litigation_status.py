"""The litigation_status kind's own parts, with no runner and no seat code (made-up matters): its declaration,
how it batches whole matters, the stop for a plan past its most matters, and how a read's events.json is taken.
The kind on the real runner, decided by the seat's code, is workrunner_adapters/tests/test_litigation_rehearsal.py.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.litigation import job, reads
from workrunner.api import NeedHelp
from workrunner.core import declaration

KIND = Path(__file__).resolve().parents[1] / "kinds" / "litigation_status"
A, B = "26-0001", "26-0002"


def test_the_kind_declares_its_steps_cap_stops_and_one_staging_effect() -> None:
    decl = declaration.load(KIND / "kind.toml")
    assert [s.id for s in decl.steps] == ["plan", "read", "stage"]
    assert {job.WORK_FAILED, job.TOO_MANY, "brief_version_unknown"} <= set(decl.stops)
    assert [(s.id, s.effects) for s in decl.steps if s.effects] == [("stage", (job.STAGE,))]
    assert "{out_dir}/events.json" in (job.BRIEF_DIR / "read_v1.txt").read_text()


def test_the_read_steps_time_limit_covers_every_run_of_a_job_at_its_most_matters() -> None:
    steps = {s["id"]: s for s in tomllib.loads((KIND / "kind.toml").read_text())["step"]}
    batches = -(-job.MAX_MATTERS // job.BATCH_MATTERS)
    assert steps["read"]["timeout_s"] >= batches * job.RUNS_PER_BATCH * job.RUN_TIMEOUT_S


class _PlanCtx:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def inputs(self) -> dict[str, Any]:
        return {"job": "j"}

    def read(self, target: str, query: dict[str, Any]) -> dict[str, Any]:
        return {"path": str(self.folder)}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        return {"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def test_a_plan_past_the_most_matters_is_the_stop_and_nothing_is_kept(tmp_path: Path) -> None:
    planned = [
        {"matter_id": str(i), "number": str(i), "inventory": [], "files": []} for i in range(job.MAX_MATTERS + 1)
    ]
    (tmp_path / "plan.json").write_text(json.dumps({"matters": planned}))
    got = job.plan_step(_PlanCtx(tmp_path))  # pyright: ignore[reportArgumentType] - a stand-in for the runner's Ctx
    assert isinstance(got, NeedHelp) and got.stop_code == job.TOO_MANY


def test_whole_matters_are_batched_by_count_and_pages_and_never_split() -> None:
    def m(pages: int) -> dict[str, Any]:
        return {"files": [{"pages": pages}]}

    assert [len(b) for b in job._batches([m(1)] * (job.BATCH_MATTERS + 1))] == [job.BATCH_MATTERS, 1]
    assert [len(b) for b in job._batches([m(100), m(100), m(100), m(10)])] == [3, 1]
    # A matter past the page budget is a batch of its own, never cut.
    assert [len(b) for b in job._batches([m(200), m(500), m(10)])] == [1, 1, 1]


# -- what a read hands code ----------------------------------------------------------------------------------

INDEX = [{"matter": A, "docs": [{"doc": 1, "file_id": "f1"}]}, {"matter": B, "docs": [{"doc": 2, "file_id": "f2"}]}]


def test_a_reads_events_are_kept_per_matter_with_each_documents_file() -> None:
    raw = {"matters": [
        {"matter": A, "events": [{"what": "complaint_filed", "date": "2026-03-04", "doc": 1, "page": 1, "quote": "q"},
                                 {"what": "lunch", "date": "2026-03-04", "doc": 1}]},
        {"matter": B, "events": [{"what": "served", "date": "2026-04-10", "doc": 1, "page": 2, "party": "X"}]},
        {"matter": "elsewhere", "events": []},
    ]}  # fmt: skip
    got = reads.parse(raw, INDEX)
    assert [(e["what"], e["file_id"]) for e in got[A]] == [("complaint_filed", "f1")]
    # B's event cites a document of A: kept as named, with no file, so the seat's code counts it as no vote.
    assert [(e["what"], e["file_id"]) for e in got[B]] == [("served", None)] and set(got) == {A, B}


@pytest.mark.parametrize("raw", [None, [], {"events": []}, {"matters": "x"}])
def test_a_file_that_is_not_events_json_is_unusable(raw: Any) -> None:
    with pytest.raises(reads.ReadUnusable):
        reads.parse(raw, INDEX)


def test_two_reads_differ_on_any_event_but_not_on_citation_or_spacing() -> None:
    a = [{"what": "served", "party": "Sample Trucking LLC", "set": "", "date": "2026-04-10", "quote": "x"}]
    b = [{"what": "served", "party": "sample trucking, llc", "set": "", "date": "2026-04-10", "quote": "y"}]
    c = [{**a[0], "date": "2026-04-11"}]
    assert not reads.disagreed(a, b) and reads.disagreed(a, c) and reads.disagreed(a, [])
