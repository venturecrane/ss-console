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
one revision with the findings in the brief and one more check. What the recheck
still finds is advice: it is filed with the documents as one note, "Check
before serving.docx", that code writes (discovery/companion.py) in the kind's
own sentences (notes.toml). The job is held only on what code verifies itself:
an exhibit a document names that was never made. ``file`` stages one filing per
document and the note. Code checks nothing about what the agents read: the
record, the cost limit, filing once and the reply are the runner's.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packs.law_ca.discovery import briefs, companion
from workrunner.api import Ask, CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

# One run's time limit. A matter's whole file is read in one run, so it is generous; the cost cap
# bounds a run that wanders.
RUN_TIMEOUT_S = 3600
#: The kind's sentence for each NOTE code, as the note says it (notes.toml, beside kind.toml).
NOTES: dict[str, str] = {
    code: entry["text"]
    for code, entry in tomllib.loads((Path(__file__).parent / "notes.toml").read_text(encoding="utf-8"))[
        "notes"
    ].items()
}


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


def _exhibits(result: dict[str, Any]) -> list[str]:
    """Every exhibit file the documents and the index name, in result.json's own order."""
    named = [str(x) for d in result.get("documents") or [] if isinstance(d, dict) for x in d.get("exhibits") or []]
    return list(dict.fromkeys(named))


def _drafted(ctx: Ctx, reply: dict[str, Any]) -> Outcome:
    """A draft run's reply as the step's result, or the question it needs, or help.

    The documents to file are every Word file the run made and every exhibit result.json names that it made.
    """
    if not reply.get("ok"):
        return NeedHelp("work_failed", tried=str(reply.get("error_code") or "failed"))
    if reply.get("files_refused"):
        return NeedHelp("work_failed", tried="output_not_stored")
    result = _json_file(ctx, reply, "result.json")
    if result is None:
        return NeedHelp("work_failed", tried="no result.json")
    need = result.get("need")
    if need in briefs.NEED_CODES:
        return Ask(str(need))
    # Every response document lists its request numbers: the check is held to a verdict on each, so a
    # document that lists none would pass with nothing checked.
    listed = [d for d in result.get("documents") or [] if isinstance(d, dict)]
    if any(d.get("set_type") != "index" and not d.get("requests") for d in listed):
        return NeedHelp("work_failed", tried="no_request_list")
    exhibits = set(_exhibits(result))
    docs = [f for f in reply["files"] if str(f.get("name", "")).lower().endswith(".docx") or f.get("name") in exhibits]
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


def _missing_exhibits(drafted: dict[str, Any]) -> list[dict[str, Any]]:
    """Code's own check after a draft: every exhibit the documents or the index name was made."""
    made = {str(d.get("name")) for d in drafted["documents"]}
    return [
        {"file": name, "request": None, "code": "exhibit_not_made", "rule": None}
        for name in _exhibits(drafted["result"])
        if name not in made
    ]


#: The most of a reviewer's own words one finding carries back to the drafter.
SAY_MAX = 600


def _finding(file: Any, request: Any, raw: Any) -> dict[str, Any] | None:
    """One finding in its closed form, or None when it is not a finding at all (not an object).

    A code outside the checker's list is kept as unclassified; a broken rule with no number stays a broken
    rule, named by no number. Either is noted for the attorney, so one odd word never loses the check.
    """
    if not isinstance(raw, dict):
        return None
    code, rule = raw.get("code"), raw.get("rule")
    if code not in briefs.CHECKER_CODES:
        code = briefs.UNCLASSIFIED
    out = {"file": file, "request": request, "code": code, "rule": rule if isinstance(rule, int) else None}
    say = raw.get("say")
    if isinstance(say, str) and say.strip():
        out["say"] = " ".join(say.split())[:SAY_MAX]  # for the drafter's next brief only; the note never carries it
    return out


def _document_findings(want: dict[str, Any], got: dict[str, Any]) -> list[dict[str, Any]] | None:
    """One document's findings, or None when the check left a request of it without a verdict."""
    file = want.get("file")
    verdicts = {str(r.get("request")): r for r in got.get("requests") or [] if isinstance(r, dict)}
    if not {str(n) for n in want.get("requests") or []} <= set(verdicts):
        return None
    raws = [(n, f) for n, r in verdicts.items() for f in r.get("findings") or []]
    raws += [(None, f) for f in got.get("document_findings") or []]
    found = [_finding(file, n, f) for n, f in raws]
    return None if any(f is None for f in found) else [f for f in found if f is not None]


def _verdict(ctx: Ctx, call_key: str, drafted: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Every finding across the documents ([] when all are clean), or None when the check is unreadable.

    Refused as unreadable: no check.json, a finding that is not an object, or a document of result.json
    with a request that has no verdict.
    """
    reads = [*_inputs(ctx), *({**d, "name": f"draft/{d['name']}"} for d in drafted["documents"])]
    wanted = [d for d in drafted["result"].get("documents") or [] if isinstance(d, dict)]
    reply = ctx.work(call_key, briefs.check(documents=wanted), reads=reads, timeout_s=RUN_TIMEOUT_S)
    verdict = _json_file(ctx, reply, "check.json") if reply.get("ok") else None
    if verdict is None or not isinstance(verdict.get("documents"), list):
        return None
    got = {d.get("file"): d for d in verdict["documents"] if isinstance(d, dict)}
    findings = _missing_exhibits(drafted)
    for want in wanted:
        one = _document_findings(want, got.get(want.get("file")) or {})
        if one is None:
            return None
        findings += one
    return findings


def _held(ctx: Ctx, code: str, tried: str, findings: list[dict[str, Any]]) -> Outcome:
    """Help, with the findings kept so a report of a held job can read them."""
    ctx.save({"findings": findings})
    return NeedHelp(code, tried=tried)


def _unchecked(drafted: dict[str, Any]) -> list[dict[str, Any]]:
    """What the note says when the check gave no usable verdict: each document was not checked."""
    wanted = [d for d in drafted["result"].get("documents") or [] if isinstance(d, dict)]
    return [{"file": d.get("file"), "request": None, "code": "could_not_read", "rule": None} for d in wanted]


def _filed_with_note(
    ctx: Ctx, drafted: dict[str, Any], first: list[dict[str, Any]], noted: list[dict[str, Any]]
) -> Outcome:
    """The draft goes on to filing with what is left for the attorney; held only on code's own finding."""
    holds = _missing_exhibits(drafted)  # code verifies this itself; the checker's findings are advice
    if holds:
        return _held(ctx, "draft_check_failed", f"{len(holds)} findings: exhibit_not_made", first or holds)
    done = {**drafted, "findings": first, "noted": noted}
    if noted:
        note = companion.docx(noted, NOTES, companion.rules_of(_rules_text(ctx)))
        done["documents"] = [*drafted["documents"], ctx.keep(companion.NAME, note)]
    return Done(done)


def _check(ctx: Ctx) -> Outcome:
    """One check, one revision when it finds something, one more check; then the draft is filed with its note.

    A check that gives no usable verdict never holds a finished draft (two of two real jobs were held that
    way on 2026-12-06 with their documents made): the note says the documents were not checked.
    """
    drafted = ctx.result_of("draft")
    findings = _verdict(ctx, "check", drafted)
    if findings is None:
        return _filed_with_note(ctx, {**drafted, "revised": False}, [], _unchecked(drafted))
    if not findings:
        return Done({**drafted, "findings": [], "revised": False})
    ctx.save({"findings": findings})
    revised = _draft(ctx, "redraft", findings)
    if not isinstance(revised, Done):
        return revised
    again = _verdict(ctx, "recheck", revised.result)
    if again is None:
        again = _unchecked(revised.result)
    return _filed_with_note(ctx, {**revised.result, "revised": True}, findings, again)


def _rules_text(ctx: Ctx) -> str:
    """rules.txt as the runs read it, for a broken rule's own words in the note; "" when it cannot be read."""
    try:
        found = ctx.read("rules", {"matter": ctx.inputs()["matter"]})
        return Path(str(found["path"])).read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001 - a refused read or an unreadable file: the note gives the rule's number alone
        return ""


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
    # The count a reply can say: how many requests the filed note names (0 when nothing was noted).
    noted = companion.noted_requests(checked.get("noted") or [])
    return Done({"filed": len(checked["documents"]), "noted_requests": noted})


_STEPS: dict[str, Callable[[Ctx], Outcome]] = {"library": _library, "draft": _draft, "check": _check, "file": _file}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    return _STEPS[step_id](ctx)


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """The runner checks nothing about what an agent read: the independent check run is the check."""
    return CheckVerdict(ok=True)
