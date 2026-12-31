"""The chronology on the direct route: every run that reads kept files and writes one JSON answer is ONE model call
with its brief as the system prompt, not an agent session; each chunk is read at full price at most twice; the
firm's half-price batch asks a round at once; and a matter of 40 visits and 300 pages makes a bounded number of
calls. Every file, name, date and value is invented; no model is called.

The measured cause (2026-12-11): one workspace chronology ran 1,817 fresh agent sessions, one per file per step,
and read each chunk of pages three to five times (facts, gap, reviser, two measure readers).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import common, direct as DR
from packs.law_ca.tests import chron_support as cs, direct_support as ds, visit_support as vs
from packs.law_ca.tests.test_chronology_visit_method import PROSE_WHOLE
from document_deliverables.runs.api import Done, ModelReply, NeedHelp

#: The agent sessions the direct route keeps: the firm's form and the composed chronology read folders and write
#: Word files (the prose writer too, which this matter never needs).
SESSIONS = ("form", "compose")


def _run(ctx: Any) -> None:
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)


def test_each_single_file_run_is_one_direct_call_with_its_cached_brief_and_opens_no_session(tmp_path: Path) -> None:
    ctx = ds.DirectCtx(tmp_path)
    _run(ctx)
    assert ctx.results["pages"]["calls"] == DR.DIRECT
    assert {k.split(":")[0] for k in ctx.sessions()} <= set(SESSIONS), ctx.sessions()
    stages = {k.split(":")[0] for k, _q, _b in ctx.model_calls}
    assert {"sort", "records", "transcribe", "labels", "facts", "gap", "write", "revise", "measure"} <= stages, stages
    for key, request, _batched in ctx.model_calls:
        assert "model" not in request, "the step's declared model is filled in by the runner"
        assert request["system"].endswith(DR.NOTE.format(answer=ds._answer_name(request["system"]))), key
        assert "{out_dir}" not in request["system"], key
        if not key.startswith("gap:"):
            assert len(request["messages"]) == 1, key
    first = next(q for k, q, _b in ctx.model_calls if k.startswith("facts:"))
    assert first["system"].startswith(common.brief("facts", ctx.results["pages"]["briefs"]).rstrip()[:200])


def test_the_direct_route_files_the_same_chronology_as_sessions(tmp_path: Path) -> None:
    """A variation the change was not built from: the same matter through sessions and through direct calls."""
    (tmp_path / "s").mkdir()
    (tmp_path / "d").mkdir()
    sessions, calls = vs.Ctx(tmp_path / "s"), ds.DirectCtx(tmp_path / "d")
    _run(sessions)
    _run(calls)
    assert sessions.results["pages"]["calls"] == DR.SESSIONS, "no route read: agent sessions, as before"
    assert vs.rows_filed(calls) == vs.rows_filed(sessions)
    assert len(sessions.calls) > 3 * len(calls.sessions())


def test_a_chunk_is_read_at_full_price_twice_at_most(tmp_path: Path) -> None:
    ctx = ds.DirectCtx(tmp_path)
    _run(ctx)
    chunks = [t for k, kept in ctx.given.items() if k.startswith("facts:") for t in [kept["pages.txt"].decode()]]
    assert chunks
    for text in chunks:
        reads = [k for k in ctx.full_reads(text) if not k.startswith("measure:")]
        assert len(reads) <= 2, reads
        assert [k.split(":")[0] for k in reads] == ["facts", "revise"], reads
    gaps = [q for k, q, _b in ctx.model_calls if k.startswith("gap:")]
    assert gaps and all(len(q["messages"]) == 3 and q["messages"][0]["content"][-1].get("cache") for q in gaps), (
        "the gap task is a second turn on the facts call's cached pages"
    )


def test_the_firms_batch_asks_a_round_at_once_and_each_answer_is_then_replayed(tmp_path: Path) -> None:
    ctx = ds.DirectCtx(tmp_path, batch=("transcribe", "facts", "write"))
    _run(ctx)
    batched = {k.split(":")[0] for k, _q, b in ctx.model_calls if b}
    assert batched <= {"transcribe", "facts", "gap", "write"}, batched
    assert {"facts", "gap", "write"} <= batched, ctx.batches
    assert ctx.replays >= sum(len(b) for b in ctx.batches), "every batched answer is read back free"
    (tmp_path / "none").mkdir()
    unbatched = ds.DirectCtx(tmp_path / "none", batch=())
    _run(unbatched)
    assert not unbatched.batches and vs.rows_filed(unbatched) == vs.rows_filed(ctx)


def _facts_reply(ctx: ds.DirectCtx, content: dict[str, Any], prefix: str = "facts:v001:") -> None:
    """Each call under ``prefix`` (the ED visit's facts call), and its second asking, answered with ``content``."""
    real = ctx._model

    def model(call_key: str, request: dict[str, Any], batched: bool) -> ModelReply:
        if call_key.startswith(prefix):
            return ModelReply(content=content, cost_micros=ds.CALL_MICROS, usage={})
        return real(call_key, request, batched)

    ctx._model = model  # type: ignore[method-assign]


@pytest.mark.parametrize("batch", [(), ("facts",)], ids=["one_by_one", "batched"])
def test_an_answer_that_cannot_be_read_twice_sends_its_visit_to_the_second_writer(
    tmp_path: Path, batch: tuple[str, ...]
) -> None:
    ctx = ds.DirectCtx(tmp_path, batch=batch)
    _facts_reply(ctx, {"text": "{", "json": None, "stop_reason": "max_tokens"})
    ctx.over["prose:"] = {"map.md": PROSE_WHOLE}
    _run(ctx)
    assert [n["vid"] for n in ctx.results["merge"]["no_row"]] == ["v001"]


def test_a_call_the_model_did_not_answer_stops_for_help_and_is_never_taken_for_a_bad_answer(tmp_path: Path) -> None:
    """FALSIFIER: an outage at the facts step sends every visit to the second writer, one after another, paid."""
    ctx = ds.DirectCtx(tmp_path)
    _facts_reply(ctx, {"error": "invented_outage"})
    step, outcome = cs.run(ctx)
    assert step == "facts" and isinstance(outcome, NeedHelp) and "invented_outage" in outcome.tried


def test_page_labels_the_model_did_not_answer_stop_for_help_and_a_bad_answer_leaves_its_pages_unlabelled(
    tmp_path: Path,
) -> None:
    for name in ("out", "bad"):
        (tmp_path / name).mkdir()
    ctx = ds.DirectCtx(tmp_path / "out")
    _facts_reply(ctx, {"error": "invented_outage"}, "labels:")
    step, outcome = cs.run(ctx, until="labels")
    assert step == "labels" and isinstance(outcome, NeedHelp) and "invented_outage" in outcome.tried
    ctx = ds.DirectCtx(tmp_path / "bad")
    _facts_reply(ctx, {"text": "{", "json": None, "stop_reason": "end_turn"}, "labels:")
    _step, outcome = cs.run(ctx, until="labels")
    assert isinstance(outcome, Done) and outcome.result["labels"] == {}


def test_a_workspace_that_cannot_make_direct_calls_keeps_agent_sessions(tmp_path: Path) -> None:
    ctx = ds.DirectCtx(tmp_path, direct=False)
    _run(ctx)
    assert ctx.results["pages"]["calls"] == DR.SESSIONS and not ctx.model_calls


@pytest.mark.parametrize("switch,want", [(False, DR.SESSIONS), (True, DR.DIRECT)], ids=["sessions", "direct"])
def test_the_firms_route_switch_plans_a_new_task(tmp_path: Path, switch: bool, want: str) -> None:
    """``levers.chron_route``: ``sessions`` plans a new job on agent sessions, ``direct`` on direct calls."""
    ctx = ds.DirectCtx(tmp_path)
    ctx.route["plan"] = switch  # the firm's switch as the workspace's route read carries it
    _run(ctx)
    assert ctx.results["pages"]["calls"] == want
    if want == DR.SESSIONS:
        assert not ctx.model_calls and len(ctx.sessions()) > 10, "every run an agent session, as before"
    else:
        assert {k.split(":")[0] for k in ctx.sessions()} <= set(SESSIONS)


@pytest.mark.parametrize("planned_on", [DR.DIRECT, DR.SESSIONS])
def test_a_planned_task_keeps_its_route_when_the_switch_flips(tmp_path: Path, planned_on: str) -> None:
    ctx = ds.DirectCtx(tmp_path)
    ctx.route["plan"] = planned_on == DR.DIRECT
    cs.run(ctx, until="pages")
    assert ctx.results["pages"]["calls"] == planned_on
    ctx.route["plan"] = planned_on != DR.DIRECT  # the firm flips the switch mid-job
    before = len(ctx.model_calls)
    _run(ctx)
    if planned_on == DR.DIRECT:
        assert {k.split(":")[0] for k in ctx.sessions()} <= set(SESSIONS), "still direct calls"
        assert len(ctx.model_calls) > before
    else:
        assert len(ctx.model_calls) == before, "still agent sessions"


def test_a_task_planned_on_sessions_keeps_them_after_the_workspace_can_make_calls(tmp_path: Path) -> None:
    """A job planned before this release replays its settled sessions: none of its runs becomes a call."""
    ctx = ds.DirectCtx(tmp_path, direct=False)
    cs.run(ctx, until="labels")
    ctx.route["direct"] = True
    _run(ctx)
    assert not [k for k, _q, _b in ctx.model_calls if not k.startswith("sort:")], "only steps before planning"


@pytest.mark.parametrize("route", ["sessions", "direct", "direct+batch"])
def test_a_forty_visit_matter_makes_a_bounded_number_of_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              route: str) -> None:  # fmt: skip
    """The cost check: a made-up matter of 40 visits and 300 pages (one picture in ten), counted from the fakes."""
    texts, pictures, facts = ds.big_matter(visits=40, pages_per_visit=7, pictures_every=10)
    texts |= ds.big_matter(visits=20, pages_per_visit=1, pictures_every=10, prefix="Short", year=2024)[0]  # 300 pages
    monkeypatch.setattr(vs, "lay_out", lambda folder: None)
    monkeypatch.setattr(vs, "TEXTS", texts)
    monkeypatch.setattr(
        vs, "FACTS", {**facts, **{k: [{"cat": "treatment", "fact": "a short visit"}] for k in texts if k not in facts}}
    )
    monkeypatch.setattr(vs, "PICTURE", ("none.pdf", 0))
    monkeypatch.setattr(vs, "page_text", lambda f, p: texts[(f, p)])
    batch = ("transcribe", "facts", "write") if route == "direct+batch" else ()
    ctx = ds.DirectCtx(tmp_path, batch=batch, direct=route != "sessions")
    ds.lay_out_big(ctx.records, texts, pictures)
    vs.measure_passes(ctx)  # the subject here is the count of calls, not the bar (test_chronology_measure.py)
    _run(ctx)
    assert len(texts) == 300 and len(ctx.results["visits"]["visits"]) == 60
    COUNTS[route] = {"sessions": len(ctx.sessions()), "calls": len(ctx.model_calls), "batches": len(ctx.batches),
                     "batched": sum(1 for _k, _q, b in ctx.model_calls if b)}  # fmt: skip
    if route == "sessions":
        assert len(ctx.sessions()) > 200, COUNTS
    else:
        assert len(ctx.sessions()) <= 2, COUNTS  # the form and the composed chronology
        assert len(ctx.model_calls) <= 7 * 60, COUNTS  # at most seven calls a visit, all told
    if route == "direct+batch":
        assert COUNTS[route]["batched"] >= 2 * 60 and COUNTS[route]["batches"] <= 6, COUNTS


COUNTS: dict[str, dict[str, int]] = {}
