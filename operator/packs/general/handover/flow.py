"""The general kind's five steps (``kinds/as_asked``): gather, work, check, code_check, file.

``gather`` (code) checks the inputs are there. ``work`` (agent) does what was asked, then code makes the
result's documents: a revision written and proven by code (words.py, conform.py), a new document only from
the firm's own base and example, an answer as sentences with their quotes. ``check`` (a separate agent)
reads it; a blocking finding gets one re-ask of the work with the findings, then the job ends
``check_blocked``. ``code_check`` runs the one shared check on every document (filing_check) and finds every
answer quote on its page; ``file`` stages one filing per document. An answer is filed nowhere: the driver
records it, and the seat sends it in code.

Every ending that is not ``Done`` is a declared stop whose code goes to the seat; what the agents saw
stays in the workspace (``could_not.seen``, kept by the driver).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from packs.general.handover import answer as answer_mod
from packs.general.handover import checks as checks_mod
from packs.general.handover import conform, second_read, words
from packs.general.handover.result import CONFORM, Malformed, Result, Sentence, parse
from records_contract import filing_check
from workrunner.api import CostLimitReached, Ctx, Done, NeedHelp, Outcome

#: One agent run's time limit: a step holds the work, at most one re-ask and its check.
RUN_TIMEOUT_S = 900
READS = ("request", "matter_files", "delivered", "firm_base", "examples", "rules")

WORK_BRIEF = """You are finishing a request a law firm's colleague emailed, which the Operator had no recipe for.

In your inputs folder: request/request.txt (the request), request/thread.txt (its thread, oldest first) and
request/hold.txt (why it was handed over); the matter's files in matter/, the documents already delivered in this thread in delivered/,
the firm's own base and finished examples in base/ and examples/, and its rules in rules.txt. Work only
from these.

Write {out_dir}/result.json with exactly these keys and nothing else:
  outcome: "done" or "could_not"
  form: "revision", "new_document" or "answer"
  changes (revision): [{quote, file, target, part, kind, text}]: quote is the email's own words this change
    answers, file the delivered file's name, target and part the unit of that file, kind one of replace,
    shorten, add_sentence, caption_field, append_item, or conform_format (then leave a restyled copy of the
    delivered file under its own name in {out_dir}, changing paragraph and run formatting only, toward the
    firm's examples; never a word).
  documents (new_document): [{path, library_class}]: a Word file you left in {out_dir}, built on the firm's base.
  answer (answer): [{sentence, quote, file, page}]: each sentence a plain statement, beside the exact words
    of the file it rests on, the file's name and the page.
  could_not: {code} with one of not_clear_what_is_asked, matter_not_settled, needs_firm_input,
    no_library_example, outside_the_file, legal_judgment_needed, inputs_unreadable.
  legal_judgment_needed is only for a request that asks you to decide a legal question no one has decided
    (whether to object, which claim to bring, what a case is worth) and gives no instruction. When the
    colleague's email says what to change, add, remove, cite or quote, the attorney has made that judgment:
    carry it out, even where it touches objections, arguments or legal wording. Never use it for a revision
    the email instructs.
Never write to anyone, never ask a question in an answer, never name a recipient, a matter or a cost.
"""

CHECK_BRIEF = """You are the second reader of work done on a law firm's request. In your inputs folder read the
request (request/request.txt), the delivered documents (delivered/), the matter's files (matter/), the
firm's rules (rules.txt) and what the work made (made/). Judge whether it does what was asked, all of it,
from the file, for the right party and matter, by the firm's rules.

What the work made is the document as it would be filed: judge its content against the request. Filing it,
sending it, saving it and replying are done by code after your read: never judge them left undone.

Write {out_dir}/check.json: {"findings": [{"code", "file", "say"}]}, each code one of not_what_was_asked,
left_undone, fact_not_in_file, wrong_party_or_matter, firm_rule_broken, or advisory for a point the attorney
should see that does not stop the work. left_undone names a part of the request the made document does not
do, quoted in say. If you cannot open or read the request or a document (missing, empty, unreadable), write
one finding with code cannot_read naming that file and judge nothing: never left_undone for what you could
not read. No findings: {"findings": []}.
"""


#: The name each read is laid out under in the run's inputs folder (the briefs name them).
AS = {"request": "request", "matter_files": "matter", "delivered": "delivered", "firm_base": "base",
      "examples": "examples", "rules": "rules.txt"}  # fmt: skip
#: Where the second read finds what the work made, beside the reads above.
MADE = "made"
#: The reads CHECK_BRIEF judges the work against: a second read given less cannot find a fact not in the
#: file or a firm rule broken, so a replay of it (workrunner_adapters/handover_score.py) is not run without them.
CHECK_JUDGES = ("request", "matter_files", "rules")
#: What the request read holds (workrunner_adapters/handover_job.py writes them): the email, its thread, the hold.
REQUEST_FILES = ("request.txt", "thread.txt", "hold.txt")


def _reads(ctx: Ctx) -> list[dict[str, Any]]:
    """Every read the job has: a revision's delivered documents only when it was given some."""
    matter = {"matter": ctx.inputs()["matter"]}
    return [{"source": s, "query": matter, "as": AS[s]} for s in READS if _path(ctx, s) is not None]


def _path(ctx: Ctx, target: str) -> Path | None:
    try:
        return Path(str(ctx.read(target, {"matter": ctx.inputs()["matter"]})["path"]))
    except Exception:  # noqa: BLE001 - a read the Doorway refused: not there
        return None


def _json(ctx: Ctx, reply: dict[str, Any], name: str) -> Any:
    ref = next((f for f in reply.get("files") or [] if f.get("name") == name), None)
    if ref is None:
        return None
    try:
        return json.loads(ctx.kept(ref))
    except (ValueError, UnicodeDecodeError):
        return None


def _file_bytes(ctx: Ctx, reply: dict[str, Any], name: str) -> bytes | None:
    ref = next((f for f in reply.get("files") or [] if f.get("name") == name), None)
    return ctx.kept(ref) if ref is not None else None


def _delivered(ctx: Ctx) -> dict[str, bytes]:
    folder = _path(ctx, "delivered")
    if folder is None or not folder.is_dir():
        return {}
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def examples_in(folder: Path | None) -> list[bytes]:
    """The firm's examples as every reader takes them (format_check.references: each marked the attorney's own or
    not), so a tie in them is settled here as the drafting job settles it (format_tie.py)."""
    from packs.law_ca.documents import format_check

    if folder is None or not folder.is_dir():
        return []
    return format_check.references(folder)


def _examples(ctx: Ctx) -> list[bytes]:
    return examples_in(_path(ctx, "examples"))


def _request(ctx: Ctx) -> str:
    folder = _path(ctx, "request")
    try:
        return (folder / "request.txt").read_text(encoding="utf-8") if folder is not None else ""
    except (OSError, UnicodeDecodeError):
        return ""


def gather(ctx: Ctx) -> Outcome:
    if not _request(ctx).strip():
        return NeedHelp("inputs_unreadable", tried="no request text")
    held = ctx.read("library", {"matter": ctx.inputs()["matter"]})
    return Done({"base": int(held.get("base") or 0), "examples": int(held.get("examples") or 0)})


def _made(ctx: Ctx, result: Result, reply: dict[str, Any]) -> list[dict[str, Any]] | str:
    """The documents the result makes, kept: each {name, sha256, size, revises?}; or a stop code."""
    if result.form == "answer":
        return []
    if result.form == "new_document":
        library = ctx.result_of("gather")
        wanted = str(ctx.inputs().get("library_class") or "")
        if not library["base"] or not library["examples"] or any(d.library_class != wanted for d in result.documents):
            return "no_library_example"
        out = []
        for d in result.documents:
            name = Path(d.path).name
            data = _file_bytes(ctx, reply, name)
            if data is None or not name.lower().endswith(".docx"):
                return "work_failed"
            out.append(dict(ctx.keep(name, data)))
        return out
    delivered = _delivered(ctx)
    try:
        written = words.revise(_request(ctx), delivered, result.changes, str(ctx.inputs()["pack"]))
    except words.Refused as exc:
        return f"change_not_proven:{exc.code}"
    for c in (c for c in result.changes if c.kind == CONFORM):
        restyled = _file_bytes(ctx, reply, c.file)
        if restyled is None or c.file not in delivered or not words.quote_in(_request(ctx), c.quote):
            return "change_not_proven:conform_not_returned"
        if c.file in written:
            return "change_not_proven:two_modes_one_file"
        checks = _pack_checks(ctx)
        if checks.format is None:
            return "change_not_proven:check_unavailable"
        findings = _format_of(checks.format, c.file, checks.examples)
        try:
            conform.prove_conform(delivered[c.file], restyled, findings)
        except conform.Unconformed as exc:
            return f"change_not_proven:{exc.code}"
        written[c.file] = restyled
    return [{**dict(ctx.keep(name, data)), "revises": name} for name, data in written.items()]


def checks_for(pack: str, examples: Path | None | Sequence[Path], library_class: str) -> filing_check.Checks:
    """The shared check's parts for a hand-over: its pack, the firm's examples folder (or folders, for a kind the
    library holds in more than one slot), and the document's kind as the caller names it, passed as it is. The one
    definition the live flow, the lead's check (workrunner_adapters/result_check.py) and the $0 replay
    (workrunner_adapters/handover_score.py) run."""
    folders = list(examples) if isinstance(examples, Sequence) else [examples]
    return checks_mod.pack_checks(pack, [e for f in folders for e in examples_in(f)], kind=library_class)


def _pack_checks(ctx: Ctx) -> filing_check.Checks:
    """The shared check's parts for this hand-over: its pack, the firm's examples, its document class."""
    kind = str(ctx.inputs().get("library_class") or "")
    return checks_for(str(ctx.inputs()["pack"]), _path(ctx, "examples"), kind)


def _format_of(fmt: filing_check.FormatCheck, name: str, examples: Any) -> Any:
    """The pack's format check on one file's bytes against the firm's examples, as prove_conform asks it."""

    def run(data: bytes) -> list[str]:
        return list(fmt(name, data, examples))

    return run


def _attempt(ctx: Ctx, call_key: str, findings: list[dict[str, str]]) -> Outcome:
    brief = WORK_BRIEF
    if findings:
        brief += "\nThe last attempt was refused for: " + json.dumps(findings) + "\nAnswer those, and only those.\n"
    reply = ctx.work(call_key, brief, reads=_reads(ctx), timeout_s=RUN_TIMEOUT_S)
    if not reply.get("ok"):
        return NeedHelp("work_failed", tried=str(reply.get("error_code") or "failed"))
    try:
        result = parse(_json(ctx, reply, "result.json"))
    except Malformed as exc:
        return NeedHelp("work_failed", tried=exc.why[:200])
    if result.outcome == "could_not":
        return NeedHelp(result.could_not)
    made = _made(ctx, result, reply)
    if isinstance(made, str):
        code, _, why = made.partition(":")
        return NeedHelp(code, tried=why)
    return Done(
        {
            "form": result.form,
            "documents": made,
            "answer": [s.__dict__ for s in result.answer],
            "changes": len(result.changes),
        }
    )


def work(ctx: Ctx) -> Outcome:
    try:
        first = _attempt(ctx, "work", [])
        if isinstance(first, NeedHelp) and first.stop_code == "change_not_proven":
            # One re-ask with what the proof refused; then the job ends could-not.
            return _attempt(ctx, "work-again", [{"code": "change_not_proven", "say": first.tried}])
        return first
    except CostLimitReached:
        return NeedHelp("cost_limit")


def _verdict(ctx: Ctx, call_key: str, done: dict[str, Any]) -> second_read.Verdict:
    made = [{"name": f"{MADE}/{d['name']}", "sha256": d["sha256"], "size": d["size"]} for d in done["documents"]]
    brief = CHECK_BRIEF
    if done["answer"]:
        brief += "\nThe work is an answer; its sentences, each with its quote, file and page:\n"
        brief += json.dumps(done["answer"]) + "\n"
    reply = ctx.work(call_key, brief, reads=[*_reads(ctx), *made], timeout_s=RUN_TIMEOUT_S)
    return second_read.read(_json(ctx, reply, "check.json") if reply.get("ok") else None)


def check(ctx: Ctx) -> Outcome:
    try:
        done = ctx.result_of("work")
        verdict = _verdict(ctx, "check", done)
        if verdict.cannot_read:
            return NeedHelp("inputs_unreadable", tried="check:cannot_read")
        if verdict.blocks:
            again = _attempt(ctx, "rework", list(verdict.blocking))
            if not isinstance(again, Done):
                return again
            done = again.result
            verdict = _verdict(ctx, "recheck", done)
            if verdict.cannot_read:
                return NeedHelp("inputs_unreadable", tried="check:cannot_read")
            if verdict.blocks:
                codes = sorted({f["code"] for f in verdict.blocking})
                return NeedHelp("check_blocked", tried=",".join(codes)[:200])
        return Done({**done, "advisory": [f["code"] for f in verdict.advisory]})
    except CostLimitReached:
        return NeedHelp("cost_limit")


def _page_text(ctx: Ctx) -> Any:
    def read(file: str, page: int) -> str | None:
        try:
            found = ctx.read("file_text", {"matter": ctx.inputs()["matter"], "file": file})
            pages = Path(str(found["path"])).read_text(encoding="utf-8").split("\f")
        except Exception:  # noqa: BLE001 - a file whose text cannot be read: the quote is not found
            return None
        return pages[page - 1] if 0 < page <= len(pages) else None

    return read


def code_check(ctx: Ctx) -> Outcome:
    done = ctx.result_of("check")
    matter = str(ctx.inputs()["matter"])
    if done["form"] == "answer":
        sentences = [Sentence(**s) for s in done["answer"]]
        found = answer_mod.check(sentences, _request(ctx), _page_text(ctx))
        if found:
            return NeedHelp("answer_not_found", tried=",".join(sorted({f["code"] for f in found}))[:200])
        return Done(done)
    docs = [
        filing_check.Document(
            name=d["name"],
            data=ctx.kept({"name": d["name"], "sha256": d["sha256"], "size": d["size"]}),
            matter=matter,
            revises=str(d.get("revises") or ""),
        )
        for d in done["documents"]
    ]
    handed = frozenset(_delivered(ctx)) or None
    checks = _pack_checks(ctx)
    found = filing_check.check(docs, matter=matter, handed_files=handed, checks=checks)
    if found:
        return NeedHelp("check_blocked", tried=",".join(sorted({f["code"] for f in found}))[:200])
    # Filed as checked: each document's ready bytes (the filing scrub), kept, never the raw ones.
    kept = []
    for d, doc in zip(done["documents"], docs):
        made = filing_check.ready(doc, checks)
        kept.append(d if made.data == doc.data else {**d, **ctx.keep(d["name"], made.data)})
    return Done({**done, "documents": kept})


def file(ctx: Ctx) -> Outcome:
    done = ctx.result_of("code_check")
    matter = ctx.inputs()["matter"]
    for i, doc in enumerate(done["documents"]):
        payload = {"name": doc["name"], "sha256": doc["sha256"], "size": doc["size"], "matter": matter}
        if doc.get("revises"):
            payload["revises"] = doc["revises"]  # a new version of that delivered file, in place
        ctx.effect(f"file_document:{i}", matter, payload)
    digest = hashlib.sha256(json.dumps(done["answer"], sort_keys=True).encode()).hexdigest()
    return Done({"form": done["form"], "filed": len(done["documents"]), "answer_sha256": digest})


STEPS = {"gather": gather, "work": work, "check": check, "code_check": code_check, "file": file}

__all__ = ["AS", "CHECK_BRIEF", "CHECK_JUDGES", "MADE", "READS", "REQUEST_FILES", "STEPS", "WORK_BRIEF", "checks_for"]
