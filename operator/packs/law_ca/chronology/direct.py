"""A run of the visit-facts method as ONE direct model call: its brief the cached system prompt, its input files in
the message, its answer the reply. $0 itself.

WHY (the Captain, 2026-12-11, approving the cost build). Every run of the method was a fresh agent session
(``Ctx.work``): one measured job ran 1,817 of them, each loading the agent program's own context before reading a
page. A run that reads its kept input files and writes one JSON file needs no tool: it is one call, as the seat's
chronology makes it (runners/tasks/tasks/stages/saved_answers.py ``ask``, the same briefs). The firm's form and the
composed chronology read folders and write Word files: they stay agent sessions.

THE ROUTE. A job records at planning (``pages``) whether its runs are direct calls (``calls``: ``direct``), when the
practice system says this workspace can make them (the read ``model_route``: a client workspace whose wrapper has
the direct mode, document_deliverables/support/direct_model.py). A job planned before this, or where no direct call can be
made (SMD's own Machine, on the subscription), runs agent sessions as before, run by run, so a settled run replays.

THE REQUEST (``request``): the brief as the system prompt, with ``NOTE`` saying how a file is given and how the
answer comes back; each kept input file as a text block under ``=== inputs/<name> ===``, a page picture as an
image block by its kept reference (the port reads its bytes). A follow-up turn (``follow_up``) asks a second task
of the same pages: the first reply and the new task are added after them, so the pages are a cached prefix and are
billed at the cache rate, not read again at full price. The model is the step's own (kind.toml ``model``).

THE BATCH. The route names the stages the firm batches (its ``levers.batch_stages``); for those, a step asks every
call of a round at once (``Ctx.model_batch``), at half price, and its own loop then replays each answer free
(``prefetch``). A stage is named as the step is (``labels``, ``revise``, ``measure``, ``sort``, ``cite``), or by the
seat's own name for the same work where it has one (transcription is ``vision``: document_deliverables/support/direct_model.py
maps the two). A stage the firm's setting does not name is asked call by call, as before. A call whose batch window
ran out (``window_elapsed``) is kept nowhere, so the step's loop asks it directly where it reaches it, between its
own pause checks; an item the batch answered with an error replays as a failed call (until help is cleared at the
step: then it is asked anew), and the loop treats it as it treats one (``:again``, or the step's own no-answer path). A batch never changes what a step does with an answer,
only what it pays.
"""

from __future__ import annotations

import json
from pathlib import PurePosixPath
from typing import Any

#: The job's route, as ``pages`` records it.
DIRECT, SESSIONS = "direct", "sessions"
#: A page picture's media type by its kept name's suffix; any other input cannot go in a direct call.
MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
#: The kept inputs a direct call carries as text, by their name's suffix.
TEXTS = (".txt", ".json", ".md")
#: As the seat's chronology asks (saved_answers ``EFFORT``, ``MAX_TOKENS``, ``RETRY_MAX_TOKENS``): an answer cut
#: off at its cap is asked once more with the larger one.
EFFORT = "high"
MAX_TOKENS, RETRY_MAX_TOKENS = 16_000, 32_000
#: Where a brief names the run's out folder (document_deliverables/support/worker_cli.py ``OUT_DIR``).
OUT_DIR = "{out_dir}"
NOTE = (
    "\n\nHOW THIS REQUEST IS MADE. You have no tools and no folders here. Every file the task above names under "
    "inputs/ is given in full in the message, each after a line `=== inputs/<name> ===` (a page picture is shown "
    "right after its line). Where the task says to write OUT/{answer}, write no file: reply with exactly that "
    "file's JSON and nothing else, with no fence and no words before or after it.\n"
)


def route(ctx: Any) -> dict[str, Any]:
    """What this workspace can do: ``{"direct": bool, "batch": [stage, ...]}``. No answer (an older adapter, a
    stand-in runner) is agent sessions."""
    try:
        got = ctx.read("model_route", {})
    except Exception:  # noqa: BLE001 - a runner with no such read makes agent sessions, as before
        return {"direct": False, "plan": False, "batch": []}
    if not isinstance(got, dict):
        return {"direct": False, "plan": False, "batch": []}
    can = got.get("direct") is True
    plan = can and got.get("plan", True) is True  # the firm's switch (levers.chron_route); absent means direct
    return {"direct": can, "plan": plan, "batch": [str(s) for s in got.get("batch") or []]}


def planned(ctx: Any) -> str:
    """The route a NEW job is planned on: direct calls where the workspace can make them and the firm's switch
    (the seat's ``levers.chron_route``) does not say ``sessions``. A job keeps the route it was planned on."""
    return DIRECT if route(ctx)["plan"] else SESSIONS


def system(brief: str, answer: str) -> str:
    return brief.replace(OUT_DIR, "OUT") + NOTE.format(answer=answer)


def stage(key: str) -> str:
    """The stage a run's key names (``facts:<vid>:0.1`` is ``facts``)."""
    return key.split(":", 1)[0]


#: The stage whose batch setting a run follows, where it is not its key's own: the gap turn is part of the fact
#: reading, and the image reads (``images:<n>``) are the ``cite`` step's.
LEVER = {"gap": "facts", "images": "cite"}


def lever(key: str) -> str:
    """The stage name the firm's batch setting (the route's ``batch``) uses for a run's key."""
    return LEVER.get(stage(key), stage(key))


def prefetch(ctx: Any, asks: list[tuple[str, dict[str, Any] | None]], batch: frozenset[str] | set[str]) -> None:
    """Ask a round's direct calls at once where the firm batches their stage (``batch``, the route's): each later
    call with the same key and request replays its answer free. A run that cannot be one call (``None``), or of a
    stage the firm does not batch, is asked as the step reaches it; a round of one is not batched."""
    todo = [(k, q) for k, q in asks if q is not None and lever(k) in batch]
    if len(todo) > 1:
        ctx.model_batch(todo)


def request(ctx: Any, key: str, brief: str, reads: list[Any], answer: str, texts: dict[str, str] | None = None,
            cache_inputs: bool = False) -> dict[str, Any] | None:  # fmt: skip
    """The direct call a run is, or None when one of its inputs cannot go in one (a folder, a file that is
    neither a kept text nor a page picture): that run stays an agent session. ``texts``: kept texts already in
    hand, by sha256 (any other kept text is read back)."""
    blocks: list[dict[str, Any]] = []
    held = texts if texts is not None else {}
    for r in reads:
        sha = r.get("sha256") if isinstance(r, dict) else None
        name = str(r.get("name") or "") if isinstance(r, dict) else ""
        suffix = PurePosixPath(name).suffix.lower()
        if sha and sha not in held and suffix in TEXTS:
            held[sha] = ctx.kept({"name": name, "sha256": sha, "size": r.get("size")}).decode("utf-8")
        if sha in held:
            blocks.append({"type": "text", "text": f"=== inputs/{name} ===\n{held[sha]}"})
        elif sha and suffix in MEDIA:
            blocks.append({"type": "text", "text": f"=== inputs/{name} ==="})
            ref = {"name": name, "sha256": sha, "size": r.get("size")}
            blocks.append({"type": "image", "kept": ref, "media_type": MEDIA[PurePosixPath(name).suffix.lower()]})
        else:
            return None
    if not blocks:
        return None
    if cache_inputs:
        blocks[-1] = {**blocks[-1], "cache": True}
    return {
        "stage": stage(key),
        "effort": EFFORT,
        "max_tokens": MAX_TOKENS,
        "system": system(brief, answer),
        "messages": [{"role": "user", "content": blocks}],
    }


def follow_up(first: dict[str, Any], said: str, task: str) -> dict[str, Any]:
    """A second task on the same inputs: the first request, its reply, then ``task``."""
    turns = [*first["messages"], {"role": "assistant", "content": [{"type": "text", "text": said}]},
             {"role": "user", "content": [{"type": "text", "text": task}]}]  # fmt: skip
    return {**first, "messages": turns}


def on(ctx: Any, planned: dict[str, Any]) -> bool:
    """Whether a step of a job planned as ``planned`` makes direct calls."""
    return planned.get("calls") == DIRECT and route(ctx)["direct"]


def work(ctx: Any, key: str, brief: str, *, reads: list[Any], answer: str, timeout_s: int,
         max_cost_micros: int | None, direct: bool, cache_inputs: bool = False) -> dict[str, Any]:  # fmt: skip
    """``Ctx.work``'s reply, from one direct call when ``direct`` and its inputs allow, else from the agent session
    itself: the answer kept as the file ``answer``, so the step reads it as a session's (``common.json_out``). An
    answer cut off at its token cap is asked once more with the larger cap (``<key>:long``); no answer is the
    session's ``no_output``, with ``no_reply`` when the model itself never answered. ``cache_inputs``: the inputs are a cached prefix too, for a step that asks several
    calls of the same brief on the same inputs (the negotiation watch's reads), each after the first billed
    at the cache rate."""
    asked = request(ctx, key, brief, reads, answer, cache_inputs=cache_inputs) if direct else None
    if asked is None:
        return dict(ctx.work(key, brief, reads=reads, timeout_s=timeout_s, max_cost_micros=max_cost_micros))
    reply = ctx.model(key, asked)
    spent = max(int(reply.cost_micros), 0)
    data, cut = answer_of(reply.content)
    if data is None and cut:
        reply = ctx.model(f"{key}:long", {**asked, "max_tokens": RETRY_MAX_TOKENS})
        spent += max(int(reply.cost_micros), 0)
        data, _cut = answer_of(reply.content)
    if data is None:
        silent = isinstance(reply.content, dict) and bool(reply.content.get("error"))
        said = {"no_reply": True} if silent else {}
        return {"ok": False, "error_code": "no_output", "files": [], "usage_micros": spent, **said}
    kept = dict(ctx.keep(answer, json.dumps(data, ensure_ascii=False).encode("utf-8")))
    ref = {"name": answer, "sha256": kept["sha256"], "size": kept["size"]}
    return {"ok": True, "files": [ref], "usage_micros": spent}


def answer_of(content: Any) -> tuple[Any, bool]:
    """(the reply's JSON or None, whether it was cut off at its token cap)."""
    if not isinstance(content, dict) or content.get("error"):
        return None, False
    return content.get("json"), content.get("stop_reason") == "max_tokens"
