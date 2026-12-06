"""Responses to served discovery: one agent drafts the whole job, a separate agent checks it, code files it.

``library`` is code and costs nothing: with no accepted base or no accepted
finished example of this kind in the firm's Document Library, the job asks the
firm for one before any paid work (the firm's own format and voice come only
from its library).

``draft`` is one work run on the matter's files, the firm's base and examples,
its rules and the request. It leaves Word files and result.json; a ``need`` in
result.json becomes the declared question. ``check`` is a separate run that
sees the served papers, the rules, the base and the draft documents, never the
drafter's result.json, and returns a closed verdict per document. Findings get
one revision with the findings in the brief and one more check; findings again
open help. ``file`` stages one filing per document. Code checks nothing about
what the agents read: the record, the cost limit, filing once and the reply
are the runner's.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from packs.law_ca.discovery import briefs
from workrunner.api import Ask, CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

# One run's time limit. A matter's whole file is read in one run, so it is generous; the cost cap
# bounds a run that wanders.
RUN_TIMEOUT_S = 3600


def _inputs(ctx: Ctx) -> list[dict[str, Any]]:
    """What every run reads: named sources the Doorway gives as paths, laid out by the runner."""
    matter = {"matter": ctx.inputs()["matter"]}
    return [
        {"source": "matter_files", "query": matter, "as": "matter"},
        {"source": "firm_base", "query": matter, "as": "base"},
        {"source": "examples", "query": matter, "as": "examples"},
        {"source": "rules", "query": matter, "as": "rules.txt"},
    ]


def _json_file(ctx: Ctx, reply: dict[str, Any], name: str) -> dict[str, Any] | None:
    ref = next((f for f in reply.get("files") or [] if f.get("name") == name), None)
    if ref is None:
        return None
    try:
        value = json.loads(ctx.kept(ref))
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _drafted(ctx: Ctx, reply: dict[str, Any]) -> Outcome:
    """A draft run's reply as the step's result, or the question it needs, or help."""
    if not reply.get("ok"):
        return NeedHelp("work_failed", tried=str(reply.get("error_code") or "failed"))
    result = _json_file(ctx, reply, "result.json")
    if result is None:
        return NeedHelp("work_failed", tried="no result.json")
    need = result.get("need")
    if need in briefs.NEED_CODES:
        return Ask(str(need))
    docs = [f for f in reply["files"] if str(f.get("name", "")).lower().endswith(".docx")]
    return Done({"result": result, "documents": docs, "usage_micros": reply.get("usage_micros", 0)})


def _answers(ctx: Ctx) -> dict[str, str]:
    found = {code: ctx.answer(code) for code in briefs.NEED_CODES}
    return {code: answer for code, answer in found.items() if answer}


def _draft(ctx: Ctx, call_key: str = "draft", findings: list[dict[str, Any]] | None = None) -> Outcome:
    brief = briefs.draft(ask=ctx.inputs()["ask"], answers=_answers(ctx), findings=findings or [])
    reads = _inputs(ctx)
    if findings:
        earlier = ctx.result_of("draft")["documents"]
        reads += [{**doc, "name": f"earlier/{doc['name']}"} for doc in earlier]
    return _drafted(ctx, ctx.work(call_key, brief, reads=reads, timeout_s=RUN_TIMEOUT_S))


def _verdict(ctx: Ctx, call_key: str, drafted: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The checker's findings across the documents ([] when every one is ok), or None when unreadable."""
    reads = [i for i in _inputs(ctx)] + [{**d, "name": f"draft/{d['name']}"} for d in drafted["documents"]]
    brief = briefs.check(documents=list(drafted["result"].get("documents") or []))
    reply = ctx.work(call_key, brief, reads=reads, timeout_s=RUN_TIMEOUT_S)
    verdict = _json_file(ctx, reply, "check.json") if reply.get("ok") else None
    if verdict is None or not isinstance(verdict.get("documents"), list):
        return None
    findings = []
    for doc in verdict["documents"]:
        for f in doc.get("findings") or [] if isinstance(doc, dict) else []:
            code = f.get("code") if isinstance(f, dict) else None
            if code not in briefs.FINDING_CODES:
                return None
            findings.append({"file": doc.get("file"), "request": f.get("request"), "code": code, "rule": f.get("rule")})
    return findings


def _check(ctx: Ctx) -> Outcome:
    drafted = ctx.result_of("draft")
    findings = _verdict(ctx, "check", drafted)
    if findings is None:
        return NeedHelp("check_unreadable", tried="check")
    if not findings:
        return Done({**drafted, "findings": [], "revised": False})
    revised = _draft(ctx, "redraft", findings)
    if not isinstance(revised, Done):
        return revised
    again = _verdict(ctx, "recheck", revised.result)
    if again is None:
        return NeedHelp("check_unreadable", tried="recheck")
    if again:
        codes = sorted({f["code"] for f in again})
        return NeedHelp("draft_check_failed", tried=f"{len(again)} findings: {', '.join(codes)}")
    return Done({**revised.result, "findings": findings, "revised": True})


def _library(ctx: Ctx) -> Outcome:
    """Code decides before any paid work: no accepted base, or no accepted example of this kind, asks the firm."""
    held = ctx.read("library", {"matter": ctx.inputs()["matter"]})
    base, examples = int(held.get("base") or 0), int(held.get("examples") or 0)
    if base == 0 or examples == 0:
        return Ask("example_needed")
    return Done({"base": base, "examples": examples})


def _file(ctx: Ctx) -> Outcome:
    checked = ctx.result_of("check")
    matter = ctx.inputs()["matter"]
    for i, doc in enumerate(checked["documents"]):
        # The document's identity, never its words: the runner's tables hold no document text.
        payload = {"name": doc["name"], "sha256": doc["sha256"], "size": doc["size"], "matter": matter}
        ctx.effect(f"file_document:{i}", matter, payload)
    return Done({"filed": len(checked["documents"])})


_STEPS: dict[str, Callable[[Ctx], Outcome]] = {"library": _library, "draft": _draft, "check": _check, "file": _file}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    return _STEPS[step_id](ctx)


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """The runner checks nothing about what an agent read: the independent check run is the check."""
    return CheckVerdict(ok=True)
