"""The workspace's Model port (direct_model.py) on the task runner's own doorway, and its client over the root
wrapper (wrapper_api.py): one call with its brief cached, a page picture read from the task's kept files, the cost
priced from the reply's usage, the firm's batch at half price with a window after which the rest is called
directly, and no direct call at all where the wrapper cannot make one.

The API is a stand-in throughout; every value is invented; no model is called.
"""

from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("tasks.llm", reason="the task runner's own venv")
pytest.importorskip("anthropic", reason="the task runner's own venv")

from document_deliverables.runs.ports.model import is_window_elapsed
from document_deliverables.support import direct_model as DM, wrapper_api as WA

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


def test_a_page_picture_is_read_from_the_tasks_kept_files_never_carried_in_the_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[int, str]] = []
    monkeypatch.setattr(DM.kept_files, "read_kept", lambda d, task, ref: seen.append((task, ref["sha256"])) or b"PNG")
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


def test_an_item_a_batch_refused_is_sent_again_only_under_a_new_try_of_its_call(tmp_path: Path) -> None:
    """Why a clearance gives a refused call a new idem key (workrunner spend ``set_aside_failed_calls``): under its
    old one the doorway reads the ended batch again, and its refusal with it."""
    api = Api()
    batches = api.messages.batches
    batches.results = lambda bid: [
        SimpleNamespace(custom_id=r["custom_id"], result=SimpleNamespace(type="errored"))
        for r in batches.made[int(bid.split("_")[1]) - 1]
    ]
    first = [(f"7:1:facts:facts:v00{n}:abcdef0123456789", _request()) for n in range(2)]
    refused = _port(tmp_path, api, frozenset({"facts"})).call_many(first)
    assert [(r.content, r.cost_micros) for r in refused] == [({"error": "errored"}, 0)] * 2
    sent = len(batches.made)  # the round and its one retry
    _port(tmp_path, api, frozenset({"facts"})).call_many(first)
    assert len(batches.made) == sent, "the same try: nothing is sent, the ended batches are read again"
    del batches.results  # the cause put right: a batch is answered now
    again = [(key.replace("abcdef", "fedcba"), request) for key, request in first]
    got = _port(tmp_path, api, frozenset({"facts"})).call_many(again)
    assert len(batches.made) == sent + 1 and all(r.content["json"]["rows"] for r in got)


def test_a_stage_the_firm_does_not_batch_is_called_one_by_one(tmp_path: Path) -> None:
    api = Api()
    pairs = [(f"7:1:labels:labels:{n}:abcdef0123456789", _request(stage="labels")) for n in range(2)]
    replies = _port(tmp_path, api, frozenset({"facts"})).call_many(pairs)
    assert len(api.live) == 2 and not api.messages.batches.made
    assert [r.usage["batch"] for r in replies] == [False, False]


def test_a_batch_past_its_window_is_cancelled_and_its_calls_handed_back_for_the_step_to_ask(tmp_path: Path) -> None:
    api = Api(ends=False)
    pairs = [(f"7:1:write:write:v00{n}.g1.write:abcdef0123456789", _request(stage="write")) for n in range(2)]
    replies = _port(tmp_path, api, frozenset({"write"}), window=0.0).call_many(pairs)
    assert api.messages.batches.cancelled == ["msgbatch_1"], "the batch is given up, not left to bill for more"
    assert not api.live and all(is_window_elapsed(r) for r in replies), "the step asks each, not the round"
    assert not list((tmp_path / "batches").iterdir()), "no later batch of the step resumes it"


class Clock:
    """A fake clock: the port's, the doorway's poll and its sleep all read and advance this one."""

    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    from tasks import llm  # pyright: ignore[reportMissingImports] - the task runner

    c = Clock()
    fake_time = SimpleNamespace(**{k: getattr(time, k) for k in dir(time) if not k.startswith("_")})
    fake_time.time = c
    monkeypatch.setattr(llm, "time", fake_time)

    def sleep(seconds: float) -> None:
        c.t += max(float(seconds), 1.0)  # one poll interval of fake time, no real wait

    monkeypatch.setattr(llm, "_stop_aware_sleep", sleep)
    return c


def _clocked(tmp: Path, api: Api, clock: Clock, batch: frozenset[str], deadline: float | None,
             said: list[float] | None = None) -> DM.DirectModel:  # fmt: skip
    return DM.DirectModel(client=api, state_dir=tmp, pricing=DM.PRICING, batch_stages=batch, poll_s=30.0,
                          log=lambda _m: None, deadline=deadline, clock=clock,
                          on_wait=None if said is None else (lambda w: said.append(clock.t)))  # fmt: skip


def test_a_batch_is_never_waited_on_past_the_sittings_pause_point(tmp_path: Path, clock: Clock) -> None:
    api = Api(ends=False)
    pairs = [(f"7:1:write:write:v00{n}.g1.write:abcdef0123456789", _request(stage="write")) for n in range(2)]
    port = _clocked(tmp_path, api, clock, frozenset({"write"}), deadline=clock.t + 1200.0)
    replies = port.call_many(pairs)
    assert port.door.max_wait_s == 1200.0, "the window cut to the time left"
    assert clock.t <= port.deadline + 30.0 + 1.0, "ended within one poll of the pause point"
    assert all(is_window_elapsed(r) for r in replies) and not api.live


def test_with_too_little_time_left_no_batch_is_submitted(tmp_path: Path, clock: Clock) -> None:
    api = Api()
    pairs = [(f"7:1:write:write:v00{n}.g1.write:abcdef0123456789", _request(stage="write")) for n in range(2)]
    replies = _clocked(tmp_path, api, clock, frozenset({"write"}), deadline=clock.t + 60.0).call_many(pairs)
    assert not api.messages.batches.made and not api.live
    assert all(is_window_elapsed(r) for r in replies)


def test_a_batch_being_waited_on_is_declared_at_its_start_and_every_beat(tmp_path: Path, clock: Clock) -> None:
    api, said = Api(ends=False), []
    pairs = [(f"7:1:write:write:v00{n}.g1.write:abcdef0123456789", _request(stage="write")) for n in range(2)]
    start = clock.t
    _clocked(tmp_path, api, clock, frozenset({"write"}), deadline=None, said=said).call_many(pairs)
    assert said[0] == start, "declared from the first second"
    gaps = [b - a for a, b in zip([start, *said], [*said, clock.t], strict=True)]
    assert max(gaps) <= DM.WAIT_BEAT_S + 30.0 + 1.0 and len(said) >= DM.BATCH_WINDOW_S // DM.WAIT_BEAT_S


# -- eight batched stages, each waiting a full window, trip no watcher -------------------------------------------

#: The kind's request stage of each batched step, in the task's order, and the step it runs in.
EIGHT = [("transcribe", "labels"), ("labels", "labels"), ("facts", "facts"), ("write", "write"),
         ("revise", "revise"), ("measure", "measure"), ("sort", "sort"), ("images", "cite")]  # fmt: skip
#: The pickup's next tick after a sitting ends, and a step's direct asks after a round handed back.
PICKUP_S, ASKED_S = 300.0, 60.0


def test_eight_stages_each_waiting_a_full_window_trip_no_watcher(tmp_path: Path, clock: Clock) -> None:
    """Every batch never ends, so each waits its whole window. Sittings run to their pause point and the next
    starts at the pickup's next tick. Watchers: the claim's wall (ops-coordinator-run WALL), each step's
    timeout_s (kind.toml), the hourly triage's job_stuck (work-health), and the pickup's no-progress rule
    (the same marker three sittings running)."""
    import tomllib

    from bin.lib import work_health as wh
    from document_deliverables.coordinator import seat_task
    from document_deliverables.support import sitting

    work_kinds = {"vision", "labels", "facts", "write", "revise", "measure", "sort", "cite"}
    kind = tomllib.loads((Path(DM.__file__).parents[2] / "packs/law_ca/kinds/medical_chronology/kind.toml").read_text())
    timeout = {s["id"]: int(s["timeout_s"]) for s in kind["step"]}
    notes: list[tuple[float, str]] = []  # (time, marker) of every progress note the seat would get
    walls: list[tuple[float, float]] = []  # (sitting start, sitting end)
    waited: dict[str, float] = {}
    cut: dict[str, bool] = {}
    ended_on: list[str] = []  # the marker each sitting ended on (its continue: line)
    todo, sittings = list(EIGHT), 0
    while todo:
        sittings += 1
        start = clock.t
        deadline = start + seat_task.WALL_S - sitting.PAUSE_BEFORE_S
        marker = f"m_{len(EIGHT) - len(todo)}"
        notes.append((clock.t, marker))

        def beat(w: float) -> None:
            notes.append((clock.t, sitting.as_marker(f"{marker}_batch_wait_{int(w // 60)}m")))

        port = DM.DirectModel(client=Api(ends=False), state_dir=tmp_path / f"s{sittings}", pricing=DM.PRICING,
                              batch_stages=frozenset(work_kinds), poll_s=30.0, log=lambda _m: None,
                              deadline=deadline, on_wait=beat, clock=clock)  # fmt: skip
        while todo:
            stage, step = todo[0]
            began = clock.t
            pairs = [(f"7:{sittings}:{step}:{stage}:{n}:abcdef0123456789", _request(stage=stage)) for n in range(3)]
            replies = port.call_many(pairs)
            assert all(is_window_elapsed(r) for r in replies)
            if clock.t == began:  # not submitted: too little time left, the step drains at its pause check
                break
            waited[stage] = clock.t - began
            cut[stage] = clock.t >= deadline  # a round cut at the pause point, not at its full window
            assert clock.t <= deadline + 31.0, "no round is waited on past the sitting's pause point"
            assert waited[stage] <= timeout[step], f"{step}'s own timeout_s"
            clock.t += ASKED_S  # the step asks the handed-back calls directly: they settle, the marker moves
            marker = f"m_{len(EIGHT) - len(todo) + 1}"
            notes.append((clock.t, marker))
            todo.pop(0)
        walls.append((start, clock.t))
        notes.append((clock.t, marker))  # the sitting's ending note (seat_chron_task run_chron)
        ended_on.append(marker)
        clock.t += PICKUP_S
    assert len(waited) == 8 and all(w >= DM.BATCH_WINDOW_S or cut[s] for s, w in waited.items()), waited
    assert sum(w >= DM.BATCH_WINDOW_S for w in waited.values()) >= 7 and sittings == 2, (waited, sittings)
    for begun, ended in walls:
        assert ended - begun < seat_task.WALL_S - 1800, "well inside the wall (held wall_clock)"
    # The hourly triage: the job's audit rows as the seat writes them (each new note a PROGRESS row), read at
    # every minute of the run; no job_stuck item, ever.
    task = "01JOBBATCHWAITAAAAAAAAAAAA"
    t0 = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    base = notes[0][0]

    def at(t: float) -> datetime:
        return t0 + timedelta(seconds=t - base)

    def row(action: str, t: float) -> tuple[float, dict[str, Any]]:
        return t, {"id": f"{action}-{len(notes)}-{t}", "ts": at(t).isoformat().replace("+00:00", "Z"),
                   "action_type": action, "skill_name": None,
                   "metadata": json.dumps({"job_id": task, "reason": "workrunner: taken"})}  # fmt: skip

    rows = [row("MEDCHRON_TASK_SUBMITTED", base - 60), row("MEDCHRON_TASK_RUNNING", base)]
    rows += [row("MEDCHRON_TASK_PROGRESS", t) for t, _m in notes[1:]]
    cfg = wh.load_config()
    checked = 0
    for minute in range(0, int((clock.t - base) // 60) + 1, 5):
        now = base + minute * 60
        seen = [r for t, r in rows if t <= now]
        stuck = [i for i in wh.task_items("a-seat", seen, cfg, at(now), revoked=set()) if i.kind == "job_stuck"]
        assert not stuck, (minute, stuck)
        checked += 1
    assert checked > 12 * 7, "seven hours and more of waiting, read every five minutes"
    # FALSIFIER: with the waits not declared (only the stage notes), the same reading finds the gaps. The
    # triage's limit is far above one window, so the check is on the largest silence against that limit.
    silences = [b - a for (a, _m), (b, _n) in zip(notes, notes[1:])]
    assert max(silences) <= DM.WAIT_BEAT_S + 31.0 + PICKUP_S, max(silences)
    assert max(silences) < cfg.work_kinds["medchron"].run_minutes * 60
    # The pickup's no-progress rule: no sitting ends on the marker the one before ended on.
    assert len(ended_on) == len(set(ended_on)), ended_on


def test_a_call_with_no_answer_after_the_doorways_retries_is_an_error_reply_not_a_crash(tmp_path: Path) -> None:
    def refuse(**_params: Any) -> Any:
        raise WA.api_error("HTTP 400")

    api = Api()
    api.messages.create = refuse
    reply = _port(tmp_path, api).call(IDEM, _request())
    assert reply.content == {"error": "APIStatusError"} and reply.cost_micros == 0


@pytest.mark.parametrize(
    ("why", "name"),
    [
        ("HTTP 400 invented", "APIStatusError"),
        ("HTTP 413 " + "x" * 900, "RequestTooLarge"),
        ("HTTP 422", "APIStatusError"),
    ],
)
def test_a_call_that_found_no_answer_says_why_in_the_runs_log(tmp_path: Path, why: str, name: str) -> None:
    def refuse(**_params: Any) -> Any:
        raise WA.api_error(why)

    api, said = Api(), []
    api.messages.create = refuse
    port = _port(tmp_path, api)
    port.log = said.append
    assert port.call(IDEM, _request()).content == {"error": name}
    assert len(said) == 1 and f"found no answer: {name}: " in said[0] and ("HTTP 4" in said[0] or "size" in said[0])
    assert len(said[0]) < 400


def test_the_apis_own_reason_reaches_the_runs_log(tmp_path: Path) -> None:
    def refuse(**_params: Any) -> Any:
        raise WA.api_error("HTTP 400 invalid_request_error: a side is over the limit")

    api, said = Api(), []
    api.messages.create = refuse
    port = _port(tmp_path, api)
    port.log = said.append
    port.call(IDEM, _request())
    assert "HTTP 400 invalid_request_error: a side is over the limit" in said[0]


class Wrapper:
    """``sudo -n walled-agent`` as the client runs it: what it answers each argv."""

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
    assert run.argv[-1][0][:3] == ["sudo", "-n", "/opt/ops/bin/walled-agent"]
    assert json.loads(run.argv[-1][1]) == {"model": "m", "max_tokens": 1, "messages": []}, "the body on stdin"
    assert [r.custom_id for r in client.messages.batches.results("msgbatch_x")] == ["c0", "c1"]
    with pytest.raises(WA.api_error("HTTP 529").__class__) as raised:
        client.messages.batches.retrieve("msgbatch_x")
    assert raised.value.status_code == 529, "a retryable status, as the doorway reads it"


def test_the_firms_switch_at_sessions_plans_new_tasks_on_sessions_and_keeps_the_port_for_planned_ones(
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
