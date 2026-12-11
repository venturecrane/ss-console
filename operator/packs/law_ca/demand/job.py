"""A policy-limits demand and its records gap audit: the law pack's ``demand_letter`` kind.

The shared document job (documents/job.py) drafts, checks and holds the letter as it does every drafting
kind: one agent drafts on the firm's base after its finished example, a separate agent checks, code's own
findings get one revision and then hold. What this kind adds, all code:

- the steps before the draft (packs/law_ca/demand/steps.py): the lay-out's decisions read, pages with no text
  transcribed, the wall on what was transcribed, two reads of the bills and code's agreement of them, notes
  on a large file, and the gap audit;
- the runs read only what the wall kept, never the matter's whole file (``reads``), and the variant's own
  library slot (``demand_letter.pre_suit`` or ``demand_letter.litigation``);
- every draft and revision has the record's fields written in by code (packs/law_ca/demand/fill.py) before
  anything reads it, so the checker and code's own checks see the letter as it will be filed;
- code's checks before filing (packs/law_ca/demand/checks.py), each a hold of the kind's own;
- the coverage path: code's Coverage Posture Report, one check run that may only stop it, then filed;
- the filing: each document under the name code gave it, with its role (demand, gap_audit,
  attorney_notes, coverage_report) for the reply the seat writes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca import wordxml
from packs.law_ca.chronology import common
from packs.law_ca.demand import bills, briefs, checks, fill, steps
from packs.law_ca.discovery import companion
from packs.law_ca.documents import briefs as general, code_checks
from packs.law_ca.documents import job as documents
from workrunner.api import Ctx, Done, KeptRef, NeedHelp, Outcome

KIND = "demand_letter"
COVERAGE_DISPUTED = "coverage_disputed"
FILL_UNREADABLE = "fill_unreadable"
LEAD = (
    "An independent check of this first draft, and code's own reading of what it filled in, noted the points "
    "below. Each is for the attorney to look at before the demand is sent."
)
#: The role each filed document carries, by the name code gave it (the lay-out's ``names``).
ROLES = ("demand", "gap_audit", "attorney_notes", "coverage_report")


def _slot(ctx: Ctx) -> dict[str, str]:
    return {"matter": str(ctx.inputs()["matter"]), "slot": f"{KIND}.{ctx.result_of('layout')['variant']}"}


def _matter_json(ctx: Ctx) -> dict[str, Any]:
    """What code decided, as the drafter and the checker read it (matter.json)."""
    laid, read = ctx.result_of("layout"), ctx.result_of("bills")
    return {
        "variant": laid["variant"], "drafting_date": laid["today"], "file_pulled_on": laid["pulled_on"], "premise_facts": laid["premise_facts"],
        "bills_table": bills.table(read["charges"]), "bills_total": bills.money(bills.total(read["charges"])),
        "tokens": fill.TOKENS, "letter_file": laid["names"]["demand"],
    }  # fmt: skip


def reads(ctx: Ctx) -> list[Any]:
    """What a draft or check run reads: the kept documents, the notes, code's decisions, the variant's base and
    examples, the rules. Never the matter's raw files: some are behind the privilege wall."""
    slot = _slot(ctx)
    out = steps.doc_reads(ctx.result_of("wall"))
    out += list(ctx.result_of("notes")["notes"])
    out.append(common.ref(common.keep_json(ctx, "matter.json", _matter_json(ctx)), "matter.json"))
    out += [
        {"source": "firm_base", "query": slot, "as": "base"},
        {"source": "examples", "query": slot, "as": "examples"},
        {"source": "rules", "query": {"matter": slot["matter"]}, "as": "rules.txt"},
    ]
    return out


class DemandJob(documents.Job):
    """The shared document job with the demand's own steps, reads, fill, checks and filing."""

    def __init__(self, spec: documents.Spec, kind_dir: Path) -> None:
        super().__init__(spec, kind_dir)
        self.steps.update(
            layout=steps.layout_step, transcribe=steps.transcribe_step, wall=steps.wall_step,
            bills=steps.bills_step, notes=steps.notes_step, gap=steps.gap_step,
        )  # fmt: skip

    def _path(self, ctx: Ctx) -> str:
        return str(ctx.result_of("layout")["path"])

    def _library(self, ctx: Ctx) -> Outcome:
        """The variant's slot must hold a base or a finished example (the newest is then the base, the document
        job's own rule, ``documents.library_empty``); else the demand is held for SMD before any paid run, never
        asked of the firm. Nothing to hold on the other paths."""
        if self._path(ctx) != "demand":
            return Done({"skipped": self._path(ctx)})
        held = ctx.read("library", _slot(ctx))
        base, examples = int(held.get("base") or 0), int(held.get("examples") or 0)
        if documents.library_empty(base, examples):
            return documents.held_for_library(f"its slot {_slot(ctx)['slot']}")
        return Done({"base": base, "examples": examples})

    def _draft(
        self,
        ctx: Ctx,
        call_key: str = "draft",
        findings: list[dict[str, Any]] | None = None,
        earlier: list[dict[str, Any]] | None = None,
    ) -> Outcome:
        """The shared draft run, then code writes the record's fields into what it made."""
        if self._path(ctx) != "demand":
            return Done({"skipped": self._path(ctx), "documents": [], "result": {"documents": []}})
        drafted = super()._draft(ctx, call_key, findings, earlier)
        return self._filled(ctx, drafted.result) if isinstance(drafted, Done) else drafted

    def _filled(self, ctx: Ctx, drafted: dict[str, Any]) -> Outcome:
        laid = ctx.result_of("layout")
        values = dict(laid["record"])
        docs, report = [], None
        name = laid["names"]["demand"]
        for doc in drafted["documents"]:
            if doc["name"] != name:
                continue  # only the letter goes on: any other file the drafter made had none of code's checks
            try:
                data, report = fill.fill(ctx.kept(_ref(doc)), values)
            except (wordxml.WordError, RuntimeError) as exc:
                return NeedHelp(FILL_UNREADABLE, tried=str(exc)[:300])
            docs.append({**dict(ctx.keep(doc["name"], data)), **{k: v for k, v in doc.items() if k not in ("sha256", "size")}})  # fmt: skip
        notes = [_note("record_field_blank", fill.FIELD_WORDS[f]) for f in (report or {}).get("blank") or []]
        notes += [_note("bill_amount_disputed", _charge(r)) for r in ctx.result_of("bills")["charges"] if not r["agreed"]]  # fmt: skip
        result = dict(drafted["result"])
        result["documents"] = [
            d for d in result.get("documents") or [] if isinstance(d, dict) and d.get("file") == name
        ]
        return Done({**drafted, "result": result, "documents": docs, "fill": report, "code_notes": notes})

    def _code(self, ctx: Ctx, drafted: dict[str, Any]) -> list[dict[str, Any]]:
        """The shared job's own findings, and the demand's (packs/law_ca/demand/checks.py)."""
        found = super()._code(ctx, drafted)
        if self._path(ctx) != "demand":
            return found
        laid, read = ctx.result_of("layout"), ctx.result_of("bills")
        name = laid["names"]["demand"]
        letter = next((d for d in drafted["documents"] if d["name"] == name), None)
        made = {d["name"] for d in drafted["documents"]}
        found += checks.deliverable_findings(made, [name])
        found += checks.gap_findings(ctx.result_of("gap")["rows"], read["charges"])
        if letter is None:
            return found
        paras = code_checks.paragraphs(ctx.kept(_ref(letter))) or []
        text = "\n".join(paras)
        kept = [ctx.kept(d["ref"]).decode("utf-8", "replace") for d in ctx.result_of("wall")["docs"]]
        names = [str(d["name"]) for d in ctx.result_of("wall")["docs"]] + [str(w.get("name")) for w in ctx.result_of("wall")["walled"]]  # fmt: skip
        found += checks.token_findings(name, drafted.get("fill") or {"missing": list(fill.TOKENS.values())}, text)
        found += checks.amount_findings(name, text, read["charges"], str(laid["record"]["figure"]), kept)
        found += checks.walled_findings(name, text, steps.walled_texts(ctx, ctx.result_of("wall")), kept, names)
        found += checks.system_findings(name, paras)
        return found

    def _check(self, ctx: Ctx) -> Outcome:
        path = self._path(ctx)
        if path == "coverage":
            return self._coverage(ctx)
        if path == "gap_only":
            return Done({"documents": [], "findings": [], "noted": []})
        return super()._check(ctx)

    def _coverage(self, ctx: Ctx) -> Outcome:
        """One check run that may only stop the report; the report itself is code's, filed as written."""
        laid = ctx.result_of("layout")
        reads = [common.ref(laid["coverage"], "report.md"), *steps.doc_reads(ctx.result_of("wall"))]
        reply = ctx.work("coverage-check", briefs.COVERAGE_CHECK, reads=reads, timeout_s=steps.RUN_TIMEOUT_S)
        verdict = common.json_out(ctx, reply, "check.json")
        if not isinstance(verdict, dict) or not isinstance(verdict.get("disputed"), bool):
            return NeedHelp(steps.WORK_FAILED, tried=f"coverage-check: {reply.get('error_code') or 'no check.json'}")
        if verdict["disputed"]:
            lines = [str(x.get("why") or "") for x in verdict.get("lines") or [] if isinstance(x, dict)]
            return NeedHelp(COVERAGE_DISPUTED, tried="; ".join(lines)[:300])
        md = ctx.kept(laid["coverage"]).decode("utf-8")
        doc = dict(ctx.keep(laid["names"]["coverage_report"], companion.plain(md_paragraphs(md))))
        return Done({"documents": [doc], "findings": [], "noted": []})

    def _file(self, ctx: Ctx) -> Outcome:
        """Each document once, under the name code gave it and with its role; the gap audit beside the letter."""
        laid, checked = ctx.result_of("layout"), ctx.result_of("check")
        names = laid["names"]
        gap_doc = ctx.result_of("gap")["document"]
        docs = [*checked["documents"], *([gap_doc] if gap_doc else [])]
        matter = str(ctx.inputs()["matter"])
        for i, doc in enumerate(docs):
            name = names["attorney_notes"] if doc["name"] == companion.NAME else doc["name"]
            role = next((r for r in ROLES if names.get(r) == name), None)
            payload = {"name": name, "sha256": doc["sha256"], "size": doc["size"], "matter": matter}
            ctx.effect(f"file_document:{i}", matter, {**payload, **({"role": role} if role else {})})
        return Done({"filed": len(docs), "path": laid["path"], "noted": len(checked.get("noted") or [])})


def _ref(doc: dict[str, Any]) -> KeptRef:
    """A kept document as the runner reads it back: its name, sha256 and size only."""
    return {"name": doc["name"], "sha256": doc["sha256"], "size": doc["size"]}


def _note(code: str, detail: str) -> dict[str, Any]:
    return {"file": None, "request": None, "code": code, "rule": None, "detail": detail}


def _charge(row: dict[str, Any]) -> str:
    said = f" (the reads gave {', '.join(row['said'])})" if row.get("said") else ""
    return f"{row['provider']}, {row['from']}, in {row['file']}{said}."


def md_paragraphs(md: str) -> list[tuple[str, bool]]:
    """Code's markdown report as plain paragraphs: a heading bold, a table row as its cells joined."""
    out: list[tuple[str, bool]] = []
    for line in md.splitlines():
        text = line.strip()
        if not text or set(text) <= set("|-: "):
            continue
        if text.startswith("#"):
            out.append((text.lstrip("#").strip(), True))
        elif text.startswith("|"):
            out.append(("; ".join(c.strip() for c in text.strip("|").split("|")), False))
        else:
            out.append((text.removeprefix("- ").replace("**", ""), False))
    return out


def spec() -> documents.Spec:
    """The kind's Spec: its own briefs, reads, hold codes and note."""

    return documents.Spec(
        draft_brief=briefs.draft,
        check_brief=briefs.check,
        checker_codes=general.CHECKER_CODES,
        need_codes=("example_needed",),
        numbered=False,
        exhibits=False,
        code_codes=(*checks.HOLD, "record_field_blank", "bill_amount_disputed"),
        hold_codes=checks.HOLD,
        reads=reads,
        examples_query=_slot,
        note_lead=LEAD,
    )
