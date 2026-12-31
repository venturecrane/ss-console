"""The firm's half-price batch for the chronology's single-file steps past transcription, facts and writing:
``labels``, ``revise`` (and the measure's repair, a revise run), ``measure``, ``sort`` and ``cite`` (its image reads).

Each is off until the firm's setting (the seat's ``levers.batch_stages``) names it. Named, the step asks its round of
direct calls at once and its own loop replays each answer, so its result equals the one-by-one result on the same
stand-in model; an answer the batch did not bring back ends exactly as a failed direct call does. Every file, name,
date and value is invented; no model is called.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import direct as DR
from packs.law_ca.tests import chron_support as cs, direct_support as ds, visit_support as vs
from document_deliverables.runs.api import ModelReply
from document_deliverables.support import direct_model as DM

#: The stages this change adds, as the firm's setting names them.
STAGES = ("labels", "revise", "measure", "sort", "cite")
#: Every step whose result must not change with the batch.
STEPS = ("sort", "labels", "facts", "write", "revise", "check", "measure", "cite", "group", "exhibits", "file")


def _big(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[Any, str], set[Any]]:
    """test_chronology_direct_calls' 300-page matter: three sort groups, sixty visits, pictures to cite."""
    texts, pictures, facts = ds.big_matter(visits=40, pages_per_visit=7, pictures_every=10)
    texts |= ds.big_matter(visits=20, pages_per_visit=1, pictures_every=10, prefix="Short", year=2024)[0]
    monkeypatch.setattr(vs, "lay_out", lambda folder: None)
    monkeypatch.setattr(vs, "TEXTS", texts)
    monkeypatch.setattr(
        vs, "FACTS", {**facts, **{k: [{"cat": "treatment", "fact": "a short visit"}] for k in texts if k not in facts}}
    )
    monkeypatch.setattr(vs, "PICTURE", ("none.pdf", 0))
    monkeypatch.setattr(vs, "page_text", lambda f, p: texts[(f, p)])
    return texts, pictures


def _run(ctx: Any, laid: tuple[dict[Any, str], set[Any]]) -> tuple[str, Any]:
    ds.lay_out_big(ctx.records, *laid)
    vs.measure_passes(ctx)
    return cs.run(ctx)


def _results(ctx: Any) -> dict[str, Any]:
    return json.loads(json.dumps({s: ctx.results.get(s) for s in STEPS}, sort_keys=True, default=str))


def _batched(ctx: Any) -> set[str]:
    """The firm's stage name of every call asked in a batch."""
    return {DR.lever(k) for k, _q, b in ctx.model_calls if b}


@pytest.mark.parametrize("stage", ("transcribe", "facts", "write", *STAGES))
def test_a_named_stage_is_asked_as_one_batch_and_the_step_ends_as_it_does_one_by_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    laid = _big(monkeypatch)
    (tmp_path / "one").mkdir()
    (tmp_path / "batch").mkdir()
    one = ds.DirectCtx(tmp_path / "one", batch=())
    named = ds.DirectCtx(tmp_path / "batch", batch=(stage,))
    assert _run(one, laid)[0] == _run(named, laid)[0] == "file"
    assert not one.batches, "nothing is batched for a firm whose setting names no stage"
    assert _batched(named) == {stage}, "only the named stage is batched"
    assert sum(1 for _k, _q, b in named.model_calls if b) > 1
    assert named.replays >= sum(len(b) for b in named.batches), "every batched answer is read back free"
    assert _results(named) == _results(one), "the batch changes what is paid, never what the steps do"
    assert vs.rows_filed(named) == vs.rows_filed(one)


def test_the_stages_already_batched_do_not_turn_these_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A firm that batches transcription, facts and writing (#4561) keeps every other step one call at a time."""
    laid = _big(monkeypatch)
    ctx = ds.DirectCtx(tmp_path, batch=("transcribe", "facts", "write"))
    assert _run(ctx, laid)[0] == "file"
    assert not _batched(ctx) & set(STAGES), _batched(ctx)


class _Lost(ds.DirectCtx):
    """A stand-in model that brings back no answer for the first ask of every run of the five stages, in a batch
    or one by one; the run's ``:again`` (where its step has one) is answered."""

    def _model(self, call_key: str, request: dict[str, Any], batched: bool) -> ModelReply:
        if DR.lever(call_key) in STAGES and not call_key.endswith((":again", ":long")):
            memo = (call_key, json.dumps(request, sort_keys=True))
            if memo in self.settled:
                self.replays += 1
                return self.settled[memo]
            self.model_calls.append((call_key, request, batched))
            self.settled[memo] = ModelReply({"error": "errored"}, 0, {})  # settled: a replay is the same failure
            return self.settled[memo]
        return super()._model(call_key, request, batched)


def test_an_answer_the_batch_did_not_bring_back_ends_as_a_failed_direct_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    laid = _big(monkeypatch)
    (tmp_path / "one").mkdir()
    (tmp_path / "batch").mkdir()
    one, named = _Lost(tmp_path / "one", batch=()), _Lost(tmp_path / "batch", batch=STAGES)
    ended = _run(one, laid), _run(named, laid)
    assert ended[0][0] == ended[1][0], ended
    assert _batched(named) == set(STAGES)
    again = [k for k, _q, b in named.model_calls if k.endswith(":again")]
    assert again and not [k for k, _q, b in named.model_calls if b and k.endswith(":again")], (
        "each lost answer is asked once more on its own, as the step asks after a failed call"
    )
    assert {DR.lever(k) for k in again} == {"labels", "revise", "measure"}, "the steps that ask again do"
    assert _results(named) == _results(one)


def test_a_round_whose_window_ran_out_is_asked_directly_by_each_step_and_ends_the_same(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every batched stage named, every round's window run out (the port's ``window_elapsed``, as a stand-in in a
    $0 rehearsal can answer it): each step asks every call directly, between its own pause checks, and every
    step's result is the one-by-one result."""
    laid = _big(monkeypatch)
    (tmp_path / "one").mkdir()
    (tmp_path / "out").mkdir()
    one = ds.DirectCtx(tmp_path / "one", batch=())
    out = ds.DirectCtx(tmp_path / "out", batch=("transcribe", "facts", "write", *STAGES))
    out.window_out = lambda _key: True
    assert _run(one, laid)[0] == _run(out, laid)[0] == "file"
    assert out.batches and not [k for k, _q, b in out.model_calls if b], "no answer came from a batch"
    asked = {k for b in out.batches for k in b}
    assert asked <= {k for k, _q, _b in out.model_calls}, "each handed-back call was then asked directly"
    assert _results(out) == _results(one)


# -- the measure's repair: a revise run, batched with revise ---------------------------------------------------


class _Misses(ds.DirectCtx):
    """Both measure readers of reading 1 find an invented fact missing on the first page of every chunk."""

    def _made(self, call_key: str, kept: dict[str, bytes]) -> dict[str, Any]:
        if call_key.startswith("measure:1:"):
            answer = cs.measure_answer(kept, vs.facts_answer)
            m = re.search(r"(?m)^=== FILE: (.+?) \(fileId [^)]*\) ===\n\[p\.(\d+)\]", kept["pages.txt"].decode())
            assert m is not None
            missed = {"fact": "invented finding", "file": m[1], "p": int(m[2])}
            return {"measure.json": {**answer, "missing": [*answer["missing"], missed]}}
        return super()._made(call_key, kept)


def test_the_measures_repair_follows_the_revise_setting(tmp_path: Path) -> None:
    (tmp_path / "one").mkdir()
    (tmp_path / "batch").mkdir()
    one, named = _Misses(tmp_path / "one", batch=()), _Misses(tmp_path / "batch", batch=("revise",))
    assert cs.run(one, until="cite") and cs.run(named, until="cite")
    repairs = [k for k, _q, b in named.model_calls if k.startswith("revise:bar:")]
    assert len({k.split(":")[2] for k in repairs}) > 1, "more than one visit repaired"
    assert all(b for k, _q, b in named.model_calls if k.startswith("revise:bar:")), "asked as one batch"
    assert not [k for k, _q, b in one.model_calls if b]
    assert named.results.get("measure") == one.results.get("measure")


# -- the setting, end to end: the seat's names reach the kind's ------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_the_seats_setting_names_each_stage_as_the_kind_reads_it(stage: str) -> None:
    # The firm's settings check accepting the name: runners/tasks/tests/test_chron_route_lever.py (the jobs runner).
    assert DM.route(True, [stage])["batch"] == [stage], "the workspace's route carries it to the kind"
    assert DM.route(True, [])["batch"] == [], "absent from the setting: off"
    key = {"cite": "images:0", "revise": "revise:bar:v001:0.0"}.get(stage, f"{stage}:0")
    assert DR.lever(key) == stage, "the kind's run follows that name"
    assert DM._stage({"stage": DR.stage(key)}) == stage, "and the doorway batches it under the firm's own name"
