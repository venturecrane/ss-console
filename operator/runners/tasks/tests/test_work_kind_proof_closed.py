"""A task waiting on a kind of work SMD closed on purpose (its proof revoked) is paged for what it
is, never as a proof run to make (2026-12-07, the firm's seat at 12:23 MST: a chronology
waited on a kind of work revoked at runtime, and SMD was told the kind had never been proven).

Who takes a closed kind is explicit data on the revocation, never read from its why:
``taken_by: workrunner`` (the authored ``revoked:`` entry, or ``tasks lane-proof revoke
--taken-by workrunner``) makes the page the workspace's; without it the kind is simply
closed on this seat, and re-opening it is a decision.

The hold itself is unchanged: the same ``task_for_workspace: <key>`` note the ops machine's
pickup reads, written once, and nothing runs."""

from __future__ import annotations

import json

import pytest

from tasks import task_notes, work_kind_proof
from test_work_kind_proof import A, _authored, _cli, _submit, work_kind  # noqa: F401 - lane is a pytest fixture, used by name

pytestmark = pytest.mark.usefixtures("real_work_kind_gate")

WHY = "Closed on the Captain's order: the work runner in the firm's workspace takes this kind."
KEY = "demand-letter-drafter"


@pytest.fixture
def pages(monkeypatch) -> list[str]:
    said: list[str] = []
    monkeypatch.setattr(
        task_notes, "tell", lambda d, task_id, *, why, recorded=None, hand_finish=False: said.append(why) or "sent"
    )
    return said


def _hold(d) -> dict:
    return json.loads(work_kind_proof._hold_path(d, A).read_text(encoding="utf-8"))


def test_a_runtime_revocation_taken_by_the_work_runner_pages_the_work_runner(work_kind, pages):
    """FALSIFIER: read only the authored file's revocations and this page says
    "waiting on the demand-letter-drafter proof run"."""
    d, client = work_kind
    _authored(d.run_dir, {KEY: {"evidence": "x"}})
    assert _cli(d.run_dir, "revoke", KEY, why=WHY, by="smd", taken_by="workrunner") == 0
    _submit(d, client, A)
    assert d.tick() is None
    assert client.records == [(A, "submitted", {"reason": f"task_for_workspace: {KEY}"})]  # the pickup's note
    assert len(pages) == 1 and pages[0].startswith("waiting for the Document Deliverables System: ")
    assert f'("{WHY}")' in pages[0] and "proof run" not in pages[0] and "never" not in pages[0]
    when = work_kind_proof.load(d.run_dir).revocation(KEY)["at"][:10]
    assert f"closed on {when}" in pages[0] and "the firm's workspace takes it" in _hold(d)["why"]
    assert not (d.run_dir / "FILED").exists()


def test_a_revocation_naming_no_taker_pages_a_closed_kind_never_the_work_runner(work_kind, pages):
    """A kind of work revoked for a defect. FALSIFIER: treat every revocation as the work
    runner's and this page says the firm's workspace takes the task."""
    d, client = work_kind
    _authored(d.run_dir, {KEY: {"evidence": "x"}})
    assert _cli(d.run_dir, "revoke", KEY, why="files to the wrong folder; fix first", by="smd") == 0
    _submit(d, client, A)
    d.tick()
    assert len(pages) == 1 and pages[0].startswith("waiting: this kind is closed on this seat on ")
    assert "workspace" not in pages[0] and "work runner" not in pages[0] and "proof run" not in pages[0]


def test_an_authored_revocation_carries_its_taker(work_kind, pages):
    d, client = work_kind
    _authored(d.run_dir, {}, revoked=[{"key": KEY, "why": WHY, "taken_by": "workrunner"}])
    _submit(d, client, A)
    d.tick()
    assert pages == [f"waiting for the Document Deliverables System: the seat's older route for this kind was closed (\"{WHY}\"); "
                     "the firm's workspace takes it"]  # fmt: skip


def test_a_work_kind_never_proven_pages_as_it_always_did(work_kind, pages):
    d, client = work_kind
    _authored(d.run_dir, {})
    _submit(d, client, A)
    d.tick()
    assert pages == [f"waiting on the {KEY} proof run"]
    assert _hold(d)["why"] == "never proven on this seat"


def test_a_work_kind_proven_again_after_a_runtime_revocation_runs(work_kind):
    d, client = work_kind
    _authored(d.run_dir, {})
    work_kind_proof.append_event(
        d.run_dir, {"event": "revoked", "key": KEY, "why": WHY, "by": "smd", "taken_by": "workrunner"}
    )
    work_kind_proof.append_event(d.run_dir, {"event": "proven", "key": KEY, "evidence": "x", "by": "smd"})
    proofs = work_kind_proof.load(d.run_dir)
    assert proofs.is_proven(KEY) and proofs.revocation(KEY) is None


def test_taken_by_names_only_the_work_runner(work_kind, tmp_path):
    d, _client = work_kind
    assert _cli(d.run_dir, "revoke", KEY, why=WHY, by="smd", taken_by="someone") == 2
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "schema: 1\nlanes: {}\nrevoked:\n  - key: demand-letter-drafter\n    why: x\n    taken_by: someone\n"
    )
    assert any("taken_by must be one of" in p for p in work_kind_proof.validate(bad))
    good = tmp_path / "good.yaml"
    good.write_text(
        "schema: 1\nlanes: {}\nrevoked:\n  - key: demand-letter-drafter\n    why: x\n    taken_by: workrunner\n"
    )
    assert work_kind_proof.validate(good) == []
