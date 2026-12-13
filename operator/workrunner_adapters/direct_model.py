"""The Model port on a client workspace: one direct model call per request, through the jobs runner's own doorway.

WHY (the Captain, 2026-12-11: "yes, chronology first, then drafting"). The chronology kind ran every single-file
step as a fresh agent session (``Ctx.work``): one measured job ran 1,817 sessions, each loading the agent program's
own context before it read a page. A step that reads one file and needs no tool is one model call with its brief
as a cached system prompt, as the seat's chronology makes it (runners/jobs/jobs/stages/saved_answers.py ``ask``).

ONE CALL PATH. The request is shaped, cached, retried, recorded and batched by the jobs runner's doorway
(runners/jobs/jobs/llm.py ``Doorway``): the same code the seat's chronology runs, never a second copy. Only its
transport differs: the client here is ``wrapper_api.WrapperClient``, which reaches the Messages API through the
root wrapper (ops-machine/bin/workrunner-agent ``--api``), because the driver never holds the client's key.

A REQUEST, as the kind sends it through ``Ctx.model`` (packs/law_ca/chronology/visit_runs.py ``Direct``):
``{"stage", "model", "effort", "max_tokens", "system", "messages"}``, each message's content a list of blocks:
``{"type": "text", "text", "cache"?: true}`` or ``{"type": "image", "kept": <kept ref>, "media_type"}``. An image
is read from the job's kept files here (workrunner/core/kept.py ``read_kept``, D26), so a page picture never
rides in the request the runner hashes and stores. ``cache: true`` marks the block for prompt caching (the chunk
a follow-up turn reads again); the system prompt is always marked (the doorway's rule).

A REPLY's content: ``{"text", "json", "stop_reason"}`` (``json`` read by saved_answers ``parse_json``, the seat's
own reader), or ``{"error"}`` when no answer came back after the doorway's own retries. Its cost is the call's
usage priced by the jobs runner's table (jobs/budget.py ``Pricing``), at the batch rate for a batched answer.

HALF-PRICE BATCH (the Captain, 2026-12-11: "We expect Anthropic to keep data for 29 days. That's fine.").
``call_many`` answers ``Ctx.model_batch``: the calls are grouped by stage, model, brief and limits, and each group
goes through the doorway's ``batch_call``, which batches only a stage the firm's ``levers.batch_stages`` names
(read from the seat's config the way the seat's own chronology reads it) and otherwise calls one by one. A batch
that has not ended within ``window_s`` is cancelled and its unanswered items are called directly, so a job is
never stuck on a batch.
"""

from __future__ import annotations

import base64
import hashlib
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.core import kept as kept_files
from workrunner.core.spend import parse_call_idem_key
from workrunner.ports.model import ModelReply

#: How long a batch may take before its unanswered items are called directly: most batches end within the hour.
BATCH_WINDOW_S = 3600.0
#: How often a batch in flight is looked at.
BATCH_POLL_S = 30.0
#: The workspace kind's stage names, as the seat's batch lever spells the same work (jobs/medchron/config.py
#: ``BATCHABLE_STAGES``): a page transcription is the seat's ``vision``; the gap turn is part of the fact reading;
#: the image reads (``images:<n>``) are the ``cite`` step's. Any other stage is its own name (the step's id).
LEVER_NAMES = {"transcribe": "vision", "gap": "facts", "images": "cite"}
#: The kind's names for the stages a firm's lever names (the route the kind reads, ``route``). The steps nobody
#: waits on, past transcription, facts and writing, are named as the step is: labels, revise (the measure's
#: repair is a revise run), measure, sort, cite.
KIND_NAMES = {"vision": "transcribe", "facts": "facts", "write": "write",
              **{s: s for s in ("labels", "revise", "measure", "sort", "cite")}}  # fmt: skip


#: The firm's route switch (the seat's ``levers.chron_route``, jobs/medchron/config.py): ``sessions`` plans every
#: new job on agent sessions, as before 2026-12-11; anything else (absent) plans on direct calls.
SESSIONS = "sessions"


def route(ready: bool, batch_stages: list[str], chron_route: str = "direct") -> dict[str, Any]:
    """The practice system's ``model_route`` read: whether direct calls can be made here (a job planned on them
    keeps making them), whether a NEW job is planned on them (the firm's ``chron_route``), and the kind's stages
    the firm batches."""
    batch = sorted({KIND_NAMES[s] for s in batch_stages if s in KIND_NAMES}) if ready else []
    return {"direct": ready, "plan": ready and chron_route != SESSIONS, "batch": batch}


#: A rough token count for a text block when reserving: a token is about four characters of English.
CHARS_PER_TOKEN = 3
#: What one page picture is reserved at, in input tokens (a full page at the API's largest size).
IMAGE_TOKENS = 1600


#: The price table the jobs runner reads (jobs/budget.py names the same file), in this checkout.
PRICING = Path(__file__).resolve().parents[1] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"


def for_workspace(state_dir: Path, batch_stages: list[str], client: Any = None, pricing: Path = PRICING,
                  chron_route: str = "direct") -> tuple[DirectModel | None, dict[str, Any]]:  # fmt: skip
    """The port and the route for one chronology's runner: a DirectModel when the wrapper can make direct calls
    here (a client workspace on an image with ``--api``) and the jobs runner is installed; else no port and agent
    sessions, as before. With the firm's ``chron_route`` at ``sessions`` the port is still made, so a job planned
    on direct calls before the switch keeps them; only new jobs are planned on sessions."""
    from workrunner_adapters.wrapper_api import WrapperClient

    use = client if client is not None else WrapperClient()
    if not use.ready():
        return None, route(False, [])
    try:
        port = DirectModel(client=use, state_dir=state_dir, pricing=pricing, batch_stages=frozenset(batch_stages))
    except (ImportError, OSError, ValueError):  # no jobs runner, or no price table: sessions, as before
        return None, route(False, [])
    return port, route(True, batch_stages, chron_route)


class DirectModel:
    """``price`` and ``call`` (and ``call_many``) for the runner's Model port, on the jobs runner's doorway."""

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
    ) -> None:
        from jobs.budget import Pricing  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.ledger import Ledger  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.llm import Doorway  # pyright: ignore[reportMissingImports] - the jobs runner

        self.state_dir = Path(state_dir)
        self.pricing = Pricing.load(pricing)
        self.client = client
        self.door = Doorway(
            ledger=Ledger(self.state_dir / "usage-ledger.jsonl"),
            batch_stages=frozenset(batch_stages),
            client=client,
            log=log,
            max_wait_s=window_s,
            poll_s=poll_s,
        )
        self.log = log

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
        job = parse_call_idem_key(idem_key)[0]
        try:
            result = self.door.call(
                _stage(request),
                model=str(request["model"]),
                system=str(request["system"]),
                messages=self._messages(job, request),
                max_tokens=int(request["max_tokens"]),
                effort=request.get("effort"),
                custom_id=_custom_id(idem_key),
            )
        except Exception as exc:  # noqa: BLE001 - a call that found no answer after the doorway's retries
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
        from jobs.llm import Item  # pyright: ignore[reportMissingImports] - the jobs runner

        first = members[0][2]
        stage = _stage(first)
        if len(members) == 1 or stage not in self.door.batch_stages:
            return {i: self.call(key, request) for i, key, request in members}
        by_id = {_custom_id(key): (i, key, request) for i, key, request in members}
        items = [Item(cid, self._messages(parse_call_idem_key(key)[0], req)) for cid, (_i, key, req) in by_id.items()]
        got: dict[int, ModelReply] = {}

        def on_result(item: Any, result: Any, error: str | None) -> None:
            i, _key, request = by_id[item.custom_id]
            got[i] = self._reply(request, result) if result is not None else _error(error)

        batch_dir = self._batch_dir(members[0][1])
        summary = self.door.batch_call(
            stage, items, on_result, model=str(first["model"]), max_tokens=int(first["max_tokens"]),
            batch_dir=batch_dir, system=str(first["system"]), effort=first.get("effort"),
        )  # fmt: skip
        if summary.timed_out:
            self._give_up(summary, batch_dir)
            for cid in summary.timed_out:
                i, key, request = by_id[cid]
                got[i] = self.call(key, request)  # past the window: answered directly, never left waiting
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
        job, generation, step = parse_call_idem_key(idem_key)
        return self.state_dir / "batches" / f"{job}-{generation}-{step}"

    def _messages(self, job: int, request: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {"role": m["role"], "content": [self._block(job, b) for b in m.get("content") or []]}
            for m in request.get("messages") or []
        ]

    def _block(self, job: int, block: dict[str, Any]) -> dict[str, Any]:
        if block.get("type") == "image":
            data = kept_files.read_kept(self.state_dir, job, dict(block["kept"]))
            source = {"type": "base64", "media_type": str(block["media_type"]), "data": base64.b64encode(data).decode()}
            return {"type": "image", "source": source}
        out: dict[str, Any] = {"type": "text", "text": str(block.get("text") or "")}
        if block.get("cache"):
            out["cache_control"] = {"type": "ephemeral"}
        return out

    def _reply(self, request: dict[str, Any], result: Any) -> ModelReply:
        from jobs.ledger import usage_dict  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.stages.saved_answers import parse_json  # pyright: ignore[reportMissingImports] - the jobs runner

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
