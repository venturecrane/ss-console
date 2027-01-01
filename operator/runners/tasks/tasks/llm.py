"""The one doorway every paid call in the runner walks through.

Ported from the frozen tree's `llm.py`, which exists because thirteen delivered
ledgers showed prompt caching on for zero of 5,785 calls, the Batch API never
used, and thinking billed as output on stages that transcribe a page: each
script talked to the SDK on its own, so no lever could be pulled in one place.
This module owns the request shape (effort, caching, thinking), the retry
policy, the batch lifecycle, and the ledger row; a stage decides WHAT to ask
and nothing else. The two paths that bypassed it in the frozen tree (the audit
image verdict, the scanned-page classifier) are plain `call` shapes here, and
the tests pin them.

The one rule of caching: a block unique to a single call is never cache-marked.
A write costs 1.25x and only a later call with the same prefix earns the 0.1x
read, so marking a per-call body (a chunk, a page image, a claim) is a pure
loss. The caller names the blocks that repeat (`cache_blocks`); the default
marks only the system prompt.

Two things changed from the frozen tree, both defects the 2026-08-29 review
named. A batch that is still processing when the wall-clock ceiling passes is
NOT resubmitted: its items come back as `timed_out`, its file stays claimed for
the next run, and the stage exits non-zero so the driver resumes it later. And
levers arrive as arguments from the firm config, never from the environment;
the audit stage refuses the Batch API no matter what the levers say.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import request_size
from .batch_files import batch_files as _batch_files, next_index as _next_index, split_requests as _split_requests
from .firm_levers import FirmLevers
from .deadline import NETWORK_RETRY_S, STALL_S, RetryClock, bounded_call, deadline_for, retrying_call
from .ledger import Ledger, count_pages
from .limits import LimitHold
from .request_size import DoorwayError, RequestTooLarge, is_size_refusal  # noqa: F401 - the doorway's errors, by their old home
from .stop_request import before_paid_call as _before_paid_call, sleep as _stop_aware_sleep

# Only rows a call site actually leaves to the table. Every other stage passes
# effort itself: every effort reading on 2026-08-27 failed its content bar
# (vision/billing low: 9-10 of 17 pages under 0.99 text similarity and a
# truncated date anchor; compose high: regression not whole), so a table row
# for them would be dead text that reads as policy.
#
# The Opus stages (compose, map-repair, summarize, scope) pass "high" rather
# than "" (the API default) because the default is not a constant across
# models: it is high on claude-opus-5 and MEDIUM on claude-opus-5-5. Sending
# high explicitly is byte-identical behaviour on opus-5 and keeps a tier move
# to 5.5 from silently thinking one level less. vision/billing (transcription
# tier, Sonnet) still ship at the default, which is high on every Sonnet.
EFFORT_DEFAULTS = {"audit": "medium", "repair": "medium", "merge": "low", "condense": "low"}
NEVER_BATCHED = {"audit"}  # the audit is the gate; it is never a batch job

_CACHE_MARK = {"type": "ephemeral"}


def model_for(cfg: FirmLevers, tier: str) -> str:
    """The model for a tier (transcription, mechanical, composition, audit,
    judgment), from the firm config's authored table."""
    tiers = cfg.get("models", "tiers") or {}
    if tier not in tiers:
        raise DoorwayError(f"models.tiers has no row for {tier!r}")
    return str(tiers[tier])


# ---- request shape -----------------------------------------------------------
def _mark(block: Any) -> tuple[Any, bool]:
    if not isinstance(block, dict) or block.get("type") not in ("text", "image"):
        return block, False
    b = dict(block)
    b["cache_control"] = dict(_CACHE_MARK)
    return b, True


def _unmarked(block: Any) -> Any:
    """A caller-marked block with its mark taken off (caching is off)."""
    if not isinstance(block, dict) or "cache_control" not in block:
        return block
    return {k: v for k, v in block.items() if k != "cache_control"}


def _validate_thinking(thinking: Any) -> dict[str, str] | None:
    if thinking is None:
        return None
    if not isinstance(thinking, dict):
        raise ValueError("thinking must be a dict or None")
    if thinking.get("type") == "disabled":
        raise ValueError("thinking disabled is never sent: lower effort instead")
    if "budget_tokens" in thinking:
        raise ValueError("budget_tokens is rejected by current models; use effort")
    if thinking.get("type") != "adaptive":
        raise ValueError(f"unsupported thinking config: {thinking}")
    return {"type": "adaptive"}


def build_params_marked(
    stage: str,
    *,
    model: str,
    messages: list[dict[str, Any]],
    max_tokens: int,
    system: Any = None,
    effort: str | dict[str, Any] | None = None,
    cache_blocks: tuple[str, ...] = ("system",),
    tools: Any = None,
    tool_choice: Any = None,
    thinking: Any = None,
    caching: bool = True,
) -> tuple[dict[str, Any], int]:
    """The kwargs for client.messages.create / .stream, and how many cache
    markers were placed. Never mutates its inputs."""
    cache_blocks = tuple(cache_blocks or ())
    markers = 0
    params: dict[str, Any] = {"model": model, "max_tokens": max_tokens}
    if system is not None:
        if "system" in cache_blocks and caching:
            if isinstance(system, str):
                params["system"] = [{"type": "text", "text": system, "cache_control": dict(_CACHE_MARK)}]
                markers += 1
            else:
                # A block the caller marked itself (a longer-lived cache, such
                # as a matter's papers shared by later passes) keeps its mark
                # and is counted; the last block is marked as always.
                blocks = list(system)
                markers += sum(1 for b in blocks if isinstance(b, dict) and b.get("cache_control"))
                if blocks and not (isinstance(blocks[-1], dict) and blocks[-1].get("cache_control")):
                    blocks[-1], ok = _mark(blocks[-1])
                    markers += int(ok)
                params["system"] = blocks
        elif isinstance(system, list) and not caching:
            params["system"] = [_unmarked(b) for b in system]
        else:
            params["system"] = system
    # only the LAST user message can carry user:<i> marks
    wanted = {int(cb.split(":", 1)[1]) for cb in cache_blocks if cb.startswith("user:")}
    out_msgs = list(messages)
    if wanted and caching:
        last_user = next((i for i in range(len(out_msgs) - 1, -1, -1) if out_msgs[i].get("role") == "user"), None)
        if last_user is not None:
            m = dict(out_msgs[last_user])
            content = m.get("content")
            content = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
            for i in sorted(wanted):
                if 0 <= i < len(content):
                    content[i], ok = _mark(content[i])
                    markers += int(ok)
            m["content"] = content
            out_msgs[last_user] = m
    params["messages"] = out_msgs
    e = effort if effort is not None else EFFORT_DEFAULTS.get(stage)
    if e:  # a dict is a whole output_config: effort plus a structured-output format
        params["output_config"] = dict(e) if isinstance(e, dict) else {"effort": e}
    t = _validate_thinking(thinking)
    if t is not None:
        params["thinking"] = t
    if tools is not None:
        params["tools"] = tools
    if tool_choice is not None:
        params["tool_choice"] = tool_choice
    return params, markers


def build_params(stage: str, **kw: Any) -> dict[str, Any]:
    return build_params_marked(stage, **kw)[0]


# ---- results -----------------------------------------------------------------
@dataclass
class Result:
    text: str
    message: Any
    stop_reason: str
    usage: Any
    batch: bool = False
    empty: bool = False


def _text_of(message: Any) -> str:
    parts = []
    for b in getattr(message, "content", None) or []:
        if getattr(b, "type", None) == "text":
            parts.append(getattr(b, "text", "") or "")
        elif isinstance(b, dict) and b.get("type") == "text":
            parts.append(b.get("text", "") or "")
    return "".join(parts)


def _input_chars(messages: list[dict[str, Any]]) -> int:
    n = 0
    for m in messages or []:
        c = m.get("content")
        if isinstance(c, str):
            n += len(c)
        else:
            n += sum(len(b.get("text", "") or "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
    return n


def make_result(message: Any, messages: list[dict[str, Any]], batch: bool = False) -> Result:
    text = _text_of(message)
    stop = getattr(message, "stop_reason", None) or ""
    # A reply stopped at the model's context window is cut off exactly as one
    # stopped at max_tokens; every stage tests only for "max_tokens" (review 11-22).
    if stop == "model_context_window_exceeded":
        stop = "max_tokens"
    empty = stop == "end_turn" and len(text.strip()) < 0.02 * _input_chars(messages)
    return Result(
        text=text, message=message, stop_reason=stop, usage=getattr(message, "usage", None), batch=batch, empty=empty
    )


class _ZeroUsage:
    input_tokens = 0
    output_tokens = 0
    cache_read_input_tokens = 0
    cache_creation_input_tokens = 0


# ---- batch items -------------------------------------------------------------
@dataclass
class Item:
    custom_id: str
    messages: list[dict[str, Any]]
    meta: dict[str, Any] = field(default_factory=dict)


def batch_chars(items: list[Item]) -> int:
    """Request characters across a batch's items: what the chars-based
    projection is priced from. Text blocks and plain string contents only;
    image blocks are counted by item, not by byte (the transcription rate is
    per page)."""
    total = 0
    for it in items:
        for m in it.messages:
            content = m.get("content")
            if isinstance(content, str):
                total += len(content)
            elif isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        total += len(str(block.get("text") or ""))
    return total


@dataclass
class BatchSummary:
    ok: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    timed_out: list[str] = field(default_factory=list)
    batch_ids: list[str] = field(default_factory=list)


# ---- the doorway -------------------------------------------------------------
def _api_said(result: Any) -> str:
    """Why the API refused one item of a batch, in its own words, for the log."""
    why = getattr(getattr(result, "error", None), "error", None)
    return f": {why.type}: {str(why.message)[:300]}" if why is not None else ""


@dataclass
class Doorway:
    """Levers come from the firm config, the ledger is the unit's, the client is
    injectable (tests never touch the network)."""

    ledger: Ledger
    caching: bool = True
    batch_stages: frozenset[str] = frozenset()
    poll_s: float = 30.0
    max_wait_s: float = 86400.0
    client: Any = None
    log: Callable[[str], None] = print
    #: Called with the stage name before every interactive call, BEFORE any
    #: money moves. The driver binds the cost limits here; raising from it is
    #: how a cap or a monthly budget stops a run inside a long stage instead
    #: of at the next stage boundary.
    before_request: Callable[[str], None] | None = None
    #: Called with (stage, item count, total request characters) before a BATCH
    #: is submitted. A batch is one commitment: nothing checks between its items
    #: and the whole thing is billed, so the limits get the batch's projected
    #: cost here rather than a per-call look they will never get. Without this
    #: a firm that opts into batching would silently lose the per-call bound.
    before_batch: Callable[[str, int, int], None] | None = None
    #: Wall-clock seconds an interactive call asking for N output tokens may
    #: take, and the no-content window for a stream (deadline.py). Fields so a
    #: test can shrink them; production uses the stated defaults.
    deadline: Callable[[int], float] = deadline_for
    stall_s: float | None = STALL_S
    #: Wall-clock seconds one call keeps retrying through connection errors,
    #: 429s and 5xx (deadline.RetryClock); the firm's `levers.network_retry_s`.
    retry_budget_s: float = NETWORK_RETRY_S
    #: The clock and the wait, injectable so a test can run a ten-minute retry
    #: budget in no time.
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    #: One line per call that ran out of network retries: what the driver
    #: reads to call a failed stage a network failure (driver._transient).
    gave_up: list[str] = field(default_factory=list)
    #: The exact input count for a request near its model's window, (params) ->
    #: tokens or None; None here counts through the client (request_size.py).
    #: Injectable so a rehearsal or a test measures without sending.
    count_tokens: Callable[[dict[str, Any]], int | None] | None = None

    @classmethod
    def from_config(
        cls,
        cfg: FirmLevers,
        ledger: Ledger,
        *,
        client: Any = None,
        log: Callable[[str], None] = print,
        before_request: Callable[[str], None] | None = None,
        before_batch: Callable[[str, int, int], None] | None = None,
    ) -> "Doorway":
        return cls(
            ledger=ledger,
            caching=bool(cfg.get("levers", "cache", True)),
            batch_stages=frozenset(cfg.batch_stages) - NEVER_BATCHED,
            retry_budget_s=max(NETWORK_RETRY_S, float(cfg.get("levers", "network_retry_s", NETWORK_RETRY_S))),
            client=client,
            log=log,
            before_request=before_request,
            before_batch=before_batch,
        )

    def _client(self, timeout: float | None) -> Any:
        if self.client is None:
            import anthropic

            self.client = anthropic.Anthropic(timeout=600.0, max_retries=0)
        if timeout is not None and hasattr(self.client, "with_options"):
            return self.client.with_options(timeout=timeout)
        return self.client

    def call(
        self,
        stage: str,
        *,
        model: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        system: Any = None,
        effort: str | dict[str, Any] | None = None,
        cache_blocks: tuple[str, ...] = ("system",),
        stream: bool = False,
        tools: Any = None,
        tool_choice: Any = None,
        thinking: Any = None,
        attempts: int = 3,
        backoff: float = 20.0,
        timeout: float | None = None,
        custom_id: str | None = None,
    ) -> Result:
        """One interactive call. Retries a connection error, 429 or 5xx with
        exponential backoff and jitter for `retry_budget_s` of wall clock, a
        blown deadline (or an unrecognised error) up to `attempts` times, and
        re-raises a 400, an auth failure or a refusal at once. Always writes a
        ledger row, so a paid call is never invisible.

        `timeout` is the SDK's, and bounds only the gap between two bytes (see
        deadline.py). Every attempt is ALSO held to `self.deadline(max_tokens)`
        of wall clock, and a stream to `self.stall_s` of no content; past its
        attempts the stage fails with the reason."""
        # SMD's task stop, then the cost limits, before any money moves.
        _before_paid_call(stage, self.before_request)
        params, markers = build_params_marked(
            stage,
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            system=system,
            effort=effort,
            cache_blocks=cache_blocks,
            tools=tools,
            tool_choice=tool_choice,
            thinking=thinking,
            caching=self.caching,
        )
        # Too large for the model: never sent (request_size.py). Under the limit: unchanged.
        params = request_size.fit(self, stage, params, custom_id=custom_id, pages=count_pages(messages))
        e = params.get("output_config", {}).get("effort")
        client = self._client(timeout)
        limit = self.deadline(params["max_tokens"])
        clock = RetryClock(attempts=attempts, backoff=backoff, budget_s=self.retry_budget_s)
        try:
            msg = retrying_call(
                lambda: bounded_call(client, params, stream=stream, deadline_s=limit, stall_s=self.stall_s),
                clock,
                stage=stage,
                log=self.log,
                now=self.clock,
                sleep=self.sleep,
                gave_up=self.gave_up,
            )
        except Exception as exc:
            request_size.refused(self, exc, stage, params, custom_id=custom_id, pages=count_pages(messages))
            raise
        self.ledger.record(
            stage,
            model,
            msg.usage,
            effort=e,
            cache=bool(markers),
            batch=False,
            pages=count_pages(messages),
            custom_id=custom_id,
        )
        return make_result(msg, params["messages"])

    # ---- batch -----------------------------------------------------------
    def batch_call(
        self,
        stage: str,
        items: list[Item],
        on_result: Callable[[Item, Result | None, str | None], None],
        *,
        model: str,
        max_tokens: int,
        batch_dir: Path,
        system: Any = None,
        effort: str | None = None,
        cache_blocks: tuple[str, ...] = ("system",),
        tools: Any = None,
        tool_choice: Any = None,
        thinking: Any = None,
    ) -> BatchSummary:
        """Every item through the Batch API when the levers name the stage,
        else serially through call(). on_result fires once per item that
        finished, in both modes; timed-out items fire nothing and are listed.

        The limits are checked in whichever place this mode can be stopped:
        per call in live mode (through ``call``), and once per batch with the
        batch's PROJECTED cost in batch mode, before the submission. A batch is
        one commitment, so the check has to precede it or it cannot bind."""
        summary = BatchSummary()
        if stage not in self.batch_stages:
            for it in items:
                try:
                    r = self.call(
                        stage,
                        model=model,
                        system=system,
                        messages=it.messages,
                        max_tokens=max_tokens,
                        effort=effort,
                        cache_blocks=cache_blocks,
                        tools=tools,
                        tool_choice=tool_choice,
                        thinking=thinking,
                        custom_id=it.custom_id,
                    )
                except LimitHold:
                    # A limit is not one item's failure: it stops the stage.
                    # Swallowing it here would turn the gate into a page of
                    # "failed" transcriptions and keep spending.
                    raise
                except Exception as exc:  # noqa: BLE001 - one item's failure is one result
                    summary.failed[it.custom_id] = str(exc)
                    on_result(it, None, str(exc))
                    continue
                summary.ok.append(it.custom_id)
                on_result(it, r, None)
            return summary
        if stage in NEVER_BATCHED:
            raise DoorwayError(f"{stage} is never a batch job")
        if self.before_batch is not None:
            self.before_batch(stage, len(items), batch_chars(items))
        by_id = {it.custom_id: it for it in items}
        shape: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "batch_dir": batch_dir, "system": system,
                                 "effort": effort, "cache_blocks": cache_blocks, "tools": tools,
                                 "tool_choice": tool_choice, "thinking": thinking}  # fmt: skip
        need = self._round(stage, items, by_id, summary, on_result, retry=False, **shape)
        if need:
            self.log(f"  batch: retrying {len(need)} item(s) once")
            if self.before_batch is not None:  # the retry is a second commitment: checked like the first
                self.before_batch(stage, len(need), batch_chars([by_id[c] for c in need]))
            again = self._round(stage, [by_id[c] for c in need], by_id, summary, on_result, retry=True, **shape)
            for cid, err in again.items():
                summary.failed[cid] = err
                on_result(by_id[cid], None, err)
        return summary

    def _fresh_item(
        self,
        stage: str,
        model: str,
        max_tokens: int,
        shape: dict[str, Any],
        it: Any,
        fresh: list[dict[str, Any]],
        seen: set[str],
        summary: Any,
        on_result: Any,
    ) -> tuple[Any, int]:
        """Build one batch item's request and add it to ``fresh``, unless it is too
        large for the model: then it is that item's failure, never submitted.
        Returns the request's effort and cache-marker count."""
        p, mk = build_params_marked(
            stage, model=model, messages=it.messages, max_tokens=max_tokens, caching=self.caching, **shape
        )
        effort = p.get("output_config", {}).get("effort")
        try:
            p = request_size.fit(self, stage, p, custom_id=it.custom_id, pages=count_pages(it.messages), batch=True)
        except RequestTooLarge as exc:
            seen.add(it.custom_id)
            summary.failed[it.custom_id] = str(exc)
            on_result(it, None, str(exc))
            return effort, mk
        fresh.append({"custom_id": it.custom_id, "params": p})
        return effort, mk

    def _round(
        self,
        stage: str,
        todo: list[Item],
        by_id: dict[str, Item],
        summary: BatchSummary,
        on_result: Callable,
        *,
        retry: bool,
        model: str,
        max_tokens: int,
        batch_dir: Path,
        **shape: Any,
    ) -> dict[str, str]:
        """Submit (or resume) batches for `todo`. Returns {custom_id: error}
        for items that need a retry; a timed-out batch's items go to
        summary.timed_out and are never resubmitted."""
        client = self._client(None)
        existing = _batch_files(batch_dir, stage)
        claimed: dict[str, str] = {}
        for fn, rec in existing.items():
            if fn.endswith("-retry.json") != retry:
                continue
            for cid in rec.get("custom_ids", []):
                claimed[cid] = rec["id"]
        ids = sorted(set(claimed.values()))
        for bid in ids:
            self.log(f"  batch: resuming {bid}")
        fresh: list[dict[str, Any]] = []
        e, markers = None, 0
        seen: set[str] = set()
        for it in todo:
            if it.custom_id in claimed:
                continue  # already submitted (its claim file may predate the size stop): it bills either way
            e, markers = self._fresh_item(stage, model, max_tokens, shape, it, fresh, seen, summary, on_result)
        n = _next_index(existing, stage)
        for group in _split_requests(fresh):
            path = batch_dir / f"batch-{stage}-{n}{'-retry' if retry else ''}.json"
            # A batch is one commitment: SMD's stop lands before it (the gate returns None).
            b = _before_paid_call(stage, None) or client.messages.batches.create(requests=group)
            batch_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "id": b.id,
                        "custom_ids": [r["custom_id"] for r in group],
                        "submitted_ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    }
                ),
                encoding="utf-8",
            )
            self.log(f"  batch: submitted {b.id} ({len(group)} requests)")
            ids.append(b.id)
            n += 1
        summary.batch_ids.extend(ids)
        timed_out = self._poll(client, ids)
        need: dict[str, str] = {}
        for bid in ids:
            if bid in timed_out:
                continue
            for res in client.messages.batches.results(bid):
                cid = res.custom_id
                it = by_id.get(cid)
                if it is None or cid in seen:
                    continue
                seen.add(cid)
                rtype = res.result.type
                if rtype == "succeeded":
                    msg = res.result.message
                    self.ledger.record(
                        stage,
                        model,
                        msg.usage,
                        effort=e,
                        cache=bool(markers),
                        batch=True,
                        pages=count_pages(it.messages),
                        custom_id=cid,
                    )
                    if getattr(msg, "stop_reason", None) == "refusal":
                        need[cid] = "refusal"
                        continue
                    summary.ok.append(cid)
                    on_result(it, make_result(msg, it.messages, batch=True), None)
                else:
                    self.ledger.record(
                        stage,
                        model,
                        _ZeroUsage(),
                        effort=e,
                        cache=bool(markers),
                        batch=True,
                        pages=count_pages(it.messages),
                        custom_id=cid,
                        error=rtype,
                    )
                    self.log(f"  batch: {cid} {rtype}{_api_said(res.result)}")
                    need[cid] = rtype
        for it in todo:
            if it.custom_id in seen or it.custom_id in need:
                continue
            # Its batch is still processing (or its result never came back).
            # The file stays claimed; the next run resumes the same id. It is
            # NOT resubmitted: the original batch bills whether we wait or not.
            summary.timed_out.append(it.custom_id)
        if summary.timed_out:
            self.log(f"  batch: {len(summary.timed_out)} item(s) still processing; resume later, not resubmitted")
        return need

    def _poll(self, client: Any, batch_ids: list[str]) -> set[str]:
        """Block until every id is 'ended'. Returns the set that timed out."""
        pending, batches = set(batch_ids), client.messages.batches
        t0 = time.time()
        while pending:
            pending -= {b for b in pending if getattr(batches.retrieve(b), "processing_status", None) == "ended"}
            if not pending:
                break
            if time.time() - t0 > self.max_wait_s:
                return pending
            self.log(f"  batch: {len(pending)} still processing")
            _stop_aware_sleep(self.poll_s)  # the batch ids are on disk: a stop re-attaches next attempt
        return set()
