"""The stub worker: a dry sitting (dry_sitting.py ``--worker stub``, its default) that runs every code step, every
check, the hold before filing and the dry filing with NO paid call of any kind.

A sitting reaches a model three ways, and the stub answers all three:

1. AN AGENT SESSION (``Ctx.work``, the worker port: worker_cli ``walled`` or ``CliWorker``): ``StubWorker``.
2. A DIRECT MODEL CALL (``Ctx.model``, the model port: the chronology's direct port, direct_model
   ``for_workspace``, or a runner's stand-in): ``StubModel.call``.
3. A BATCH ROUND (``Ctx.model_batch``, the chronology's batched stages, #4561): ``StubModel.call_many``, the
   port the round goes to; the route still names the firm's batched stages, so the kind plans its round as on
   the seat.

EACH ANSWER, in order:

* SAVED: the answer the job's own past run recorded for the same call (its home's ``state/**/state.db``
  calls and their kept files: ``--answers-from <job home>``, default ``~/workrunner/<job>`` when it exists),
  the old run of the same request hash first (``served_exact``), else the newest of the call's key
  (``served_changed``: today's code asks it in other words);
* else MINIMAL: a reply of the valid shape that says nothing (a session that left no file, a model reply with
  no text), counted ``stubbed`` by stage. The step's own checks accept or reject it on their own, so a
  sitting shows which steps hold without an answer: never a made-up document.

A BATCH WINDOW THAT RUNS OUT (``--batch-window-elapsed all|<stage,...>``, ``Answers.elapsed_for``): the round's
items of the stages named (the firm's names: vision, facts, write, labels, revise, measure, sort, cite; ``all``
for every one) are answered ``window_elapsed``, as the live port answers a batch past its window. The runner keeps
nothing for them and each step then asks them directly, so a $0 rehearsal shows the fallback-to-direct path;
counted ``window_elapsed_by_stage``.

``strict`` (the readiness sweep's replay) refuses a call with no saved answer instead (``Unreplayable``,
chron_replay.py): the step fails and no reply is made up. It also refuses a WORK RUN whose saved answer was to a
request asked another way today (its reads, model or brief): ``saved_answer_stale:<step>``, an input failure of
the replay, never the job's. A work run saved before #4600 named its step's model is the same ask when naming
``UNNAMED_RAN_ON`` is its only difference (``same_ask``): served exact, counted ``model_named_since_saved_by_step``.
A run (work run or direct call) whose only difference is its model moved to that model's successor
(replay_models.toml ``[successors]``, ``across_successor``) is served exact too, counted
``served_across_model_successor_by_step``.
A changed model call is still served, counted ``served_changed``, and a replay
with any reads ``reached_filing_with_stale_answers``, never a pass.

``fallback`` (the readiness sweep's replay, ``--fallback-answers``, stub only): a call with no saved answer is
given the port's generic well-formed reply instead (a session that left no file, a model reply with no text:
a step declares no other shape, workrunner/core/declaration.py ``StepDecl``), counted ``fallback_by_stage``, so
a step new since the request is exercised and its own checks judge it. Made only inside ``stub_paths``
(``assert_stub``): never on a real worker. A replay that used one is never a quality pass (readiness_sweep).

THE PAID PATHS ARE SHUT for the length of a stub sitting (``stub_paths``): the walled agent and the
subscription agent raise ``PaidPathRefused``; the root wrapper's client (wrapper_api ``WrapperClient``) is never
ready; the direct port is the stub; every runner's model port (``standin_ports``) is the stub. A path left open
would be a paid call, so a call that reaches one fails the sitting instead.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import sys
import time
import tomllib
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from workrunner.core import hashing, kept
from workrunner.core.work import WORK_RUN
from workrunner.ports.model import ModelReply, window_elapsed
from workrunner.ports.worker import WorkerReply
from workrunner_adapters.chron_replay import Unreplayable, _parts


class PaidPathRefused(RuntimeError):
    """A stub sitting reached a path that would call a paid model: it fails, and nothing is called."""


class FallbackRefused(RuntimeError):
    """A fallback answer asked for outside a stub sitting (every paid path shut): never made."""


#: How many ``stub_paths`` blocks are open in this process: a fallback answer is made only inside one.
_SHUT = [0]


def assert_stub() -> None:
    """Refuse unless every paid path is shut (``stub_paths``): a fallback answer exists only on the stub."""
    if _SHUT[0] <= 0:
        raise FallbackRefused("a fallback answer is made only in a stub sitting")


def state_dbs(home: Path) -> list[Path]:
    """Every runner state a job home keeps (a document job's ``state/state.db``, a chronology's per client)."""
    root = home / "state"
    return sorted(p for p in root.rglob("state.db") if "work" not in p.relative_to(root).parts) if root.is_dir() else []


def elapsed_stages(given: str | None) -> frozenset[str] | None:
    """``--batch-window-elapsed`` read: ``all`` or the firm's batchable stage names; a name it does not know is
    refused, so a typo never rehearses nothing."""
    from workrunner_adapters.direct_model import KIND_NAMES

    if not given:
        return None
    named = frozenset(s.strip() for s in given.split(",") if s.strip())
    unknown = sorted(named - {"all", *KIND_NAMES})
    if unknown or not named:
        raise ValueError(f"--batch-window-elapsed: not a batchable stage {unknown}; all, or of {sorted(KIND_NAMES)}")
    return named


_RUNS = "SELECT job_id, request_hash, reply_json, {} FROM calls WHERE call_key = ? AND reply_json IS NOT NULL ORDER BY id DESC"
KEPT_ASKED, NONE_ASKED = _RUNS.format("request_json"), _RUNS.format("NULL")


class Answers:
    """The old run's settled calls (none when no job home is given), read only, by call key; and what was
    served, stubbed or refused, by stage (a call key's first part, never its rest, which may name a file)."""

    def __init__(
        self, home: Path | None, *, strict: bool = False, batch_window_elapsed: str | None = None,
        fallback: bool = False,
    ) -> None:  # fmt: skip
        self.dbs = state_dbs(home) if home is not None else []
        self.strict = strict
        #: A call with no saved answer given the port's generic reply, counted, never refused (see the module).
        self.fallback = fallback
        self.fallbacks: Counter[str] = Counter()
        #: Each fallback served: (when, wall clock as the runner's own; the step that asked, from the runner's idem
        #: key ``<job>:<gen>:<step>:<call key>:<hash>``). A failure is a fallback wall only on a step fed by one.
        self.fallback_marks: list[tuple[float, str]] = []
        self.counts: Counter[str] = Counter()
        self.missing: Counter[str] = Counter()
        #: The stages whose batch rounds run out of window (``elapsed_for``): None, ``{"all"}`` or firm names.
        self.window_out = elapsed_stages(batch_window_elapsed)
        self.elapsed: Counter[str] = Counter()
        #: Work runs served exactly from a run saved before its step's model was named (``same_ask``), by step.
        self.model_named: Counter[str] = Counter()
        self.successor: Counter[str] = Counter()  # served across a model successor (``across_successor``), by step

    def elapsed_for(self, request: dict[str, Any]) -> bool:
        """Whether this batch item's window runs out: its stage, as the firm's batch setting names it, is named."""
        from workrunner_adapters.direct_model import _stage

        if self.window_out is None:
            return False
        stage = _stage(request)
        if "all" in self.window_out or stage in self.window_out:
            self.elapsed[stage] += 1
            return True
        return False

    def runs(self, key: str, *, work: bool) -> list[tuple[Path, int, str, dict[str, Any], Any]]:
        """(state dir, old job id, request hash, reply wire, request as saved or None) of each settled old run of
        ``key``, newest first."""
        out = []
        for db in self.dbs:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(calls)")}
                # A state from before the runner kept requests is read without them.
                rows = conn.execute(KEPT_ASKED if "request_json" in cols else NONE_ASKED, (key,)).fetchall()
            finally:
                conn.close()
            for job_id, request_hash, reply, request in rows:
                wire = json.loads(reply)
                if bool((wire.get("usage") or {}).get(WORK_RUN)) == work:
                    out.append((db.parent, int(job_id), str(request_hash), wire, _loaded(request)))
        return out

    def pick(self, idem_key: str, *, work: bool, model: str | None = None) -> tuple[Path, int, dict[str, Any]] | None:
        """The saved answer to this call, or None (a minimal reply follows); strict: raise instead. ``model``: the
        model today's work run is asked on (its task's), so a run saved before #4600 named it can be matched."""
        key, prefix = _parts(idem_key)
        found = self.runs(key, work=work)
        exact = [r for r in found if r[2].startswith(prefix)]
        if found and not exact and work:
            exact = [r for r in found if same_ask(r[4], prefix, model)]
            if exact:
                parts = idem_key.split(":")
                self.model_named[parts[2] if len(parts) > 4 else "?"] += 1
        if found and not exact:
            exact = [r for r in found if across_successor(r[4], prefix, model if work else None)]
            if exact:
                parts = idem_key.split(":")
                self.successor[parts[2] if len(parts) > 4 else "?"] += 1
        if found and not exact and work and self.strict:
            # A work run asked another way today (its reads, model or brief): the old run's files answer another
            # to-do list (a demand's 16 old files against today's 16 ids, 4 matching, 2026-12-13). Never served.
            step = idem_key.split(":")[2] if len(idem_key.split(":")) > 4 else "?"
            self.counts[f"{STALE}:{step}"] += 1
            raise Unreplayable(f"{STALE}:{step}")
        if exact or found:
            self.counts["served_exact" if exact else "served_changed"] += 1
            state, job_id, _hash, wire, _asked = (exact or found)[0]
            return state, job_id, wire
        stage = key.split(":")[0] or "?"
        if self.fallback:
            assert_stub()
            self.fallbacks[stage] += 1
            parts = idem_key.split(":")
            self.fallback_marks.append((time.time(), parts[2] if len(parts) > 4 else ""))
            self.counts["fallback"] += 1
            return None  # the port's generic reply of the valid shape, marked by its count
        self.missing[stage] += 1
        if self.strict:
            self.counts["no_saved_answer"] += 1
            raise Unreplayable(f"unreplayable: no saved answer for a {stage!r} call")
        self.counts["stubbed"] += 1
        return None

    def made_model_calls(self) -> bool:
        """Whether the old run made model calls of its own (a chronology planned on direct calls)."""
        for db in self.dbs:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                for (reply,) in conn.execute("SELECT reply_json FROM calls WHERE reply_json IS NOT NULL"):
                    if not (json.loads(reply).get("usage") or {}).get(WORK_RUN):
                        return True
            finally:
                conn.close()
        return False

    def report(self) -> dict[str, Any]:
        out = {"answers_held": len(self.dbs), **dict(self.counts), "unanswered_by_stage": dict(self.missing)}
        out |= {"fallback_by_stage": dict(self.fallbacks)} if self.fallback else {}
        out |= {"model_named_since_saved_by_step": dict(self.model_named)} if self.model_named else {}
        out |= {"served_across_model_successor_by_step": dict(self.successor)} if self.successor else {}
        return out | ({"window_elapsed_by_stage": dict(self.elapsed)} if self.window_out is not None else {})


#: A replay's work run whose saved answer was to a request asked another way: refused (``Answers.pick``).
STALE = "saved_answer_stale"

#: The model a work run that named none ran on until #4600 (2026-12-13) named every paid step's: the agent
#: program's own default (replay_models.toml, "the tier it ran on by default. No step changes tier."). Since then
#: a run asked without a model carries its step's in the request it is hashed by (core/work.py ``ctx_work``), so
#: every work run saved before then hashed apart from the same run asked today.
_REPLAY_MODELS = tomllib.loads((Path(__file__).parent / "replay_models.toml").read_text("utf-8"))
UNNAMED_RAN_ON = str(_REPLAY_MODELS["unnamed_ran_on"])
#: A saved run's model -> the model its steps moved to (replay_models.toml ``[successors]``).
SUCCESSORS: dict[str, str] = {str(k): str(v) for k, v in (_REPLAY_MODELS.get("successors") or {}).items()}


def _loaded(request: Any) -> Any:
    try:
        return json.loads(request) if isinstance(request, str) else None
    except ValueError:
        return None


def same_ask(saved: Any, prefix: str, model: str | None) -> bool:
    """Whether a saved work run that named no model is today's run asked on ``UNNAMED_RAN_ON``: with that model
    named, its saved request hashes to today's exactly (brief, reads, timeout, ceiling all as saved). A step moved
    to another model, or any other difference, is still another ask."""
    if model != UNNAMED_RAN_ON or not isinstance(saved, dict) or "model" in saved or not prefix:
        return False
    return hashing.request_hash({**saved, "model": model}).startswith(prefix)


def across_successor(saved: Any, prefix: str, model: str | None) -> bool:
    """Whether a saved request is today's ask with only its model moved to that model's successor (``SUCCESSORS``):
    a saved run that named a model, swapped for its successor, hashes to today's exactly; a work run that named
    none is matched when today's ``model`` is the successor of ``UNNAMED_RAN_ON``. Any other difference, or a pair
    not listed, is still another ask."""
    if not isinstance(saved, dict) or not prefix:
        return False
    if "model" in saved:
        to = SUCCESSORS.get(str(saved["model"]))
    else:
        to = SUCCESSORS.get(UNNAMED_RAN_ON)
        if model is None or model != to:
            return False
    return to is not None and hashing.request_hash({**saved, "model": to}).startswith(prefix)


class StubWorker:
    """The Worker port of a stub sitting: each agent session served its saved files and result, else a run that
    left no file; never billed (``metered = False``: the runner reserves and settles nothing)."""

    metered = False

    def __init__(self, answers: Answers) -> None:
        self.answers = answers

    def run(self, idem_key: str, task: dict[str, Any]) -> WorkerReply:
        picked = self.answers.pick(idem_key, work=True, model=task.get("model"))
        if picked is None:
            return WorkerReply(True, [], {}, 0, None)
        state, job_id, wire = picked
        content = wire.get("content") or {}
        out, files = Path(task["out_dir"]), []
        for ref in content.get("files") or []:
            data = kept.read_kept(state, job_id, ref)
            target = out / str(ref["name"])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            files.append({"name": str(ref["name"]), "sha256": ref["sha256"], "size": len(data)})
        got = content.get("result")
        result: dict[str, Any] = dict(got) if isinstance(got, dict) else {}
        return WorkerReply(bool(content.get("ok")), files, result, 0, content.get("error_code"))


#: A model reply that says nothing, in the direct port's shape (direct_model ``DirectModel``).
EMPTY_REPLY = {"text": "", "json": None, "stop_reason": "end_turn"}


class StubModel:
    """The Model port of a stub sitting: each direct call, and each call of a batch round, served its saved
    reply, else an empty one; priced and billed at nothing."""

    def __init__(self, answers: Answers) -> None:
        self.answers = answers

    def price(self, request: dict[str, Any]) -> int:
        return 0

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        picked = self.answers.pick(idem_key, work=False)
        content = picked[2].get("content") if picked is not None else dict(EMPTY_REPLY)
        return ModelReply(content=content, cost_micros=0, usage={"stub": 1})

    def call_many(self, pairs: list[tuple[str, dict[str, Any]]]) -> list[ModelReply]:
        """Each item's saved reply, or ``window_elapsed`` for a stage whose window this sitting runs out: the
        runner keeps nothing for it and the step asks it directly (``call``)."""
        return [window_elapsed() if self.answers.elapsed_for(q) else self.call(k, q) for k, q in pairs]


# -- the paid paths, shut -----------------------------------------------------------------------------


def _refuse(*_a: Any, **_k: Any) -> Any:
    raise PaidPathRefused("a stub sitting never runs a paid agent or model")


class _ShutClient:
    """The root wrapper's client in a stub sitting: never ready, and a call through it is refused."""

    def __init__(self, *_a: Any, **_k: Any) -> None:
        self.messages = self

    def ready(self) -> bool:
        return False

    def __getattr__(self, name: str) -> Any:
        return _refuse


def _with_stub_model(original: Any, answers: Answers) -> Any:
    def ports(*a: Any, **k: Any) -> Any:
        made = original(*a, **k)
        made.model = StubModel(answers)
        return made

    return ports


def _replacements(answers: Answers) -> list[tuple[Any, str, Any]]:
    """(module, attribute, replacement) for every paid path a sitting can reach."""
    from workrunner_adapters import direct_model, wrapper_api

    def for_workspace(state_dir: Path, batch_stages: list[str], *a: Any, chron_route: str = "direct", **k: Any) -> Any:
        if answers.strict and not answers.made_model_calls():
            return None, direct_model.route(False, [])  # an old run on sessions is replayed on sessions
        return StubModel(answers), direct_model.route(True, list(batch_stages), chron_route)

    out: list[tuple[Any, str, Any]] = [(wrapper_api, "WrapperClient", _ShutClient)]
    out.append((direct_model, "for_workspace", for_workspace))
    for name, module in list(sys.modules.items()):
        if not name.startswith("workrunner_adapters") or module is None or name == __name__:
            continue
        for attr in ("walled", "CliWorker"):
            if hasattr(module, attr):
                out.append((module, attr, _refuse))
        if hasattr(module, "standin_ports"):
            out.append((module, "standin_ports", _with_stub_model(module.standin_ports, answers)))
    return out


@contextlib.contextmanager
def stub_paths(answers: Answers) -> Iterator[None]:
    """Every paid path replaced by the stub for the length of the block; each restored after."""
    from workrunner_adapters import sitting_lanes  # noqa: F401 - every lane's driver loaded, so its names are replaced too

    saved: list[tuple[Any, str, Any]] = []
    shut = False
    try:
        for module, attr, new in _replacements(answers):
            saved.append((module, attr, getattr(module, attr)))
            setattr(module, attr, new)
        _SHUT[0], shut = _SHUT[0] + 1, True
        yield
    finally:
        if shut:
            _SHUT[0] -= 1
        for module, attr, old in reversed(saved):
            setattr(module, attr, old)


__all__ = [
    "Answers",
    "FallbackRefused",
    "PaidPathRefused",
    "assert_stub",
    "StubModel",
    "StubWorker",
    "stub_paths",
]
