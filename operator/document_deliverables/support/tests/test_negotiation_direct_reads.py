"""The negotiation watch's reads as ONE direct model call each (packs/law_ca/negotiation/task.py, through
chronology/direct.py ``work``), on a workspace whose wrapper can make direct calls: the real kind, the real runner
and the seat's own deciding code, the model port stood in (each read answers its call from a script), at $0.

What is held here: each read is one call and no agent session runs; the brief is the cached system prompt and the
documents a cached prefix the reads share; the runner fills the step's own model; a call with no usable answer is asked once more under its own key and
a second miss is still the declared stop. Every name, letter and figure is invented (test_negotiation_sitting.py's)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.ports.model import ModelReply
from document_deliverables.support import direct_model
from document_deliverables.support.tests import test_negotiation_sitting as ns

#: What one stand-in call costs, in micros.
CALL_MICROS = 2_000
_KEY = re.compile(r"(look|read:\d+:\d+(?::again)?(?::long)?)")
_BLOCK = re.compile(r"^=== inputs/(.+?) ===\n", re.S)


class Model:
    """The model port, stood in: read ``r`` answers its call with ``script[r]`` (matter -> its lists), or no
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
        if key == "look":
            data = {"emails": [{"n": 1, "moves": True}]}
            return ModelReply({"text": json.dumps(data), "json": data, "stop_reason": "end_turn"}, CALL_MICROS, {})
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
        data = ns.answer(index, said)
        return ModelReply({"text": json.dumps(data), "json": data, "stop_reason": "end_turn"}, CALL_MICROS, {})


class NoSessions(ns.Readers):
    """The worker port: any agent session at all is a failure of the direct route."""

    def run(self, idem_key: str, task: Any) -> Any:
        raise AssertionError(f"an agent session ran on the direct route: {idem_key}")


@pytest.fixture
def direct(monkeypatch: pytest.MonkeyPatch) -> Any:
    """A workspace whose wrapper can make direct calls: the kind's runner gets ``model`` as its port."""

    def use(model: Model) -> Model:
        monkeypatch.setattr(direct_model, "for_workspace", lambda state, batch: (model, direct_model.route(True, [])))
        return model

    return use


def _keys(model: Model) -> list[str]:
    return [k for k, _ in model.calls]


def test_each_read_is_one_direct_call_and_no_agent_session_runs(tmp_path: Path, direct: Any) -> None:
    model = direct(Model(ns.GOOD))
    seat = ns.Seat()
    assert ns._run(tmp_path, seat, NoSessions({})) == "delivered"
    assert _keys(model) == ["read:1:1", "read:2:1"]
    assert [(o["file_id"], o["status"], o["cents"]) for o in ns._entered(seat)] == [("f-offer", "enter", 1_500_000)]
    assert seat.entered[0]["record"]["cents"] > 0  # what the calls cost reaches the seat with the record


def test_the_brief_is_the_system_prompt_and_the_documents_a_prefix_the_reads_share(tmp_path: Path, direct: Any) -> None:
    model = direct(Model(ns.GOOD))
    assert ns._run(tmp_path, ns.Seat(), NoSessions({})) == "delivered"
    first = model.calls[0][1]
    assert first["model"] == "claude-opus-5-6"  # the step's own model (kind.toml), filled by the runner
    assert "OUT/lists.json" in first["system"] and "write no file" in first["system"]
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
    # The reads ask the same request: the second pays the cache rate for the documents.
    assert all(q == first for _k, q in model.calls)


def test_a_reader_with_no_usable_answer_is_asked_once_more_and_a_second_miss_counts_a_try(
    tmp_path: Path, direct: Any
) -> None:
    """One reader's silence about a matter must not pass for "nothing here"."""
    model = direct(Model(ns.GOOD, empty_keys=("read:2:1",)))
    assert ns._run(tmp_path, ns.Seat(), NoSessions({})) == "delivered"
    assert _keys(model) == ["read:1:1", "read:2:1", "read:2:1:again"]
    model = direct(Model({**ns.GOOD, 2: None}))
    seat = ns.Seat()
    assert ns._run(tmp_path / "miss", seat, NoSessions({}), task=ns.NEXT) == "delivered"
    assert _keys(model) == ["read:1:1", "read:2:1", "read:2:1:again"]
    record = seat.entered[0]["record"]
    assert record["matters"] == [] and {d["failed"] for d in record["documents"]} == {"read_unusable"}
    assert ns._entered(seat) == []


def test_the_run_shape_old_and_new_on_the_same_slot(tmp_path: Path, direct: Any, capsys: Any) -> None:
    """The measure the PR reports: the same invented slot read as agent sessions (a workspace that cannot make
    direct calls, as every task before this change) and as direct calls."""
    readers = ns.Readers(ns.GOOD)
    assert ns._run(tmp_path / "old", ns.Seat(), readers) == "delivered"
    model = direct(Model(ns.GOOD))
    assert ns._run(tmp_path / "new", ns.Seat(), NoSessions({})) == "delivered"
    old = {"agent_sessions": len(readers.keys), "direct_calls": 0}
    new = {"agent_sessions": 0, "direct_calls": len(model.calls),
           "cached_prefix_shared_by": sum(1 for _k, q in model.calls if q == model.calls[0][1])}  # fmt: skip
    print(f"run shape per slot: old {old}, new {new}")
    assert old == {"agent_sessions": 2, "direct_calls": 0}
    assert new == {"agent_sessions": 0, "direct_calls": 2, "cached_prefix_shared_by": 2}


def test_the_seats_other_emails_are_looked_at_once_and_the_answer_goes_back_in_the_record(
    tmp_path: Path, direct: Any
) -> None:
    model = direct(Model(ns.GOOD))
    seat = ns.Seat({**ns.PLAN, "emails": [{"file_id": "f-mail", "text": "Please see attached."}], "emails_waiting": 0})
    assert ns._run(tmp_path, seat, NoSessions({})) == "delivered"
    assert _keys(model) == ["look", "read:1:1", "read:2:1"]
    assert model.calls[0][1]["model"] == "claude-opus-5-6"
    assert seat.entered[0]["record"]["looked"] == {"f-mail": True}
