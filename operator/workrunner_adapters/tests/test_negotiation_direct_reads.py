"""The negotiation watch's three reads as ONE direct model call each (packs/law_ca/negotiation/job.py, through
chronology/direct.py ``work``), on a workspace whose wrapper can make direct calls: the real kind, the real runner
and the seat's own deciding code, the model port stood in (each read answers its call from a script), at $0.

What is held here: each read is one call and no agent session runs; the brief is the cached system prompt and the
documents a cached prefix the three reads share; the runner fills the step's own model; two of three reads still
decide and one read alone is still surfaced; a call with no usable answer is asked once more under its own key and
a second miss is still the declared stop. Every name, letter and figure is invented (test_negotiation_sitting.py's)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from workrunner.ports.model import ModelReply
from workrunner_adapters import direct_model
from workrunner_adapters.tests import test_negotiation_sitting as ns

#: What one stand-in call costs, in micros.
CALL_MICROS = 2_000
_KEY = re.compile(r"(read:\d+:\d+(?::again)?(?::long)?)")
_BLOCK = re.compile(r"^=== inputs/(.+?) ===\n", re.S)


class Model:
    """The model port, stood in: read ``r`` answers its call with ``script[r]`` (doc number -> its events), or no
    answer at all when ``script[r]`` is None. Every call kept, by its read key, with its request."""

    def __init__(self, script: dict[int, Any], empty_keys: tuple[str, ...] = ()) -> None:
        self.script, self.empty_keys = script, empty_keys
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def price(self, request: dict[str, Any]) -> int:
        return CALL_MICROS

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        found = _KEY.search(idem_key)
        assert found, idem_key
        key = found.group(1)
        self.calls.append((key, request))
        said = self.script[int(key.split(":")[1])]
        if said is None or key in self.empty_keys:
            return ModelReply({"text": "I could not find the documents.", "json": None, "stop_reason": "end_turn"},
                              CALL_MICROS, {})  # fmt: skip
        files = {
            m.group(1): b["text"][m.end() :]
            for b in request["messages"][0]["content"]
            if (m := _BLOCK.match(b.get("text") or ""))
        }
        index = json.loads(files["index.json"])
        assert all(d["file"] in files for d in index)  # every document's text is in the one message
        data = {"documents": [{"doc": d["doc"], "events": said.get(d["doc"], [])} for d in index]}
        return ModelReply({"text": json.dumps(data), "json": data, "stop_reason": "end_turn"}, CALL_MICROS, {})


class NoSessions(ns.Readers):
    """The worker port: any agent session at all is a failure of the direct route."""

    def run(self, idem_key: str, task: Any) -> Any:
        raise AssertionError(f"an agent session ran on the direct route: {idem_key}")


@pytest.fixture
def direct(monkeypatch: pytest.MonkeyPatch) -> Any:
    """A workspace whose wrapper can make direct calls: the lane's runner gets ``model`` as its port."""

    def use(model: Model) -> Model:
        monkeypatch.setattr(direct_model, "for_workspace", lambda state, batch: (model, direct_model.route(True, [])))
        return model

    return use


def _keys(model: Model) -> list[str]:
    return [k for k, _ in model.calls]


def test_each_read_is_one_direct_call_and_no_agent_session_runs(tmp_path: Path, direct: Any) -> None:
    model = direct(Model({r: {1: [ns.offer()], 2: [ns.RECITED]} for r in (1, 2, 3)}))
    seat = ns.Seat()
    assert ns._run(tmp_path, seat, NoSessions({})) == "delivered"
    assert _keys(model) == ["read:1:1", "read:2:1", "read:3:1"]  # three reads, three calls
    planned = [o for o in ns._entered(seat) if o["status"] == "enter"]
    assert [(o["file_id"], o["kind"], o["cents"]) for o in planned] == [("f-offer", "offer", 1_500_000)]
    (lien,) = [o for o in ns._entered(seat) if o["file_id"] == "f-lien"]
    assert lien["status"] == "not_an_event"  # the firm's letter reciting an offer is still never the carrier's offer
    (staged,) = seat.entered
    assert [len(d["reads"]) for d in staged["record"]["documents"]] == [3, 3]
    assert staged["record"]["cents"] > 0  # what the three calls cost reaches the seat with the record


def test_the_brief_is_the_system_prompt_and_the_documents_a_prefix_the_three_reads_share(
    tmp_path: Path, direct: Any
) -> None:
    model = direct(Model({r: {1: [ns.offer()]} for r in (1, 2, 3)}))
    assert ns._run(tmp_path, ns.Seat(), NoSessions({})) == "delivered"
    first = model.calls[0][1]
    assert first["model"] == "claude-opus-5-6"  # the step's own model (kind.toml), filled by the runner
    assert "OUT/events.json" in first["system"] and "write no file" in first["system"]
    assert "{out_dir}" not in first["system"] and "tools" not in first
    (turn,) = first["messages"]
    names = [_BLOCK.match(b["text"]).group(1) for b in turn["content"]]  # type: ignore[union-attr]
    assert names == ["index.json", "about.json", "doc-1.txt", "doc-2.txt"]
    assert "=== MESSAGE 0 |" in turn["content"][2]["text"]  # the seat's numbering, as a session saw it
    assert [bool(b.get("cache")) for b in turn["content"]] == [
        False,
        False,
        False,
        True,
    ]  # the inputs end a cached prefix
    # The three reads ask the same request: the second and third pay the cache rate for the documents.
    assert all(q == first for _k, q in model.calls)


def test_two_of_three_reads_still_decide_and_one_alone_is_surfaced(tmp_path: Path, direct: Any) -> None:
    direct(Model({1: {1: [ns.offer()]}, 2: {1: [ns.offer()]}, 3: {}}))
    seat = ns.Seat()
    assert ns._run(tmp_path, seat, NoSessions({})) == "delivered"
    (o,) = [o for o in ns._entered(seat) if o["file_id"] == "f-offer"]
    assert (o["status"], o["votes"]) == ("enter", 2)
    direct(Model({1: {}, 2: {1: [ns.offer()]}, 3: {}}))  # a variation: the one read that names it is the middle one
    seat = ns.Seat()
    assert ns._run(tmp_path / "alone", seat, NoSessions({})) == "delivered"
    (o,) = [o for o in ns._entered(seat) if o["file_id"] == "f-offer"]
    assert (o["status"], o["votes"], o["channel"]) == ("surfaced", 1, "triage")


def test_reads_that_disagree_on_the_figure_are_held_as_today(tmp_path: Path, direct: Any) -> None:
    other = ns.offer(amount=18000, sentence="Sample Mutual offers $18,000.00 today.")
    direct(Model({1: {1: [ns.offer()]}, 2: {1: [other]}, 3: {}}))
    seat = ns.Seat()
    assert ns._run(tmp_path, seat, NoSessions({})) == "delivered"
    assert not [o for o in ns._entered(seat) if o["status"] == "enter"]  # nothing two reads agree on is entered


def test_a_call_with_no_usable_answer_is_asked_once_more_and_a_second_miss_is_the_stop(
    tmp_path: Path, direct: Any
) -> None:
    model = direct(Model({r: {1: [ns.offer()]} for r in (1, 2, 3)}, empty_keys=("read:2:1",)))
    assert ns._run(tmp_path, ns.Seat(), NoSessions({})) == "delivered"
    assert _keys(model) == ["read:1:1", "read:2:1", "read:2:1:again", "read:3:1"]
    model = direct(Model({1: {1: [ns.offer()]}, 2: None, 3: {1: [ns.offer()]}}))
    seat = ns.Seat()
    assert ns._run(tmp_path / "miss", seat, NoSessions({}), job=ns.NEXT) == "could_not_work_failed"
    assert _keys(model) == ["read:1:1", "read:2:1", "read:2:1:again"]  # stopped at the read that gave nothing
    assert seat.entered == [] and [a["code"] for op, a in seat.calls if op == "negotiation_end"] == ["work_failed"]


def test_the_run_shape_old_and_new_on_the_same_slot(tmp_path: Path, direct: Any, capsys: Any) -> None:
    """The measure the PR reports: the same invented slot read as agent sessions (a workspace that cannot make
    direct calls, as every job before this change) and as direct calls."""
    script = {r: {1: [ns.offer()], 2: [ns.RECITED]} for r in (1, 2, 3)}
    readers = ns.Readers(script)
    assert ns._run(tmp_path / "old", ns.Seat(), readers) == "delivered"
    model = direct(Model(script))
    assert ns._run(tmp_path / "new", ns.Seat(), NoSessions({})) == "delivered"
    old = {"agent_sessions": len(readers.keys), "direct_calls": 0}
    new = {"agent_sessions": 0, "direct_calls": len(model.calls),
           "cached_prefix_shared_by": sum(1 for _k, q in model.calls if q == model.calls[0][1])}  # fmt: skip
    print(f"run shape per slot: old {old}, new {new}")
    assert old == {"agent_sessions": 3, "direct_calls": 0}
    assert new == {"agent_sessions": 0, "direct_calls": 3, "cached_prefix_shared_by": 3}
