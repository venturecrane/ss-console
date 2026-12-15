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
from pathlib import Path
from typing import Any

from packs.general.handover import answer as answer_mod
from packs.general.handover import checks as checks_mod
from packs.general.handover import conform, manifest, second_read, words
from packs.general.handover.result import ALREADY_FILED, CONFORM, NEW_VERSION, Malformed, Result, Sentence, parse
from records_contract import filing_check
from workrunner.api import CostLimitReached, Ctx, Done, NeedHelp, Outcome

#: One agent run's time limit: a step holds the work, at most one re-ask and its check.
RUN_TIMEOUT_S = 900
READS = ("request", "matter_files", "delivered", "before", "firm_base", "examples", "rules")

WORK_BRIEF = """You are doing a request a law firm's colleague emailed. Do everything it asks.

In your inputs folder: request/request.txt (the request), request/thread.txt (its thread, oldest first) and
request/on_matter.json (every document already filed on the matter for this thread, read back just now: its id,
name, role and where it came from: "before_request" for one delivered before this request, "this_request" for
one already filed for this very request); the matter's files in matter/, those documents themselves in
delivered/ under the names on_matter.json gives, the firm's own base and finished examples in base/ and
examples/, and its rules in rules.txt. Work only from these. Reuse what on_matter.json shows is already right;
never make a second copy of what the firm already has. When you cannot go on (a fact or a choice only the firm
can give, a judgment that is the attorney's), end could_not with the code that says why.

Write {out_dir}/result.json with exactly these keys and nothing else:
  outcome: "done" or "could_not"
  form: "revision", "new_document" or "answer"
  documents: one entry for everything the request needs, [{need, is, id, path, library_class}]: need is the
    email's own words for it; is is "new" (a Word file you left in {out_dir}, built on the firm's base: give
    path and library_class), "already_filed" (give the id from on_matter.json) or "new_version" (whole new
    bytes for a document on_matter.json lists as "this_request": give its id, path and library_class). With
    form new_document every entry is listed here; with form revision the new and already_filed ones, beside
    changes. List a document once, with each need it covers as its own entry naming the same path or id.
  changes (revision): [{quote, file, target, part, kind, text}]: quote is the email's own words this change
    answers, file the delivered file's name, target and part the unit of that file, kind one of replace,
    shorten, add_sentence, caption_field, append_item, or conform_format (then leave a restyled copy of the
    delivered file under its own name in {out_dir}, changing paragraph and run formatting only, toward the
    firm's examples; never a word). A document delivered before this request changes only this way.
  answer (form answer, or beside documents or changes when the request also asks a question): [{sentence,
    quote, file, page}]: each sentence a plain statement, beside the exact words
    of the file it rests on, the file's name and the page.
  could_not: {code} with one of not_clear_what_is_asked, matter_not_settled, needs_firm_input,
    no_library_example, outside_the_file, legal_judgment_needed, inputs_unreadable.
Never write to anyone, never ask a question in an answer, never name a recipient, a matter or a cost.
"""

CHECK_BRIEF = """You are the second reader of work done on a law firm's request. In your inputs folder read the
request (request/request.txt), the delivered documents (delivered/), the matter's files (matter/), the
firm's rules (rules.txt) and what the work made (made/). Judge whether it does what was asked, all of it,
from the file, for the right party and matter, by the firm's rules.

What the work made is the document as it would be filed: judge its content against the request. Filing it,
sending it, saving it and replying are done by code after your read: never judge them left undone.

delivered/ is every document already on the matter for this thread, as the firm has it now (the list below says
which was delivered before this request); before/ holds, under the same name, the bytes the firm was given of
each one that has changed since its delivery: that is its BEFORE. A request to change an earlier document must
change only what was asked, compared with its BEFORE. A made document that redoes an earlier one beyond what was asked (rewritten, reordered,
dropped or added text the request did not ask for), whatever it is called, is not_what_was_asked, naming the
earlier document in say.

Write {out_dir}/check.json: {"findings": [{"code", "file", "say"}]}, each code one of not_what_was_asked,
left_undone, fact_not_in_file, wrong_party_or_matter, firm_rule_broken, or advisory for a point the attorney
should see that does not stop the work. left_undone names a part of the request the made document does not
do, quoted in say. If you cannot open or read the request or a document (missing, empty, unreadable), write
one finding with code cannot_read naming that file and judge nothing: never left_undone for what you could
not read. No findings: {"findings": []}.
"""


#: The name each read is laid out under in the run's inputs folder (the briefs name them).
AS = {"request": "request", "matter_files": "matter", "delivered": "delivered", "before": "before",
      "firm_base": "base", "examples": "examples", "rules": "rules.txt"}  # fmt: skip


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


def _examples(ctx: Ctx) -> list[bytes]:
    """The firm's examples as every reader takes them (format_check.references: each marked the attorney's own or
    not), so a tie in them is settled here as the drafting job settles it (format_tie.py)."""
    from packs.law_ca.documents import format_check

    folder = _path(ctx, "examples")
    if folder is None or not folder.is_dir():
        return []
    return format_check.references(folder)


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


def _rows(ctx: Ctx) -> list[dict[str, Any]]:
    """The facts: every document already on the matter for this thread (``request/on_matter.json``)."""
    return manifest.facts(_path(ctx, "request"))


def _made(ctx: Ctx, result: Result, reply: dict[str, Any]) -> list[dict[str, Any]] | str:
    """Every manifest entry kept as one document per document (manifest.merged): a made one as {is, needs, id?,
    name, sha256, size, revises?}, a proven change as a ``new_version`` of its file's id marked ``proven``, an
    already filed one as {is, needs, id}; or a stop code."""
    ids = {str(r.get("name") or ""): str(r["id"]) for r in _rows(ctx)}
    names = {i: n for n, i in ids.items()}
    listed = [{"is": e.is_, "need": e.need, "id": e.id} for e in result.documents if e.is_ == ALREADY_FILED]
    versions = _changed(ctx, result, reply, ids)
    if isinstance(versions, str):
        return versions
    made = [e for e in result.documents if e.is_ != ALREADY_FILED]
    # Read here, not from gather's result: a re-ask runs inside the check step, which does not follow gather.
    library = ctx.read("library", {"matter": ctx.inputs()["matter"]}) if made else {}
    wanted = str(ctx.inputs().get("library_class") or "")
    if made and (
        not library.get("base") or not library.get("examples") or any(e.library_class != wanted for e in made)
    ):
        return "no_library_example"
    out = []
    for e in made:
        name = Path(e.path).name
        data = _file_bytes(ctx, reply, name)
        if data is None or not name.lower().endswith(".docx"):
            return "work_failed"
        kept = {**dict(ctx.keep(name, data)), "is": e.is_, "need": e.need}
        if e.is_ == NEW_VERSION:
            kept |= {"id": e.id, **({"revises": names[e.id]} if e.id in names else {})}
        out.append(kept)
    return manifest.merged([*versions, *out, *listed])


def _changed(ctx: Ctx, result: Result, reply: dict[str, Any], ids: dict[str, str]) -> list[dict[str, Any]] | str:
    """The proven changes' new versions (words.py, conform.py), each marked ``proven``; or a stop code."""
    if not result.changes:
        return []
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
    return [
        {**dict(ctx.keep(name, data)), "revises": name, "is": NEW_VERSION, "id": ids.get(name, ""), "proven": True}
        for name, data in written.items()
    ]


def _refused(ctx: Ctx, docs: list[dict[str, Any]]) -> str:
    """The manifest's gate against the facts (manifest.refusals), as one stop's ``tried``; "" when it passes."""
    return ",".join(manifest.refusals(docs, _rows(ctx), _request(ctx)))


def _pack_checks(ctx: Ctx) -> filing_check.Checks:
    """The shared check's parts for this hand-over: its pack, the firm's examples, its document class."""
    kind = str(ctx.inputs().get("library_class") or "")
    return checks_mod.pack_checks(str(ctx.inputs()["pack"]), _examples(ctx), kind=kind)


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
    refused = _refused(ctx, made)
    if refused:
        return NeedHelp("manifest_refused", tried=refused[:200])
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
        if isinstance(first, NeedHelp) and first.stop_code in ("change_not_proven", "manifest_refused"):
            # One re-ask with what the proof or the manifest's gate refused; then the job ends could-not.
            return _attempt(ctx, "work-again", [{"code": first.stop_code, "say": first.tried}])
        return first
    except CostLimitReached:
        return NeedHelp("cost_limit")


def _verdict(ctx: Ctx, call_key: str, done: dict[str, Any]) -> second_read.Verdict:
    made = [{"name": f"made/{d['name']}", "sha256": d["sha256"], "size": d["size"]} for d in _bytes(done)]
    brief = CHECK_BRIEF + "\nThe request, word for word:\n" + _request(ctx).strip() + "\n"
    # Every entry, an already filed one too (its bytes in delivered/ under the name the facts give), so a part of
    # the request no entry does is seen and named left_undone: completeness is this read's, never code's.
    names = {str(r["id"]): r.get("name") for r in _rows(ctx)}
    shown = [{"needs": d.get("needs") or ["(a change the request's own words asked for)"], "is": d.get("is"),
              "document": d.get("name") or names.get(str(d.get("id")))} for d in done["documents"]]  # fmt: skip
    brief += "\nEverything the work says it does for the request, each with the document that does it (made/ or "
    brief += "delivered/); any part of the request not on this list, or not done by its document, is left_undone:\n"
    brief += json.dumps(shown) + "\n"
    before = [{"document": r.get("name"), "delivered_before_this_request": bool(r.get("delivered_before"))
               or r.get("from") == manifest.BEFORE, "changed_for_this_request_since": "sha256_before" in r}
              for r in _rows(ctx)]  # fmt: skip
    if before:
        brief += "\nThe documents on the matter for this thread (in delivered/ as they are now; one changed since its "
        brief += "delivery has its delivered bytes in before/):\n" + json.dumps(before) + "\n"
    if done["answer"]:
        brief += "\nThe work answers a question too; its sentences, each with its quote, file and page:\n"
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


def _bytes(done: dict[str, Any]) -> list[dict[str, Any]]:
    """The manifest entries that carry bytes made here (an already filed one carries none)."""
    return [d for d in done["documents"] if d.get("sha256")]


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
    if done["answer"]:
        # An answer, alone or beside documents: every quote found on its page.
        sentences = [Sentence(**s) for s in done["answer"]]
        found = answer_mod.check(sentences, _request(ctx), _page_text(ctx))
        if found:
            return NeedHelp("answer_not_found", tried=",".join(sorted({f["code"] for f in found}))[:200])
    if not done["documents"] and done["form"] == "answer":
        return Done(done)
    made = _bytes(done)
    docs = [
        filing_check.Document(
            name=d["name"],
            data=ctx.kept({"name": d["name"], "sha256": d["sha256"], "size": d["size"]}),
            matter=matter,
            revises=str(d.get("revises") or ""),
        )
        for d in made
    ]
    handed = frozenset(_delivered(ctx)) or None
    checks = _pack_checks(ctx)
    found = filing_check.check(docs, matter=matter, handed_files=handed, checks=checks) if docs else []
    if found:
        return NeedHelp("check_blocked", tried=",".join(sorted({f["code"] for f in found}))[:200])
    # Filed as checked: each document's ready bytes (the filing scrub), kept, never the raw ones.
    ready: dict[int, dict[str, Any]] = {}
    for d, doc in zip(made, docs):
        scrubbed = filing_check.ready(doc, checks)
        ready[id(d)] = d if scrubbed.data == doc.data else {**d, **ctx.keep(d["name"], scrubbed.data)}
    # One document per document on the bytes actually filed (two scrubbed to the same bytes are one), and the
    # gate again on them: file() never files on the work step's word alone.
    filed: list[dict[str, Any]] = [ready.get(id(d)) or d for d in done["documents"]]
    kept = manifest.merged(filed)
    refused = _refused(ctx, kept)
    if refused:
        return NeedHelp("manifest_refused", tried=refused[:200])
    # The allow-list ``file`` holds every filing to: the shas this check read and readied, and no other.
    proved = sorted({str(d["sha256"]) for d in kept if d.get("sha256")})
    return Done({**done, "documents": kept, "proved_sha256": proved})


def file(ctx: Ctx) -> Outcome:
    """Each entry not already on the matter at its sha, filed once (``manifest.plan``); the rest listed for the
    one reply. Only a sha code_check proved is ever filed."""
    done = ctx.result_of("code_check")
    matter = ctx.inputs()["matter"]
    proved = set(done.get("proved_sha256") or [])
    to_file, listed = manifest.plan(done["documents"], _rows(ctx))
    if any(d.get("sha256") not in proved for d in to_file):
        return NeedHelp("check_blocked", tried="not_proved")
    for doc in to_file:
        payload = {"name": doc["name"], "sha256": doc["sha256"], "size": doc["size"], "matter": matter}
        if doc.get("revises"):
            payload["revises"] = doc["revises"]  # a new version of that file, in place
        # Keyed by the entry's place in the manifest, so a second sitting files only what the first did not.
        ctx.effect(f"file_document:{done['documents'].index(doc)}", matter, payload)
    digest = hashlib.sha256(json.dumps(done["answer"], sort_keys=True).encode()).hexdigest()
    shown = [{"file_id": r["id"], "name": r.get("name"), "bytes": r.get("bytes"), "sha256": r.get("sha256_now")}
             for r in listed]  # fmt: skip
    return Done({"form": done["form"], "filed": len(to_file), "listed": shown, "answer_sha256": digest})


STEPS = {"gather": gather, "work": work, "check": check, "code_check": code_check, "file": file}

__all__ = ["CHECK_BRIEF", "STEPS", "WORK_BRIEF"]
