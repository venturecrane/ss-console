"""The workspace's Model port (direct_model.py) on the jobs runner's own doorway, and its client over the root
wrapper (wrapper_api.py): one call with its brief cached, a page picture read from the job's kept files, the cost
priced from the reply's usage, the firm's batch at half price with a window after which the rest is called
directly, and no direct call at all where the wrapper cannot make one.

The API is a stand-in throughout; every value is invented; no model is called.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("jobs.llm", reason="the jobs runner's own venv")
pytest.importorskip("anthropic", reason="the jobs runner's own venv")

from workrunner_adapters import direct_model as DM, wrapper_api as WA

IDEM = "7:1:facts:facts:v001:0.0:abcdef0123456789"
SYSTEM = "Read inputs/pages.txt and write OUT/rows.json." + "\n" * 3


def _request(stage: str = "facts", **over: Any) -> dict[str, Any]:
    text = {"type": "text", "text": "=== inputs/pages.txt ===\n[p.1]\nNeck pain.", "cache": True}
    return {"stage": stage, "model": "claude-opus-5-5", "effort": "high", "max_tokens": 1000, "system": SYSTEM,
            "messages": [{"role": "user", "content": [text]}], **over}  # fmt: skip


def _message(text: str, inp: int = 1000, out: int = 200) -> Any:
    usage = SimpleNamespace(input_tokens=inp, output_tokens=out, cache_read_input_tokens=0,
                            cache_creation_input_tokens=0)  # fmt: skip
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", usage=usage)


class Batches:
    def __init__(self, api: "Api", ends: bool) -> None:
        self.api, self.ends = api, ends
        self.made: list[list[dict[str, Any]]] = []
        self.cancelled: list[str] = []

    def create(self, requests: list[dict[str, Any]]) -> Any:
        self.made.append(requests)
        return SimpleNamespace(id=f"msgbatch_{len(self.made)}")

    def retrieve(self, batch_id: str) -> Any:
        return SimpleNamespace(processing_status="ended" if self.ends else "in_progress")

    def results(self, batch_id: str) -> Any:
        for r in self.made[int(batch_id.split("_")[1]) - 1]:
            said = json.dumps({"rows": [r["params"]["messages"][0]["content"][0]["text"][-10:]]})
            yield SimpleNamespace(custom_id=r["custom_id"],
                                  result=SimpleNamespace(type="succeeded", message=_message(said)))  # fmt: skip

    def cancel(self, batch_id: str) -> Any:
        self.cancelled.append(batch_id)
        return SimpleNamespace(id=batch_id)


class Api:
    """The Messages API as the doorway calls it: every live request recorded."""

    def __init__(self, ends: bool = True) -> None:
        self.live: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(create=self.create, batches=Batches(self, ends))

    def create(self, **params: Any) -> Any:
        self.live.append(params)
        return _message(json.dumps({"rows": ["a fact"]}))


def _port(tmp: Path, api: Api, batch: frozenset[str] = frozenset(), window: float = 5.0) -> DM.DirectModel:
    return DM.DirectModel(client=api, state_dir=tmp, pricing=DM.PRICING, batch_stages=batch, window_s=window,
                          poll_s=0.0, log=lambda _m: None)  # fmt: skip


def test_one_call_carries_its_brief_as_a_cached_system_prompt_and_is_priced_from_its_usage(tmp_path: Path) -> None:
    api = Api()
    reply = _port(tmp_path, api).call(IDEM, _request())
    assert reply.content["json"] == {"rows": ["a fact"]} and reply.content["stop_reason"] == "end_turn"
    sent = api.live[0]
    assert sent["system"][0]["text"] == SYSTEM and sent["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert sent["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}, "the pages a turn rereads"
    assert "tools" not in sent and sent["model"] == "claude-opus-5-5"
    # 1,000 tokens in at $4 a million and 200 out at $20 a million (the price table's Opus 5.5 row).
    assert reply.cost_micros == 4000 + 4000
    rows = [json.loads(line) for line in (tmp_path / "usage-ledger.jsonl").read_text().splitlines()]
    assert [(r["stage"], r["in"], r["out"], r["batch"]) for r in rows] == [("facts", 1000, 200, False)]


def test_a_page_picture_is_read_from_the_jobs_kept_files_never_carried_in_the_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[int, str]] = []
    monkeypatch.setattr(DM.kept_files, "read_kept", lambda d, job, ref: seen.append((job, ref["sha256"])) or b"PNG")
    picture = {"type": "image", "kept": {"name": "images/00000.png", "sha256": "ab" * 32, "size": 3},
               "media_type": "image/png"}  # fmt: skip
    api = Api()
    request = _request(stage="transcribe")
    request["messages"][0]["content"].append(picture)
    _port(tmp_path, api).call(IDEM, request)
    assert seen == [(7, "ab" * 32)], "the job of the call's own key"
    block = api.live[0]["messages"][0]["content"][1]
    assert block == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "UE5H"}}


def test_the_firms_batch_is_half_price_and_answers_each_call(tmp_path: Path) -> None:
    api = Api()
    pairs = [(f"7:1:facts:facts:v00{n}:0.0:abcdef0123456789", _request()) for n in range(3)]
    pairs[1][1]["messages"][0]["content"][0]["text"] += " Second."
    replies = _port(tmp_path, api, frozenset({"facts"})).call_many(pairs)
    assert not api.live and len(api.messages.batches.made) == 1 and len(api.messages.batches.made[0]) == 3
    assert [r.usage["batch"] for r in replies] == [True] * 3
    assert all(r.cost_micros == 4000 for r in replies), "half of 8,000"
    assert "Second" in replies[1].content["json"]["rows"][0], "each reply is its own call's"


def test_a_stage_the_firm_does_not_batch_is_called_one_by_one(tmp_path: Path) -> None:
    api = Api()
    pairs = [(f"7:1:labels:labels:{n}:abcdef0123456789", _request(stage="labels")) for n in range(2)]
    replies = _port(tmp_path, api, frozenset({"facts"})).call_many(pairs)
    assert len(api.live) == 2 and not api.messages.batches.made
    assert [r.usage["batch"] for r in replies] == [False, False]


def test_a_batch_past_its_window_is_cancelled_and_its_calls_made_directly(tmp_path: Path) -> None:
    api = Api(ends=False)
    pairs = [(f"7:1:write:write:v00{n}.g1.write:abcdef0123456789", _request(stage="write")) for n in range(2)]
    replies = _port(tmp_path, api, frozenset({"write"}), window=0.0).call_many(pairs)
    assert api.messages.batches.cancelled == ["msgbatch_1"], "the batch is given up, not left to bill for more"
    assert len(api.live) == 2 and all(r.content["json"] == {"rows": ["a fact"]} for r in replies)
    assert not list((tmp_path / "batches").iterdir()), "no later batch of the step resumes it"


def test_a_call_with_no_answer_after_the_doorways_retries_is_an_error_reply_not_a_crash(tmp_path: Path) -> None:
    def refuse(**_params: Any) -> Any:
        raise WA.api_error("HTTP 400")

    api = Api()
    api.messages.create = refuse
    reply = _port(tmp_path, api).call(IDEM, _request())
    assert reply.content == {"error": "APIStatusError"} and reply.cost_micros == 0


class Wrapper:
    """``sudo -n workrunner-agent`` as the client runs it: what it answers each argv."""

    def __init__(self, answers: dict[str, tuple[int, str]]) -> None:
        self.answers, self.argv = answers, []

    def __call__(self, argv: list[str], **kw: Any) -> Any:
        self.argv.append((argv, kw.get("input")))
        code, out = self.answers.get(" ".join(argv[3:5]), (2, "REFUSED_HERE usage"))
        return subprocess.CompletedProcess(argv, code, out.encode(), b"")


def test_the_wrapper_client_sends_each_op_to_the_root_wrapper_and_reads_its_answer() -> None:
    said = json.dumps({"content": [{"type": "text", "text": "{}"}], "stop_reason": "end_turn",
                       "usage": {"input_tokens": 1, "output_tokens": 1}})  # fmt: skip
    results = "\n".join(json.dumps({"custom_id": f"c{n}", "result": {"type": "succeeded"}}) for n in range(2))
    run = Wrapper({"--api-ready": (0, ""), "--api messages": (0, said), "--api batch-results": (0, results),
                   "--api batch-get": (6, "HTTP 529\n")})  # fmt: skip
    client = WA.WrapperClient(run=run)
    assert client.ready()
    got = client.messages.create(model="m", max_tokens=1, messages=[])
    assert got.content[0].text == "{}" and got.usage.input_tokens == 1
    assert run.argv[-1][0][:3] == ["sudo", "-n", "/opt/ops/bin/workrunner-agent"]
    assert json.loads(run.argv[-1][1]) == {"model": "m", "max_tokens": 1, "messages": []}, "the body on stdin"
    assert [r.custom_id for r in client.messages.batches.results("msgbatch_x")] == ["c0", "c1"]
    with pytest.raises(WA.api_error("HTTP 529").__class__) as raised:
        client.messages.batches.retrieve("msgbatch_x")
    assert raised.value.status_code == 529, "a retryable status, as the doorway reads it"


def test_the_firms_switch_at_sessions_plans_new_jobs_on_sessions_and_keeps_the_port_for_planned_ones(
    tmp_path: Path,
) -> None:
    ready = WA.WrapperClient(run=Wrapper({"--api-ready": (0, "")}))
    port, route = DM.for_workspace(tmp_path, ["facts"], client=ready, chron_route="sessions")
    assert isinstance(port, DM.DirectModel), "a job planned on direct calls before the switch keeps making them"
    assert route == {"direct": True, "plan": False, "batch": ["facts"]}
    assert DM.for_workspace(tmp_path, [], client=ready, chron_route="direct")[1]["plan"] is True


def test_a_workspace_whose_wrapper_has_no_direct_mode_keeps_agent_sessions(tmp_path: Path) -> None:
    """An image before this change answers ``--api-ready`` with its usage refusal: no port, sessions as before."""
    client = WA.WrapperClient(run=Wrapper({}))
    port, route = DM.for_workspace(tmp_path, ["vision", "facts"], client=client)
    assert port is None and route == {"direct": False, "plan": False, "batch": []}
    ready = WA.WrapperClient(run=Wrapper({"--api-ready": (0, "")}))
    port, route = DM.for_workspace(tmp_path, ["vision", "facts", "billing"], client=ready)
    assert isinstance(port, DM.DirectModel) and route == {
        "direct": True,
        "plan": True,
        "batch": ["facts", "transcribe"],
    }
