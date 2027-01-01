"""The Model port on a client workspace: one direct model call per request, through the task runner's own doorway.

WHY (the Captain, 2026-12-11: "yes, chronology first, then drafting"). The chronology kind ran every single-file
step as a fresh agent session (``Ctx.work``): one measured task ran 1,817 sessions, each loading the agent program's
own context before it read a page. A step that reads one file and needs no tool is one model call with its brief
as a cached system prompt, as the seat's chronology makes it (runners/tasks/tasks/stages/saved_answers.py ``ask``).

ONE CALL PATH. The request is shaped, cached, retried, recorded and batched by the task runner's doorway
(runners/tasks/tasks/llm.py ``Doorway``): the same code the seat's chronology runs, never a second copy. Only its
transport differs: the client here is ``wrapper_api.WrapperClient``, which reaches the Messages API through the
root wrapper (ops-machine/bin/workrunner-agent ``--api``), because the driver never holds the client's key.

A REQUEST, as the kind sends it through ``Ctx.model`` (packs/law_ca/chronology/visit_runs.py ``Direct``):
``{"stage", "model", "effort", "max_tokens", "system", "messages"}``, each message's content a list of blocks:
``{"type": "text", "text", "cache"?: true}`` or ``{"type": "image", "kept": <kept ref>, "media_type"}``. An image
is read from the task's kept files here (document_deliverables/runs/core/kept.py ``read_kept``, D26), so a page picture never
rides in the request the runner hashes and stores. ``cache: true`` marks the block for prompt caching (the chunk
a follow-up turn reads again); the system prompt is always marked (the doorway's rule).

A REPLY's content: ``{"text", "json", "stop_reason"}`` (``json`` read by saved_answers ``parse_json``, the seat's
own reader), or ``{"error"}`` when no answer came back after the doorway's own retries. Its cost is the call's
usage priced by the task runner's table (tasks/budget.py ``Pricing``), at the batch rate for a batched answer.

HALF-PRICE BATCH (the Captain, 2026-12-11: "We expect Anthropic to keep data for 29 days. That's fine.").
``call_many`` answers ``Ctx.model_batch``: the calls are grouped by stage, model, brief and limits, and each group
goes through the doorway's ``batch_call``, which batches only a stage the firm's ``levers.batch_stages`` names
(read from the seat's config the way the seat's own chronology reads it) and otherwise calls one by one. A batch
that has not ended within its window is cancelled and its unanswered items are answered ``window_elapsed``: the
runner keeps nothing for them, and each step asks them directly as it reaches them, between its own pause checks.

A BATCH WAIT IS BOUNDED AND DECLARED (2026-12-13). The window is ``window_s`` or the time left before the sitting's
pause point (``deadline``, seat_chron_task: the claim's wall less sitting.PAUSE_BEFORE_S), whichever is shorter, so
no batch carries a sitting past its wall; with less than ``MIN_WINDOW_S`` left the round is not submitted and every
item is ``window_elapsed``. While a batch is waited on, ``on_wait`` is called at its start and every ``WAIT_BEAT_S``
(each poll looks), and the sitting writes it as a progress note, so the watchers that read a task's progress
(work-health ``job_stuck``) see a task waiting, never a silent one. ``clock`` is injectable: a test runs a full
window without sleeping.
"""

from __future__ import annotations

import base64
import hashlib
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import kept as kept_files
from document_deliverables.runs.core.spend import parse_call_idem_key
from document_deliverables.runs.ports.model import ModelReply, window_elapsed

#: The paid route (the direct model port the paid route calls through):
#: it runs a model on the key it is given and does not call paid_guard.refuse_on_client_key
#: (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True

#: How long a batch may take before its unanswered items are called directly: most batches end within the hour.
BATCH_WINDOW_S = 3600.0
#: How often a batch in flight is looked at.
BATCH_POLL_S = 30.0
#: A round is not submitted with less than this left before the sitting's pause point: it would not end in time.
MIN_WINDOW_S = 300.0
#: How often a batch being waited on is declared (``on_wait``): well inside every watcher's limit.
WAIT_BEAT_S = 600.0
#: The workspace kind's stage names, as the seat's batch lever spells the same work (tasks/medchron/config.py
#: ``BATCHABLE_STAGES``): a page transcription is the seat's ``vision``; the gap turn is part of the fact reading;
#: the image reads (``images:<n>``) are the ``cite`` step's. Any other stage is its own name (the step's id).
LEVER_NAMES = {"transcribe": "vision", "gap": "facts", "images": "cite"}
#: The kind's names for the stages a firm's lever names (the route the kind reads, ``route``). The steps nobody
#: waits on, past transcription, facts and writing, are named as the step is: labels, revise (the measure's
#: repair is a revise run), measure, sort, cite.
KIND_NAMES = {"vision": "transcribe", "facts": "facts", "write": "write",
              **{s: s for s in ("labels", "revise", "measure", "sort", "cite")}}  # fmt: skip


#: The firm's route switch (the seat's ``levers.chron_route``, tasks/medchron/config.py): ``sessions`` plans every
#: new task on agent sessions, as before 2026-12-11; anything else (absent) plans on direct calls.
SESSIONS = "sessions"


def route(ready: bool, batch_stages: list[str], chron_route: str = "direct") -> dict[str, Any]:
    """The practice system's ``model_route`` read: whether direct calls can be made here (a task planned on them
    keeps making them), whether a NEW task is planned on them (the firm's ``chron_route``), and the kind's stages
    the firm batches."""
    batch = sorted({KIND_NAMES[s] for s in batch_stages if s in KIND_NAMES}) if ready else []
    return {"direct": ready, "plan": ready and chron_route != SESSIONS, "batch": batch}


#: A rough token count for a text block when reserving: a token is about four characters of English.
CHARS_PER_TOKEN = 3
#: What one page picture is reserved at, in input tokens (a full page at the API's largest size).
IMAGE_TOKENS = 1600


#: The price table the task runner reads (tasks/budget.py names the same file), in this checkout.
PRICING = Path(__file__).resolve().parents[2] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"


def for_workspace(state_dir: Path, batch_stages: list[str], client: Any = None, pricing: Path = PRICING,
                  chron_route: str = "direct", deadline: float | None = None,
                  on_wait: Callable[[float], None] | None = None) -> tuple[DirectModel | None, dict[str, Any]]:  # fmt: skip
    """The port and the route for one chronology's runner: a DirectModel when the wrapper can make direct calls
    here (a client workspace on an image with ``--api``) and the task runner is installed; else no port and agent
    sessions, as before. With the firm's ``chron_route`` at ``sessions`` the port is still made, so a task planned
    on direct calls before the switch keeps them; only new tasks are planned on sessions. ``deadline`` (monotonic)
    and ``on_wait``: the sitting's pause point and its progress note (the module's docstring)."""
    from document_deliverables.support.wrapper_api import WrapperClient

    use = client if client is not None else WrapperClient()
    if not use.ready():
        return None, route(False, [])
    try:
        port = DirectModel(client=use, state_dir=state_dir, pricing=pricing, batch_stages=frozenset(batch_stages),
                           deadline=deadline, on_wait=on_wait)  # fmt: skip
    except (ImportError, OSError, ValueError):  # no task runner, or no price table: sessions, as before
        return None, route(False, [])
    return port, route(True, batch_stages, chron_route)


class DirectModel:
    """``price`` and ``call`` (and ``call_many``) for the runner's Model port, on the task runner's doorway."""

    def __init__(
        self,
        *,
        client: Any,
        state_dir: Path,
        pricing: Path,
        batch_stages: frozenset[str] = frozenset(),
        window_s: float = BATCH_WINDOW_S,
        poll_s: float = BATCH_POLL_S,
        log: Callable[[str], None] = print,
        deadline: float | None = None,
        on_wait: Callable[[float], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        from tasks.budget import Pricing  # pyright: ignore[reportMissingImports] - the task runner
        from tasks.ledger import Ledger  # pyright: ignore[reportMissingImports] - the task runner
        from tasks.llm import Doorway  # pyright: ignore[reportMissingImports] - the task runner

        self.state_dir = Path(state_dir)
        self.pricing = Pricing.load(pricing)
        self.client = client
        self.window_s, self.deadline, self.on_wait, self.clock = window_s, deadline, on_wait, clock
        #: When the batch being waited on was submitted, and when it was last declared; None between batches.
        self._waiting: tuple[float, float] | None = None
        self.door = Doorway(
            ledger=Ledger(self.state_dir / "usage-ledger.jsonl"),
            batch_stages=frozenset(batch_stages),
            client=_Watched(client, self._looked),
            log=log,
            max_wait_s=window_s,
            poll_s=poll_s,
        )
        self.log = log

    def window(self) -> float:
        """The longest the next batch may be waited on: its window, cut to the time left before ``deadline``."""
        if self.deadline is None:
            return self.window_s
        return min(self.window_s, self.deadline - self.clock())

    def _declare(self, waited: float) -> None:
        if self.on_wait is not None:
            self.on_wait(waited)

    def _looked(self) -> None:
        """Each look at a batch in flight: declared again once ``WAIT_BEAT_S`` has passed since the last."""
        if self._waiting is None:
            return
        started, last = self._waiting
        now = self.clock()
        if now - last >= WAIT_BEAT_S:
            self._waiting = (started, now)
            self._declare(now - started)

    # -- the port -------------------------------------------------------------------------------------------

    def price(self, request: dict[str, Any]) -> int:
        """The most the request can cost, in micros: every input token at the cache-write rate, every output
        token it may write."""
        rate = self.pricing.rate_for(str(request.get("model") or ""))
        chars = len(str(request.get("system") or ""))
        images = 0
        for m in request.get("messages") or []:
            for b in m.get("content") or []:
                if b.get("type") == "image":
                    images += 1
                else:
                    chars += len(str(b.get("text") or ""))
        tokens_in = chars // CHARS_PER_TOKEN + images * IMAGE_TOKENS
        cents = tokens_in * rate.input_per_million_cents * self.pricing.cache_write_multiplier
        cents += int(request.get("max_tokens") or 0) * rate.output_per_million_cents
        return int(cents / 100)  # cents per million tokens -> micros: x 1e6 / 1e6 / 100

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        task = parse_call_idem_key(idem_key)[0]
        try:
            result = self.door.call(
                _stage(request),
                model=str(request["model"]),
                system=str(request["system"]),
                messages=self._messages(task, request),
                max_tokens=int(request["max_tokens"]),
                effort=request.get("effort"),
                custom_id=_custom_id(idem_key),
            )
        except Exception as exc:  # noqa: BLE001 - a call that found no answer after the doorway's retries
            # Said in the run's own log: the reply keeps the error's name alone, and the step reads it as no answer.
            self.log(f"  call: {_stage(request)} found no answer: {type(exc).__name__}: {str(exc)[:300]}")
            return ModelReply(content={"error": type(exc).__name__}, cost_micros=0, usage={})
        return self._reply(request, result)

    def call_many(self, pairs: list[tuple[str, dict[str, Any]]]) -> list[ModelReply]:
        """Each pair's reply, in order: one batch per group of calls that share a stage, model, brief and limits
        (or one call at a time for a stage the firm does not batch)."""
        out: dict[int, ModelReply] = {}
        groups: dict[tuple[Any, ...], list[int]] = {}
        for i, (_key, request) in enumerate(pairs):
            shape = (_stage(request), request.get("model"), request.get("system"), request.get("max_tokens"),
                     request.get("effort"))  # fmt: skip
            groups.setdefault(shape, []).append(i)
        for members in groups.values():
            out |= self._group([(i, *pairs[i]) for i in members])
        return [out[i] for i in range(len(pairs))]

    # -- inside ---------------------------------------------------------------------------------------------

    def _group(self, members: list[tuple[int, str, dict[str, Any]]]) -> dict[int, ModelReply]:
        from tasks.llm import Item  # pyright: ignore[reportMissingImports] - the task runner

        first = members[0][2]
        stage = _stage(first)
        if len(members) == 1 or stage not in self.door.batch_stages:
            return {i: self.call(key, request) for i, key, request in members}
        window = self.window()
        if window < min(MIN_WINDOW_S, self.window_s):  # it would not end before the pause point: the step asks
            self.log(f"  batch: {len(members)} item(s) not batched, {max(window, 0):.0f}s left before the pause")
            return {i: window_elapsed() for i, _key, _request in members}
        self.door.max_wait_s = window
        by_id = {_custom_id(key): (i, key, request) for i, key, request in members}
        items = [Item(cid, self._messages(parse_call_idem_key(key)[0], req)) for cid, (_i, key, req) in by_id.items()]
        got: dict[int, ModelReply] = {}

        def on_result(item: Any, result: Any, error: str | None) -> None:
            i, _key, request = by_id[item.custom_id]
            got[i] = self._reply(request, result) if result is not None else _error(error)

        batch_dir = self._batch_dir(members[0][1])
        started = self.clock()
        self._waiting = (started, started)
        self._declare(0.0)  # waiting, declared from the first second
        try:
            summary = self.door.batch_call(
                stage, items, on_result, model=str(first["model"]), max_tokens=int(first["max_tokens"]),
                batch_dir=batch_dir, system=str(first["system"]), effort=first.get("effort"),
            )  # fmt: skip
        finally:
            self._waiting = None
        if summary.timed_out:
            self._give_up(summary, batch_dir)
            for cid in summary.timed_out:
                # Past the window: nothing kept; the step asks it directly, between its own pause checks.
                got[by_id[cid][0]] = window_elapsed()
        return got

    def _give_up(self, summary: Any, batch_dir: Path) -> None:
        """Cancel the batches past their window (what already finished in them is still billed, the rest is
        not) and forget them, so no later batch of this step resumes them."""
        for bid in summary.batch_ids:
            try:
                self.client.messages.batches.cancel(bid)
            except Exception as exc:  # noqa: BLE001 - a batch that cannot be cancelled ends on its own
                self.log(f"  batch: could not cancel {bid}: {type(exc).__name__}")
        shutil.rmtree(batch_dir, ignore_errors=True)

    def _batch_dir(self, idem_key: str) -> Path:
        task, generation, step = parse_call_idem_key(idem_key)
        return self.state_dir / "batches" / f"{task}-{generation}-{step}"

    def _messages(self, task: int, request: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {"role": m["role"], "content": [self._block(task, b) for b in m.get("content") or []]}
            for m in request.get("messages") or []
        ]

    def _block(self, task: int, block: dict[str, Any]) -> dict[str, Any]:
        if block.get("type") == "image":
            data = kept_files.read_kept(self.state_dir, task, dict(block["kept"]))
            source = {"type": "base64", "media_type": str(block["media_type"]), "data": base64.b64encode(data).decode()}
            return {"type": "image", "source": source}
        out: dict[str, Any] = {"type": "text", "text": str(block.get("text") or "")}
        if block.get("cache"):
            out["cache_control"] = {"type": "ephemeral"}
        return out

    def _reply(self, request: dict[str, Any], result: Any) -> ModelReply:
        from tasks.ledger import usage_dict  # pyright: ignore[reportMissingImports] - the task runner
        from tasks.stages.saved_answers import parse_json  # pyright: ignore[reportMissingImports] - the task runner

        usage = usage_dict(result.usage)
        row = {"model": request["model"], **usage, "batch": bool(getattr(result, "batch", False))}
        micros = int(round(self.pricing.price_row(row) * 1_000_000))
        content = {"text": result.text, "json": parse_json(result.text), "stop_reason": result.stop_reason}
        return ModelReply(content=content, cost_micros=micros, usage={**usage, "batch": row["batch"]})


def _stage(request: dict[str, Any]) -> str:
    """The stage name the doorway records and the firm's batch lever reads."""
    stage = str(request.get("stage") or "direct")
    return LEVER_NAMES.get(stage, stage)


def _custom_id(idem_key: str) -> str:
    """A batch item's id: the API allows letters, digits, ``_`` and ``-``, at most 64."""
    return "c" + hashlib.sha256(idem_key.encode()).hexdigest()[:40]


def _error(why: str | None) -> ModelReply:
    return ModelReply(content={"error": str(why or "failed")[:200]}, cost_micros=0, usage={})


class _Watched:
    """The client as the doorway holds it: every attribute the client's own, except that each look at a batch
    (``messages.batches.retrieve``, the doorway's poll) first tells ``looked``, so a wait is declared."""

    def __init__(self, client: Any, looked: Callable[[], None]) -> None:
        self._client, self._looked = client, looked

    def __getattr__(self, name: str) -> Any:
        if name == "messages":
            return _Watched(self._client.messages, self._looked)
        if name == "batches":
            return _Watched(self._client.batches, self._looked)
        if name == "retrieve":

            def retrieve(*a: Any, **k: Any) -> Any:
                self._looked()
                return self._client.retrieve(*a, **k)

            return retrieve
        return getattr(self._client, name)
