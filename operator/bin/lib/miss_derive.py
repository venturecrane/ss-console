"""Misses, and clean deliveries, from a seat's audit rows
(``operator/bin/miss-collect.py``).

THE REQUEST IS THE UNIT. A request that never became a task is a miss too: a
refusal with SMD owing the work (``DELIVERY_PROOF_FAILED`` code ``smd_owed``),
and any row that carries a request-level ending (a ``run`` block on a row with
a ``request_ref`` and no ``job_id``: the request card's coded ending, when the
seat writes one). Task rows add the rest: the SUBMITTED row gives the kind
(``document_class``, ``.revise`` when it revises a filed one), each FAILED or
HELD row a stop and its code (the reason's leading token, never its text), the
last PROGRESS row before it the stage, and a REQUEST_ADDED ``compose_started``
an added ask the task dropped. A run block on a row wins on stage, code, sub,
release and who.

HELPED, on the ledger, is only what our own hand-filing tools wrote: a run
block ``event: hand_delivery``, ``by: smd`` (drafting's
``runners/tasks/tasks/drafting/deliver_by_smd.py``, and the chronology's hand
delivery). The history run adds inferred and census hand finishes
(``miss_subs.hand_finishes``, ``miss_history``); every helped miss is printed
and never counted toward a cause's separation (``miss_history.NOT_A_CAUSE``).

One miss per (task or request, event, code, sub, release): a task held four times
for the same reason is one miss, and a resumed task that stops the same way on a
later release is a second one, so a release carrying the fix marks the report
RECURRED (review r38 P1). A hand delivery with no code of its own carries the
code and sub of the task's last stop before it (as ``miss_subs.hand_finishes``).

WHAT THE LEDGER TELLS BEYOND THE CODE (``bin/lib/miss_subs.py``): a sub where
the reason's fixed words or the ledger's structure name it, the refusal code
inside an owed row's detail, and, kept in memory only (:attr:`Deriver.why`),
the free sentence of a stop for the classifier in the workspace.

A CLEAN DELIVERY (:class:`Pass`) is a task delivered with no miss and no step
by anyone but the runner; a close may rest on one (``miss_channel.closable``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from bin.lib import miss_subs as subs
from bin.lib import work_health as wh
from bin.lib.miss_signature import UNKNOWN_RELEASE, Miss, Registry, clean
from bin.lib.seat_names import heard_reason

#: What happened to a task, where a miss can come of it.
_READ = frozenset({"SUBMITTED", "RUNNING", "HELD", "FAILED", "DELIVERED", "PROGRESS", "REQUEST_ADDED", "KIND_HELD"})
_SET_PREFIX = re.compile(r"\Aset-\d+:")
_STAGE = re.compile(r"[^a-z0-9_-]+")
_REQ = re.compile(r"\A[\x21-\x7e]{1,200}\Z")
_TASK_ID = re.compile(r"\A[0-9A-Za-z_-]{1,80}\Z")
REFUSED_KINDS = frozenset({"drafting_refused", "drafting_addition"})
DROPPED_ADDS = frozenset({"compose_started"})
#: A run block event that is a request's coded ending, and the miss event it is.
RUN_ENDINGS = {"stop": "stop", "hand_delivery": "helped"}
#: work_kind_proof.HOLD_PREFIX: a task waiting on its kind's proof.
WORK_KIND_HOLD = "lane_unproven: "


def stage_token(value: Any) -> str:
    """A stage as a signature keeps it: ``set-2:audit`` is ``audit``."""
    if not isinstance(value, str):
        return ""
    text = _SET_PREFIX.sub("", value.strip().lower())
    return clean("stage", _STAGE.sub("_", text).strip("_")[:48])


def task_id_of(value: Any) -> str:
    """A task id as an id, or ""."""
    return value if isinstance(value, str) and _TASK_ID.match(value) else ""


def ref(value: Any) -> str:
    """A request reference (a message id) as an id, or ""."""
    return value if isinstance(value, str) and _REQ.match(value) else ""


@dataclass
class Pass:
    work_kind: str
    kind: str
    task: str
    release: str


@dataclass
class _Task:
    work_kind: str
    task_id: str
    kind: str = ""
    request: str = ""
    stage: str = ""
    release: str = UNKNOWN_RELEASE
    aided: bool = False
    delivered: bool = False
    matter: str = ""
    submitted_at: str = ""
    added_at: str = ""
    #: The first RUNNING or PROGRESS row: the task started. "" while it never has.
    ran_at: str = ""
    #: When the task first ended (FAILED, HELD or DELIVERED), "" while it is live.
    ended_at: str = ""
    delivered_at: list[str] = field(default_factory=list)
    misses: list[Miss] = field(default_factory=list)
    #: (code, the stop's time) -> its reason, kept in memory while subs settle
    #: (never on a Miss); one per stop, so two stops keep their own (r38 P2).
    stop_why: dict[tuple[str, str], str] = field(default_factory=dict)
    #: Hand deliveries with no code of their own: (time, release), signed at settle.
    hands: list[tuple[str, str]] = field(default_factory=list)


def _kind(work_kind: str, md: dict[str, Any]) -> str:
    base = clean("kind", md.get("document_class")) or work_kind
    return clean("kind", f"{base}.revise") if md.get("mode") == "revise" else base


def _duplicate(task: "_Task", siblings: list["_Task"]) -> bool:
    """A duplicate: an earlier task of the same request and kind was still live
    when this one was submitted. A retry after the earlier one failed, held or
    was delivered is not one (review r30 M2)."""
    return bool(task.submitted_at) and any(
        o is not task and o.submitted_at and o.submitted_at < task.submitted_at
        and not (o.ended_at and o.ended_at <= task.submitted_at)
        for o in siblings
    )  # fmt: skip


def _run(md: dict[str, Any]) -> dict[str, Any]:
    run = md.get("run")
    return run if isinstance(run, dict) else {}


def _release(md: dict[str, Any]) -> Optional[str]:
    for src in (_run(md), md):
        rel = src.get("release")
        if isinstance(rel, str) and rel and len(rel) <= 80:
            return rel
    return None


def _code(run: dict[str, Any], reason: Any, rule: Callable[[Any], str] = subs.reason_code) -> str:
    return clean("code", heard_reason(run.get("code"))) or clean("code", rule(reason)) or "uncoded"


@dataclass(frozen=True)
class Rules:
    """How a reason becomes a code. The default is the kinds' own rule; the
    history proof's ``--attribute`` runs the rule the collector used before
    2026-12-02 beside it, to say which change moved a cause."""

    code: Callable[[Any], str] = subs.reason_code
    #: Before 2026-12-02 an owed refusal's code was its detail's leading word
    #: (the document class) and its kind the row's document_class or drafting.
    refused_lead_word: bool = False
    #: Proposed, measured by ``--attribute`` only: a reason the kind of work wrote as
    #: ``refused: <code>: ...`` is a ``refused`` event, not a stop or a hold.
    refused_event: bool = False


def _add(misses: list[Miss], m: Miss) -> None:
    if not any((x.event, x.code, x.sub, x.release) == (m.event, m.code, m.sub, m.release) for x in misses):
        misses.append(m)


class Deriver:
    """One pass over one seat's rows."""

    def __init__(
        self, registry: Registry, rules: Optional[Rules] = None, workspace_keys: frozenset[str] = frozenset()
    ) -> None:
        self.reg = registry
        self.rules = rules or Rules()
        #: The kind keys the seat closed FOR the firm's workspace (its kind-proofs revoke them with
        #: ``taken_by: workrunner``, ``work_health_revoked.revoked_keys``): a task waiting at that kind's
        #: gate waits for the workspace on purpose, never a miss.
        self.workspace_keys = workspace_keys
        self.tasks: dict[tuple[str, str], _Task] = {}
        self.loose: list[Miss] = []
        self.latest = UNKNOWN_RELEASE  # the newest release any row named
        #: (task or request, code) -> a stop's free sentence. Memory only, for the
        #: classifier in the workspace; never on a Miss, a report or a queue line.
        self.why: dict[tuple[str, str], str] = {}

    def _workspace_work_kind(self, reason: str) -> bool:
        return reason[len(WORK_KIND_HOLD) :].strip() in self.workspace_keys

    def _sub(self, code: str, run: dict[str, Any], md: dict[str, Any]) -> str:
        return self.reg.sub(code, run.get("sub") if "sub" in run else md.get("sub_code"))

    def _stop(self, task: _Task, ts: str, state: str, md: dict[str, Any]) -> None:
        run = _run(md)
        code = _code(run, md.get("reason"), self.rules.code)
        written = self._sub(code, run, md)
        sub = written or subs.derive(self.reg, code, str(md.get("reason") or ""))
        if code == "stopped_by_smd" and not written:
            task.stop_why[(code, ts)] = str(md.get("reason") or "")
        why = subs.why_sentence(code, md.get("reason"))
        if why:
            self.why[(task.task_id, code)] = why
        by = (
            run.get("by")
            if run.get("by") in ("smd", "firm", "code")
            else ("smd" if code == "stopped_by_smd" else "code")
        )
        event = "stop" if state == "FAILED" else "held"
        if self.rules.refused_event and str(md.get("reason") or "").strip().lower().startswith("refused: "):
            event = "refused"
        miss = Miss(task.work_kind, task.kind or _kind(task.work_kind, md), event, stage_token(run.get("stage")) or task.stage,
                    code, sub, task.task_id, task.request, task.release, ts, str(by))  # fmt: skip
        if (code, ts) in task.stop_why:
            task.misses.append(miss)  # its sub is a first guess: _settle_stops settles, then dedupes
        else:
            _add(task.misses, miss)

    def _task_row(self, ts: str, work_kind: str, what: str, md: dict[str, Any]) -> None:
        task_id = task_id_of(md.get("task_id"))
        if not task_id:
            return
        task = self.tasks.setdefault((work_kind, task_id), _Task(work_kind, task_id))
        task.release = _release(md) or task.release
        if task.release != UNKNOWN_RELEASE:
            self.latest = task.release
        run = _run(md)
        if run and run.get("by") not in (None, "code"):
            task.aided = True
        if run.get("event") == "hand_delivery":
            if clean("code", run.get("code")):
                _add(task.misses, Miss(work_kind, task.kind or work_kind, "helped", stage_token(run.get("stage")) or task.stage,
                                      _code(run, ""), self._sub(_code(run, ""), run, md), task_id, task.request,
                                      task.release, ts, "smd"))  # fmt: skip
            else:
                task.hands.append((ts, task.release))
        reason = heard_reason(md.get("reason"))
        if what == "KIND_HELD" and reason.startswith(WORK_KIND_HOLD) and not self._workspace_work_kind(reason):
            # A task waiting on its kind's proof (work_kind_proof.py; the broker's
            # *_TASK_KIND_HELD row): a hold at the kind gate. Not on a kind of work the seat
            # closed for the firm's workspace: that task waits for it on purpose.
            code = "lane_unproven"
            _add(task.misses, Miss(work_kind, task.kind or _kind(work_kind, md), "held", "work_kind_gate", code,
                                  subs.derive(self.reg, code, str(md["reason"])), task_id, task.request,
                                  task.release, ts, "code"))  # fmt: skip
        if what == "SUBMITTED" and "state" not in md:
            # The submission row only: every broker writes it with no ``state``. A later SUBMITTED row (the
            # chronology's same-state kind note; a release written before *_TASK_RELEASED) carries a state and
            # no request, and once blanked the task's request and kind (2026-12-07).
            task.kind = _kind(work_kind, md)
            task.request = ref(md.get("request_ref"))
            task.submitted_at = task.submitted_at or ts
            matter = md.get("matter_number")
            task.matter = matter[:40] if isinstance(matter, str) else task.matter
        elif what == "PROGRESS":
            task.ran_at = task.ran_at or ts
            task.stage = stage_token(md.get("stage")) or task.stage
        elif what == "RUNNING":
            task.ran_at = task.ran_at or ts
        elif what in ("FAILED", "HELD"):
            task.ended_at = task.ended_at or ts
            self._stop(task, ts, what, md)
        elif what == "DELIVERED":
            task.ended_at = task.ended_at or ts
            task.delivered = True
            task.delivered_at.append(ts)
        elif what == "REQUEST_ADDED":
            task.added_at = task.added_at or ts
        if what == "REQUEST_ADDED" and md.get("result") in DROPPED_ADDS:
            _add(task.misses, Miss(work_kind, task.kind or work_kind, "added_dropped", task.stage, str(md["result"]), "",
                                  task_id, task.request, task.release, ts, "code"))  # fmt: skip

    def _request_row(self, ts: str, action: str, md: dict[str, Any]) -> None:
        if action == "DELIVERY_PROOF_FAILED":
            if md.get("code") != "smd_owed" or md.get("kind") not in REFUSED_KINDS:
                return
            detail = str(md.get("detail") or "")
            code = subs.refused_code(str(md.get("kind")), detail) or "uncoded"
            kind = (
                clean("kind", md.get("document_class")) or subs.refused_kind(str(md.get("kind")), detail) or "drafting"
            )
            if self.rules.refused_lead_word:
                code = clean("code", wh.reason_token(detail)) or "uncoded"
                kind = clean("kind", md.get("document_class")) or "drafting"
            self.loose.append(Miss(clean("work_kind", md.get("work_kind")) or "drafting", kind, "refused", "", code,
                                   self._sub(code, {}, md), task_id_of(md.get("task_id")),
                                   ref(md.get("request_ref")), UNKNOWN_RELEASE, ts, "code"))  # fmt: skip
            return
        run = _run(md)
        event = RUN_ENDINGS.get(str(run.get("event")))
        request = ref(md.get("request_ref"))
        if event and request and not md.get("task_id"):
            code = _code(run, "")
            self.loose.append(Miss(clean("work_kind", md.get("work_kind")) or "drafting",
                                   clean("kind", md.get("document_class")) or "drafting", event,
                                   stage_token(run.get("stage")), code, self._sub(code, run, md), "", request,
                                   _release(md) or UNKNOWN_RELEASE, ts, str(run.get("by") or "code")))  # fmt: skip

    def feed(self, rows: list[dict]) -> "Deriver":
        for ts_dt, row in wh.stamped(rows):
            ts = ts_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            md = wh.meta(row)
            action = str(row.get("action_type") or "")
            entry = wh.task_entry(row)
            if entry and entry[1] in _READ:
                self._task_row(ts, *entry, md)
            else:
                self._request_row(ts, action, md)
        return self

    def _settle_stops(self) -> None:
        """stopped_by_smd's subs the ledger's structure tells (``miss_subs.derive``),
        then ``queued`` for a stop nothing else named on a task that never started."""
        same: dict[tuple[str, str, str], list[_Task]] = {}
        for j in self.tasks.values():
            if j.request:
                same.setdefault((j.work_kind, j.request, j.kind), []).append(j)
        for j in self.tasks.values():
            for m in j.misses:
                why = j.stop_why.get((m.code, m.at))
                if m.code != "stopped_by_smd" or why is None:
                    continue  # a stop whose reason is not SMD's sentence keeps the sub it has
                dup = _duplicate(j, same.get((j.work_kind, j.request, j.kind), []) if j.request else [])
                added = bool(j.added_at) and j.added_at <= m.at
                m.sub = subs.derive(self.reg, m.code, why, duplicate=dup, added=added)
                if not m.sub and not (j.ran_at and j.ran_at <= m.at):
                    # Stopped before it ever ran (MISS-PROOF-5, 2026-12-02: the one
                    # live fact that separated stops the words left unnamed, +2).
                    m.sub = self.reg.sub(m.code, "queued")
            kept: list[Miss] = []
            for m in j.misses:
                _add(kept, m)  # two stops that settle to one sub are one miss again
            j.misses = kept

    def _settle_hands(self) -> None:
        """A hand delivery with no code of its own, signed by the task's last stop
        or hold before it (r38 P2); "uncoded" only when there was none."""
        for j in self.tasks.values():
            for ts, release in j.hands:
                before = [m for m in j.misses if m.event in subs.HAND_CODE_EVENTS and m.at <= ts]
                last = max(before, key=lambda m: m.at) if before else None
                code, sub, stage = (last.code, last.sub, last.stage) if last else ("uncoded", "", j.stage)
                _add(j.misses, Miss(j.work_kind, j.kind or j.work_kind, "helped", stage, code, sub, j.task_id, j.request,
                                    release, ts, "smd"))  # fmt: skip

    def misses(self) -> list[Miss]:
        self._settle_stops()
        self._settle_hands()
        out = self.loose + [m for j in self.tasks.values() for m in j.misses]
        return sorted(out, key=lambda m: m.at)

    def facts(self) -> dict[str, subs.TaskFacts]:
        """task id -> its matter and our deliveries, for ``miss_subs.hand_finishes``."""
        out: dict[str, subs.TaskFacts] = {}
        for j in self.tasks.values():
            at = [t for t in (subs.parse_ts(x) for x in j.delivered_at) if t is not None]
            out[j.task_id] = subs.TaskFacts(j.matter, at)
        return out

    def passes(self) -> list[Pass]:
        return [Pass(j.work_kind, j.kind or j.work_kind, j.task_id, j.release) for j in self.tasks.values()
                if j.delivered and not j.misses and not j.aided]  # fmt: skip


def misses_from_rows(rows: list[dict], registry: Registry) -> list[Miss]:
    return Deriver(registry).feed(rows).misses()


__all__ = ["Rules", "Deriver", "Pass", "task_id_of", "misses_from_rows", "ref", "stage_token"]
