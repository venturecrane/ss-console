"""The walk closes the request door before the first stage that reads the
request, and from then on reads the words added before it closed."""

from __future__ import annotations

import inspect
import json
import os

import pytest

from drafting_testkit import envelope, make_inputs, make_job, seat_with, standard_docs
from jobs import request_additions as ra
from jobs.drafting import endings
from jobs.drafting.outcome import REASON, DraftingFailed
from jobs.drafting.revise.run import ReviseRun
from jobs.drafting.run import DraftingRun

WORDS = "All appropriate topics, including those listed."


def _run(tmp_path, pricing_path):
    inputs = make_inputs(tmp_path / "inputs")
    jd = make_job(tmp_path / "job", cls="discovery_set")
    (jd / "envelope.json").write_text(json.dumps(envelope(cls="discovery_set")))
    seat = seat_with(standard_docs())
    return DraftingRun(
        jd,
        inputs_dir=str(inputs),
        pricing=str(pricing_path),
        seat_factory=lambda: seat,
        client=object(),
        log=lambda _m: None,
        readback_pause=0.0,
    )


def test_the_run_reads_the_words_added_after_it_loaded(tmp_path, pricing_path) -> None:
    r = _run(tmp_path, pricing_path)
    doc = json.loads((r.job.job_dir / "job.json").read_text())
    doc["request_text"] += f"\n\n{WORDS}"
    (r.job.job_dir / "job.json").write_text(json.dumps(doc))
    assert WORDS not in r.job.request_text
    r._close_request()
    assert r.job.request_text.endswith(WORDS)
    assert (r.job.job_dir / ra.DOOR).is_file()


def test_a_revision_closes_the_door_before_its_estimate() -> None:
    """A first draft's walk is held to the door by every end-to-end test in the
    suite (``conftest.RequestBehindTheDoor``); a revision walks by its own."""
    revise = inspect.getsource(ReviseRun._walk)
    assert revise.index("self._close_request()") < revise.index("self._estimate_revise")


def test_the_suite_fails_a_walk_that_reads_the_request_with_the_door_open(tmp_path, pricing_path, monkeypatch):
    """The guard itself: a stage that reads the request before the door closes
    ends the run, so no end-to-end test passes with such a stage in the walk."""
    preflight = DraftingRun._preflight

    def reads_early(self):
        preflight(self)
        return self.job.request_text

    monkeypatch.setattr(DraftingRun, "_preflight", reads_early)
    v = _run(tmp_path, pricing_path).run()
    assert v.outcome == "failed" and "read the request while its door was open" in str(v.reason)


# ---- 2026-12-04 review, DC1: words answered "applied" reach what the job drafts -------------
ASKED = "Please draft special interrogatories to Delta Example Corporation."
ALSO = "Also requests for admission to Delta Example Corporation."


def _set_job(tmp_path, pricing_path, monkeypatch, seen):
    """A propounded set whose caption paper is settled, so its caption and plan
    come before the file is read (plan_early.py), stopped where it composes."""
    from test_drafting_served import _stop_at_finish, _two_defendants

    _stop_at_finish(monkeypatch, seen)
    client, seat = _two_defendants()
    make_inputs(tmp_path / "inputs")
    jd = make_job(tmp_path / "job", cls="discovery_set")
    env = {**envelope(cls="discovery_set"), "request_text": ASKED}
    (jd / "envelope.json").write_text(json.dumps(env))
    doc = json.loads((jd / "job.json").read_text())
    (jd / "job.json").write_text(json.dumps({**doc, "request_text": ASKED}))
    return DraftingRun(
        jd,
        inputs_dir=str(tmp_path / "inputs"),
        pricing=str(pricing_path),
        seat_factory=lambda: seat,
        client=client,
        log=lambda _m: None,
        readback_pause=0.0,
    )


def _attorney_adds(jd) -> str:
    """The daemon's answer to the attorney's same-thread email, as it decides it."""

    class _Daemon:
        pass

    req = {"key": "k1", "by": "a@firm.example", "at": "2026-12-04T10:00:00", "words": ALSO}
    with ra._door_lock(jd):
        return ra._decide(_Daemon(), jd / "envelope.json", req, door_closed=(jd / ra.DOOR).exists())["result"]


def _drafted(seen) -> set[str]:
    return {u["label"] for u in seen["units"]}


def test_words_added_while_the_file_is_pulled_are_in_the_plan(tmp_path, pricing_path, monkeypatch):
    """The attorney's "also requests for admission" arrives before any stage has
    read the request: the daemon answers applied, so the plan drafts them.
    FALSIFIER (DC1): plan before the door closes, or from the job as first
    loaded, and the set is told it was added and never drafted."""
    seen: dict = {}
    r = _set_job(tmp_path, pricing_path, monkeypatch, seen)
    answer: list[str] = []
    preflight = DraftingRun._preflight

    def then_he_adds(self):
        preflight(self)
        answer.append(_attorney_adds(self.job.job_dir))

    monkeypatch.setattr(DraftingRun, "_preflight", then_he_adds)
    r.run()
    assert answer == [ra.APPLIED]
    assert "plan" in seen["state"] and seen["state"].index("plan") < seen["state"].index("transcribe")
    assert _drafted(seen) == {"Special Interrogatories", "Requests for Admission"}


def test_words_added_once_the_plan_is_being_made_are_never_answered_applied(tmp_path, pricing_path, monkeypatch):
    """The same email arriving as the plan is made: the door is already shut, so
    the answer is compose_started (the broker keeps it as a change waiting for
    this job, or owes it to SMD), never applied to a plan that will not hold it.
    FALSIFIER (DC1): the reviewer's probe, where the door was still open here
    and the attorney was told his words reached a plan frozen without them."""
    seen: dict = {}
    r = _set_job(tmp_path, pricing_path, monkeypatch, seen)
    answer: list[str] = []
    stage = DraftingRun._stage

    def he_adds_at_the_plan(self, name, fn):
        if name == "plan" and not answer:
            answer.append(_attorney_adds(self.job.job_dir))
        return stage(self, name, fn)

    monkeypatch.setattr(DraftingRun, "_stage", he_adds_at_the_plan)
    r.run()
    assert answer == [ra.COMPOSE_STARTED]
    assert _drafted(seen) == {"Special Interrogatories"}


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens any file; the unopenable lock needs another uid")
def test_a_door_lock_this_process_cannot_open_is_a_named_resumable_failure(tmp_path, pricing_path) -> None:
    """2026-11-24, A&P: the root daemon made the lock 0640 root:root when the
    attorney added to his request, and the jobs-uid child died at compose as
    ``unexpected`` after $10.24. FALSIFIER: drop the catch in ``_close_request``
    and this sees a bare PermissionError."""
    r = _run(tmp_path, pricing_path)
    lock = r.job.job_dir / ra.LOCK
    lock.touch()
    lock.chmod(0o000)  # stands in for root's 0640 file, which the child reads as "other"
    try:
        with pytest.raises(DraftingFailed) as caught:
            r._close_request()
    finally:
        lock.chmod(0o644)
    reason = str(caught.value)
    assert REASON.match(reason) and reason.startswith("request_door_unopenable: ")
    assert endings.ending("request_door_unopenable") == endings.Ending("smd", ("failed",), True, "none")
    assert not (r.job.job_dir / ra.DOOR).exists()
