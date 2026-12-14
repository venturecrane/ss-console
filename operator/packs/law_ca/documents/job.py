"""One document job, the same for every drafting kind: one agent drafts, a separate agent checks, code files.

``library`` is code and costs nothing: with no accepted base or no accepted
finished example of this kind in the firm's Document Library, the job asks the
firm for one before any paid work (the firm's own format and voice come only
from its library).

``draft`` is one work run on the matter as code prepared it once for the job (documents/prepared.py: each
file's text page by page, the served requests, a tool that serves any other page; never the raw folder), the
firm's base and examples, its rules and the request. It leaves Word files and result.json, which cites the
pages each statement rests on; a ``need`` in result.json becomes the kind's declared question. ``check`` is a
separate run that sees only the pages the draft cites, the rules, the base, the examples and the draft
documents, never the drafter's result.json, and returns a verdict per document. Every run names its model
(documents/models.py). Findings
get one revision with the findings in the brief and one more check. What the
recheck still finds is advice: it is filed with the documents as one note,
"Check before serving.docx", that code writes (discovery/companion.py) in the
kind's own sentences (its notes.toml). The job is held only on what code
verifies itself: an exhibit a document names that was never made. ``file``
stages one filing per document and the note. Code checks nothing about what the
agents read: the record, the cost limit, filing once and the reply are the
runner's.

When a draft or revision run fails, the runner may have a second agent look (``work_failed`` is marked
``second = true``): it sends the step back with a note for the drafter, which reaches the drafter's briefs
only, never a check's (documents/second_look.py), and the rerun is never filed naming fewer documents,
requests or exhibits than the run it replaced (``shorter_than_held``). What code itself holds (``HOLD``)
gets one more code-written revision from its own findings before the job is held; no agent is asked.

A revision (input ``revise`` true) takes its own path for ``draft`` and ``check`` (documents/revise/flow.py):
the agent proposes changes as values, code writes them into the firm's own files and proves nothing else
moved, a separate checker sees only the changed parts, and there is no redraft. ``file`` is shared: each
revised document is filed with ``revises`` naming the delivered file, so the receiver files it as a new
version in place. The note is filed with ``role`` ``attorney_notes`` either way.

What differs between kinds is a ``Spec``: its briefs, the codes its checker is
offered, the questions it may ask, and whether its documents carry numbered
requests (each must then get a verdict) and exhibits. Each kind's plugin.py is
its Spec and nothing else.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from records_contract import file_marks

from packs.law_ca.discovery import companion
from packs.law_ca.discovery import exhibits as draft_exhibits
from packs.law_ca.documents import (
    briefs,
    chosen,
    code_checks,
    fill,
    format_apply,
    format_check,
    format_strict,
    format_tie,
    forms_step,
    levers,
    models,
    planned,
    prepared,
    reference,
    second_look,
    subkinds,
    verdicts,
)
from packs.law_ca.documents.voice_note import with_voice
from packs.law_ca.documents.revise import exhibits as revise_exhibits
from packs.law_ca.documents.revise import flow as revise_flow
from workrunner.api import MAX_KEPT_BYTES, Ask, CheckVerdict, Ctx, Done, KeptRef, NeedHelp, Outcome, Retry

# One run's time limit. A matter's whole file is read in one run, so it is generous; the cost cap
# bounds a run that wanders.
RUN_TIMEOUT_S = 3600
#: Every agent run a first draft's step may make, by its call key. A step's time limit in kind.toml covers
#: all of them at RUN_TIMEOUT_S each and STEP_MARGIN_S of code's own work besides (cutting exhibits, reads):
#: a step stopped by its limit loses what its run spent (review 2, R2-8). tests/test_step_time_limits.py
#: holds each kind's limits to this and to the revision path's own (documents/revise/flow.py).
DRAFT_RUNS = ("draft", "draft-exhibits")
CHECK_RUNS = ("check", "redraft", "redraft-exhibits", "recheck", "holdfix", "holdfix-exhibits")
STEP_MARGIN_S = 1800
#: A delivered file the firm changed after the revision read it: nothing is filed (declared in kind.toml).
DELIVERED_CHANGED = "revise_delivered_changed"
#: The most of a reviewer's own words one finding carries back to the drafter (documents/verdicts.py).
SAY_MAX = verdicts.SAY_MAX
#: A finding the checker names by any other word is kept as this (documents/verdicts.py).
UNCLASSIFIED = verdicts.UNCLASSIFIED

#: The stops a held draft may end on (``_filed_with_note``), in the order it picks among its holds; the kind's
#: own hold codes follow (Spec.stop_order). A hold none of them names stops on DRAFT_CHECK_FAILED. Spec.stops
#: is the subset a kind can reach, and every one of those is declared in the kind's [stops] (an undeclared stop
#: is a kind defect at run time: workrunner/core/help.py); tests/test_kind_stops_declared.py holds every kind.
SHARED_STOPS = ("markup_in_text", "internal_id_in_text", file_marks.CODE, "placeholder_in_paper", format_check.CODE)
DRAFT_CHECK_FAILED = "draft_check_failed"
#: The codes ``Job._code`` gives on every kind's draft, whatever its Spec (code_checks and reference.py).
GENERAL_CODES = (
    "markup_in_text",
    "internal_id_in_text",
    file_marks.CODE,
    format_check.CODE,
    format_strict.NO_EXAMPLE_OF_ITS_TYPE,
)

DraftBrief = Callable[..., str]
CheckBrief = Callable[..., str]
#: (ask, answers, [the order's lines, for a planned kind,] listed, documents, read) -> code's own findings on a
#: first draft's documents
CodeCheck = Callable[..., list[dict[str, Any]]]


@dataclass(frozen=True)
class Spec:
    """What one drafting kind is: its words to the agents and the shape of its documents."""

    draft_brief: DraftBrief  # (ask=, answers=, findings=) -> the drafter's task
    check_brief: CheckBrief  # (documents=) -> the checker's task
    checker_codes: tuple[str, ...]
    need_codes: tuple[str, ...]  # the questions a draft may stop on; each declared in kind.toml
    numbered: bool  # its documents list numbered requests, and the check gives each a verdict
    exhibits: bool  # its documents may name exhibit files the draft makes
    counted: bool = False  # result.json states the count of requests asked for and written (code_checks)
    code_check: CodeCheck | None = None  # the kind's own code checks of what it made, beside the general ones
    code_codes: tuple[str, ...] = ()  # every code ``code_check`` and ``page_check`` may give
    # The kind's check of each value its documents state against the matter page result.json cites for it
    # (documents/cited.py): (ctx, listed, documents, read) -> findings. Its codes are in code_codes.
    page_check: Callable[..., list[dict[str, Any]]] | None = None
    # The kind's own codes that hold a draft, beside code_checks.HOLD; each also a declared stop of the kind.
    hold_codes: tuple[str, ...] = ()
    # What every run of the kind reads, when it is not the matter's whole file (_inputs): a kind whose runs
    # may see only some of the matter's files (the demand: never one behind the privilege wall).
    reads: Callable[[Ctx], list[Any]] | None = None
    # The query a kind's examples are read with, when they are not the matter's whole set: a kind whose firm
    # keeps examples apart by a choice its job makes (the demand: its variant's library slot). The writer, both
    # format checks and the briefs all read the same examples.
    examples_query: Callable[[Ctx], dict[str, Any]] | None = None
    # The note's opening sentence (companion.LEAD unless the kind says its own).
    note_lead: str = companion.LEAD
    # The kind plans its request before drafting (documents/planned.py): its kind.toml declares the order steps,
    # the drafter is told the plan, each document is named for its party and every line must have its document.
    planned: bool = False
    # Its documents answer papers served on the client (discovery responses): a request that names no kind of set
    # is held to the format of the kinds the matter served, never of every kind the firm keeps an example of.
    answers_served: bool = False
    # The kind fills the court's form interrogatories for its form lines (documents/forms_step.py): its
    # kind.toml declares the ``forms`` step and the form question, and the note gets one section per form.
    forms: bool = False

    @property
    def held(self) -> tuple[str, ...]:
        """Every code that keeps a draft from being filed: code_checks.HOLD and the kind's own."""
        return (*code_checks.HOLD, *self.hold_codes)

    @property
    def given(self) -> tuple[str, ...]:
        """Every code ``Job._code`` can give on this kind's draft: the general checks, and each one its Spec turns on."""
        # An exhibit kind's own check, and what code noted of the exhibits it cut (never held).
        exhibit = ("exhibit_not_made", *draft_exhibits.CODES) if self.exhibits else ()
        counted = ("count_short",) if self.counted else ()
        plan = (planned.NOT_FOLLOWED,) if self.planned else ()
        return tuple(dict.fromkeys((*GENERAL_CODES, *exhibit, *counted, *plan, *self.code_codes)))

    @property
    def stop_order(self) -> tuple[str, ...]:
        """The order a held draft's stop is picked in: the shared stops, then the kind's own hold codes."""
        return tuple(dict.fromkeys((*SHARED_STOPS, *self.hold_codes)))

    @property
    def stops(self) -> tuple[str, ...]:
        """Every stop a held draft of this kind can end on; each must be declared in its kind.toml [stops]."""
        held = [c for c in self.given if c in self.held]
        reached = tuple(c for c in self.stop_order if c in held)
        unnamed = (DRAFT_CHECK_FAILED,) if any(c not in self.stop_order for c in held) else ()
        return (*reached, *unnamed)

    @property
    def note_codes(self) -> tuple[str, ...]:
        """Every code a filed draft's note can carry; each has its sentence in the kind's notes.toml, but a settled
        format tie's, which every kind shares (notes_of)."""
        counted = ("count_short",) if self.counted else ()
        forms = (*(forms_step.NOTE_CODES if self.forms else ()), *((planned.ORDER_NOTE,) if self.planned else ()))
        return tuple(
            dict.fromkeys((*self.checker_codes, *counted, *self.code_codes, *forms, UNCLASSIFIED, format_tie.NOTE))
        )


def general(kind: briefs.Kind) -> Spec:
    """The Spec of a kind with no numbered requests and no exhibits: the short general task (documents/briefs.py)."""
    return Spec(
        draft_brief=partial(briefs.draft, kind),
        check_brief=partial(briefs.check, kind),
        checker_codes=briefs.CHECKER_CODES,
        need_codes=("example_needed", *kind.questions),
        numbered=False,
        exhibits=False,
        counted=kind.counted,
    )


def notes_of(kind_dir: Path) -> dict[str, str]:
    """The kind's sentence for each note code, as the note says it (notes.toml, beside kind.toml), and the one
    every kind shares: a format tie code settled (format_tie.NOTE)."""
    raw = tomllib.loads((kind_dir / "notes.toml").read_text(encoding="utf-8"))
    return {format_tie.NOTE: format_tie.NOTE_TEXT, **{code: entry["text"] for code, entry in raw["notes"].items()}}


def _tie_notes(
    documents: list[dict[str, Any]], read: Callable[[dict[str, Any]], bytes], refs: Any
) -> list[dict[str, Any]]:
    """Each format tie code settled for a made Word file (its own reference, reference.py), as a line of the note
    to the attorney under that file: the property, the role and the rule followed (format_tie.why)."""
    out: list[dict[str, Any]] = []
    for d in documents:
        if not str(d.get("name", "")).lower().endswith(".docx") or companion.is_note(str(d["name"])):
            continue
        data = read(d)
        decided = refs.of(data).firm.decided if data else ()
        out += [{"code": format_tie.NOTE, "file": d["name"], "detail": line} for line in format_tie.why(decided)]
    return out


def _revising(ctx: Ctx) -> bool:
    return ctx.inputs().get("revise") is True


def _inputs(ctx: Ctx) -> list[dict[str, Any]]:
    """What every run reads of the firm's library: named sources the Doorway gives as paths, laid out by the
    runner. The matter itself is never laid out raw: each run is handed the prepared set (prepared.py)."""
    matter = {"matter": ctx.inputs()["matter"]}
    reads = [
        {"source": "firm_base", "query": matter, "as": "base"},
        {"source": "examples", "query": matter, "as": "examples"},
        {"source": "rules", "query": matter, "as": "rules.txt"},
    ]
    return reads


def _json_file(ctx: Ctx, reply: dict[str, Any], name: str) -> dict[str, Any] | None:
    ref = next((f for f in reply.get("files") or [] if f.get("name") == name), None)
    if ref is None:
        return None
    try:
        value = json.loads(ctx.kept(ref))
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _kept(doc: dict[str, Any], name: str) -> KeptRef:
    """A kept document as a work read under ``name``: its reference only, never what the job adds to it."""
    return {"name": name, "sha256": doc["sha256"], "size": doc["size"]}


def _readable(ctx: Ctx, doc: dict[str, Any]) -> bytes:
    """A made file's bytes for code's own markup check, or b"" when a step may not read it whole.

    A step reads a kept file of at most MAX_KEPT_BYTES (a work file may be far larger: a brief with its
    photographs embedded). Such a document is not checked for markup at all, rather than failing the check
    and the filing on every attempt; a refused read is no finding either, never a crash.
    """
    if int(doc.get("size") or 0) > MAX_KEPT_BYTES:
        return b""
    try:
        return ctx.kept(_kept(doc, doc["name"]))
    except Exception:  # noqa: BLE001 - a read the runner refused: this check finds nothing, the job goes on
        return b""


def _scrubbed(ctx: Ctx, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each made Word file as it is filed: what of ours code can fix (records_contract.file_marks.scrub: the
    properties python-docx writes, a drawing's name, the role styles' old names) fixed and kept anew; a file
    with nothing to fix, or one a step may not read whole, is the same reference."""
    out = []
    for d in documents:
        data = _readable(ctx, d) if file_marks.is_office(str(d.get("name", ""))) else b""
        clean = file_marks.scrub(data) if data else data
        out.append({**d, **dict(ctx.keep(d["name"], clean))} if clean != data else d)
    return out


def _listed(result: dict[str, Any]) -> list[dict[str, Any]]:
    """result.json's documents, each with a file name that is a string; any other entry names nothing."""
    documents = result.get("documents")
    listed = documents if isinstance(documents, list) else []
    return [d for d in listed if isinstance(d, dict) and isinstance(d.get("file"), str) and d["file"]]


_names = verdicts.names


def _exhibits(result: dict[str, Any]) -> list[str]:
    """Every exhibit the documents name (its letter or number), in result.json's own order."""
    named = [x for d in _listed(result) for x in _names(d.get("exhibits")) or []]
    return list(dict.fromkeys(named))


def _missing_exhibits(drafted: dict[str, Any]) -> list[dict[str, Any]]:
    """Code's own check after a draft: every exhibit the documents name was cut by code."""
    return [
        {"file": name, "request": None, "code": "exhibit_not_made", "rule": None}
        for name in draft_exhibits.missing(drafted, _exhibits(drafted["result"]))
    ]


def _unchecked(drafted: dict[str, Any]) -> list[dict[str, Any]]:
    """What the note says when the check gave no usable verdict: each document was not checked."""
    return [
        {"file": d["file"], "request": None, "code": "could_not_read", "rule": None} for d in _listed(drafted["result"])
    ]


def _rules_text(ctx: Ctx) -> str:
    """rules.txt as the runs read it, for a broken rule's own words in the note; "" when it cannot be read."""
    try:
        found = ctx.read("rules", {"matter": ctx.inputs()["matter"]})
        return Path(str(found["path"])).read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001 - a refused read or an unreadable file: the note gives the rule's number alone
        return ""


def _layout(ctx: Ctx) -> file_marks.Layout | None:
    """The job's own record of the matter files it laid out (seat_calls ``pull_matter``), or None."""
    try:
        return file_marks.read_layout(Path(str(ctx.read("matter_files", {"matter": ctx.inputs()["matter"]})["path"])))
    except Exception:  # noqa: BLE001 - a refused read: no record, so no laid name is held
        return None


def asks_for_library(base: int, examples: int) -> bool:
    """Whether a job must ask the firm before any paid work: only when it holds neither an accepted base nor a
    finished example of the kind. An example alone is the firm's own document, and the newest is the base."""
    return base == 0 and examples == 0


def _examples_dir(ctx: Ctx, spec: Spec | None = None) -> Path | None:
    """The firm's examples folder as the runs read it (the kind's own query where it has one), or None when the
    read is refused."""
    try:
        query = spec.examples_query(ctx) if spec is not None and spec.examples_query else None
        return Path(str(ctx.read("examples", query or {"matter": ctx.inputs()["matter"]})["path"]))
    except Exception:  # noqa: BLE001 - a refused read: no reference, so no formatting finding
        return None


def _example_names(ctx: Ctx, spec: Spec | None = None) -> list[str]:
    """The firm's examples by file name, as the briefs list them; where the workspace chose them for the job's
    attorney (documents/chosen.py), the attorney is named first, so the brief says whose they are."""
    folder = _examples_dir(ctx, spec)
    try:
        names = sorted(p.name for p in folder.iterdir() if p.suffix.lower() == ".docx") if folder else []
    except OSError:
        return []
    whose = chosen.attorney_words(chosen.read(folder))
    return [f"chosen for {whose}, their own where they have them and the firm's where not", *names] if whose else names


def _example_texts(ctx: Ctx, spec: Spec | None = None) -> dict[str, str]:
    """Each of the firm's examples by file name, as its paragraphs' text (one per line); {} when none is readable."""
    folder = _examples_dir(ctx, spec)
    paths = sorted(folder.glob("*.docx")) if folder and folder.is_dir() else []
    return {p.name: "\n".join(code_checks.paragraphs(p.read_bytes()) or []) for p in paths}


def filed_documents(names: Iterable[str]) -> list[str]:
    """The files a drafted job files as its documents: its Word files, never a note to the attorney under any
    name a job has filed one (companion.is_note), which code makes. The format proof scores the same files
    (workrunner_adapters/format_proof.py)."""
    return [n for n in names if n.lower().endswith(".docx") and not companion.is_note(n)]


def _held(ctx: Ctx, code: str, tried: str, findings: list[dict[str, Any]]) -> Outcome:
    """Help, with the findings kept so a report of a held job can read them."""
    ctx.save({"findings": findings})
    return NeedHelp(code, tried=tried)


class Job:
    """The four steps for one kind, from its Spec and its folder (where its notes.toml is)."""

    def __init__(self, spec: Spec, kind_dir: Path) -> None:
        self.spec = spec
        self.kind_dir = kind_dir
        self.notes = notes_of(kind_dir)
        self.steps: dict[str, Callable[[Ctx], Outcome]] = {
            "library": self._library,
            "draft": self._draft,
            "check": self._check,
            "file": self._file,
        }
        if spec.planned:
            self.steps[planned.INDEX] = planned.index_step
            self.steps[planned.ORDER] = partial(planned.order_step, kind=kind_dir.name)
        if spec.forms:
            self.steps[forms_step.FORMS] = partial(forms_step.step, kind_dir=kind_dir)

    def run_step(self, step_id: str, ctx: Ctx) -> Outcome:
        if ctx.should_pause():
            return Retry()
        if self.spec.forms and _revising(ctx) and step_id in ("draft", "check"):
            # A filed form is never changed by a revision: SMD makes that change by hand (forms_step.py).
            matter = str(ctx.inputs()["matter"])
            stop = forms_step.revise_stop(ctx, revise_exhibits.deliveries(ctx, matter))
            if stop is not None:
                return stop
        if _revising(ctx) and step_id == "draft":
            return revise_flow.draft(ctx, self.kind_dir, self.spec.exhibits)  # changes as values, code writes them
        if _revising(ctx) and step_id == "check":
            return revise_flow.check(ctx, self.kind_dir, self.spec.exhibits)  # only the changed parts are checked
        return self.steps[step_id](ctx)

    def _plan(self, ctx: Ctx) -> list[planned.Line]:
        """The job's plan as the drafter makes it (documents/planned.py): its Word lines, never the court's form,
        which code fills (forms_step.py); [] for a kind that plans nothing or a job with no order."""
        return planned.word_lines(planned.of(ctx)) if self.spec.planned else []

    def _decided(self, ctx: Ctx) -> dict[str, Any]:
        """The order's lines, the court's form among them, for what the drafter is told and code's own check (the
        one home of which sets each party gets: documents/sets_decided.py); nothing for a kind that plans nothing."""
        return {"plan": planned.of(ctx)} if self.spec.planned else {}

    def _reads(self, ctx: Ctx, prep: dict[str, Any] | None) -> list[Any]:
        """What every draft run reads: the kind's own (Spec.reads), else the library and the prepared set."""
        return self.spec.reads(ctx) if self.spec.reads is not None else [*_inputs(ctx), *prepared.reads(prep or {})]

    def _marks(self, ctx: Ctx, prep: dict[str, Any] | None) -> bool:
        """Whether code fills the marks (fill.py): on the prepared set, unless the firm's switch says
        ``fill_marks: off`` (levers.py)."""
        return prep is not None and levers.marks_on(ctx)

    def _paragraphs(self, ctx: Ctx) -> dict[str, list[str]]:
        """The firm's base and examples by file, paragraph by paragraph: what a [[COPY]] mark copies (fill.py)."""
        try:
            base = Path(str(ctx.read("firm_base", {"matter": ctx.inputs()["matter"]})["path"]))
        except Exception:  # noqa: BLE001 - a refused read: no base paragraph is copied
            base = None
        folders = [f for f in (base, _examples_dir(ctx, self.spec)) if f is not None]
        return fill.library_paragraphs(folders)

    def _prepared(self, ctx: Ctx, call_key: str) -> dict[str, Any] | None:
        """The job's prepared set (prepared.py): made by the first draft, carried in its result for every later
        run; None for a kind that reads its own (Spec.reads)."""
        if self.spec.reads is not None:
            return None
        return prepared.build(ctx) if call_key == "draft" else prepared.of_job(ctx, ctx.result_of("draft"))

    def check_step(self, step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
        """The runner checks nothing about what an agent read: the independent check run is the check."""
        return CheckVerdict(ok=True)

    # -- the steps --------------------------------------------------------------------------------------

    def _library(self, ctx: Ctx) -> Outcome:
        """Code decides before any paid work: a kind with no accepted base and no finished example asks. With
        examples and no base, the newest example is laid out as the base (the firm's own document, so nobody is
        asked: workrunner_adapters/seat_calls.py ``op_library``)."""
        held = ctx.read("library", {"matter": ctx.inputs()["matter"]})
        base, examples = int(held.get("base") or 0), int(held.get("examples") or 0)
        forms: dict[str, Any] = {}
        if self.spec.forms:
            # A request that mentions the form and names no Word set leaves the Word check to the plan, which says
            # whether it wants Word sets at all; the forms step asks then, before any draft (forms_step.py).
            word, ready = forms_step.library(ctx, held)
            forms = {"forms_ready": ready, "word_checked": word}
            if not word:
                return Done({"base": base, "examples": examples, **forms})
        if asks_for_library(base, examples):
            return Ask("example_needed")
        # Every kind: the examples are the formatting's reference; split evenly on a role, it is SMD's call, unpaid.
        # Read per kind of set the request names (subkinds.asked): a split in a kind it does not ask for, or
        # between two kinds, is no split.
        # An even split is settled by one rule (format_tie.py) and recorded, never held. A request that names no
        # kind of set is voted on the kinds its matter served, where the kind answers served papers.
        refs, ask = format_check.references(_examples_dir(ctx, self.spec)), str(ctx.inputs().get("ask") or "")
        groups = subkinds.asked(ask, refs)
        firms = [format_check.firm_uses(group) for group in groups]
        if self.spec.answers_served and any(f.decided for f in firms) and not subkinds.named.named_set_types(ask):
            firms = [format_check.firm_uses(g) for g in subkinds.asked(ask, refs, subkinds.served_kinds(ctx))]
        for firm in firms:
            if firm.unsettled:
                return NeedHelp(format_check.UNSETTLED, tried=format_check.unsettled_why(firm)[:300])
        decided = sorted({d for f in firms for d in f.decided})
        return Done({"base": base, "examples": examples, **forms, **({"format_decided": decided} if decided else {})})

    def _references(self, ctx: Ctx) -> reference.References:
        """The firm's examples as laid out for the job, answered per document (reference.py)."""
        return reference.References(
            format_check.references(_examples_dir(ctx, self.spec)), format_strict.held(self.kind_dir)
        )

    def _answers(self, ctx: Ctx) -> dict[str, str]:
        """The firm's answers to the kind's questions it has answered."""
        found = {code: ctx.answer(code) for code in self.spec.need_codes}
        return {code: str(answer) for code, answer in found.items() if answer}

    def _draft(
        self,
        ctx: Ctx,
        call_key: str = "draft",
        findings: list[dict[str, Any]] | None = None,
        earlier: list[dict[str, Any]] | None = None,
    ) -> Outcome:
        if self.spec.forms and call_key == "draft" and forms_step.form_only(ctx):
            # Every line is the court's form, which code filled: nothing to draft, nothing spent.
            return Done(
                {"result": {"documents": []}, "documents": [], "usage_micros": 0, "skipped": forms_step.FORM_ONLY}
            )
        named = {"examples": _example_names(ctx, self.spec)}
        brief = self.spec.draft_brief(
            ask=ctx.inputs()["ask"], answers=self._answers(ctx), findings=findings or [], **named, **self._decided(ctx)
        ) + planned.brief(self._plan(ctx))
        second = ctx.second_note()  # the second agent's note, while its clearance is the step's newest
        brief = with_voice(
            second_look.with_note(brief, second), _examples_dir(ctx, self.spec)
        )  # whose voice (voice_note.py)
        prep = self._prepared(ctx, call_key)
        reads = self._reads(ctx, prep)
        if self._marks(ctx, prep):  # the paragraphs a [[COPY]] mark may name, numbered as code will copy them
            reads.append(dict(ctx.keep(fill.LIBRARY, fill.library_text(self._paragraphs(ctx)))))
        elif prep is not None:  # the firm's switch fill_marks: off: the drafter types them, as before
            brief = prepared.unmarked(brief)
        if findings:
            docs = ctx.result_of("draft")["documents"] if earlier is None else earlier
            reads += [_kept(doc, f"earlier/{doc['name']}") for doc in docs]
        held = second_look.held_counts(second, ctx.kept, _listed, _exhibits)
        reply = ctx.work(call_key, brief, reads=reads, timeout_s=RUN_TIMEOUT_S, model=models.of(call_key))
        drafted = self._drafted(ctx, reply, held, prep)
        if not self.spec.exhibits or not isinstance(drafted, Done):
            return drafted

        def again(more: str, extra: list[dict[str, Any]]) -> dict[str, Any]:
            """One small run that rewrites only the exhibit list code could not use (discovery/exhibits.py)."""
            more = second_look.with_note(more, second)
            key = f"{call_key}-exhibits"
            return ctx.work(key, more, reads=[*reads, *extra], timeout_s=RUN_TIMEOUT_S, model=models.of(key))

        # Code cuts the exhibits from the pages the draft named, and writes the index from what it cut.
        return draft_exhibits.stage(ctx, drafted.result, again)

    def _drafted(
        self,
        ctx: Ctx,
        reply: dict[str, Any],
        held: second_look.Counts | None = None,
        prep: dict[str, Any] | None = None,
    ) -> Outcome:
        """A draft run's reply as the step's result, or the question it needs, or help.

        The documents to file are every Word file the run made and every exhibit result.json names that it
        made. ``held``: what the run the second agent set aside named; a rerun naming less is held.
        """
        if not reply.get("ok"):
            return NeedHelp("work_failed", tried=str(reply.get("error_code") or "failed"))
        # A PDF left in the out folder is never filed (code cuts the exhibits), so one too large to keep is
        # no reason to stop: it is named in the note with any other.
        refused = [str(f.get("name") or "") for f in reply.get("files_refused") or []]
        if any(not (self.spec.exhibits and n.lower().endswith(".pdf")) for n in refused):
            return NeedHelp("work_failed", tried="output_not_stored")
        result = _json_file(ctx, reply, "result.json")
        if result is None:
            return NeedHelp("work_failed", tried="no result.json")
        need = result.get("need")
        if need in self.spec.need_codes and need != "example_needed" and self._plan(ctx):
            # Code planned who each set goes to: the firm is asked only for an example, so any other stop is SMD's.
            return NeedHelp("work_failed", tried=f"planned_draft_stopped:{need}")
        if need in self.spec.need_codes:
            return Ask(str(need))
        # A document of a numbered kind lists its request numbers: the check is held to a verdict on each,
        # so a document that lists none would pass with nothing checked.
        if self.spec.numbered and any(
            d.get("set_type") != "index" and not _names(d.get("requests")) for d in _listed(result)
        ):
            return NeedHelp("work_failed", tried="no_request_list")
        # Filed: the Word files result.json lists. A file it leaves out is never filed unchecked, a file named
        # as code's own note is code's to make, never the drafter's, and an exhibit is cut by code from the
        # pages result.json names (discovery/exhibits.py): a PDF the run left is never filed, only named.
        wanted = set(filed_documents(d["file"] for d in _listed(result)))
        left = {str(f.get("name")) for f in reply["files"]}
        if any(name not in left for name in wanted):
            return NeedHelp("work_failed", tried="listed_not_made")  # saved under another name: never one short
        less = second_look.shorter(second_look.counts(result, _listed, _exhibits), held)
        if less:
            return NeedHelp("shorter_than_held", tried=less)
        docs = [f for f in reply["files"] if f.get("name") in wanted]
        # Code types what is already written (served requests, the firm's own words), unless the firm says off.
        if prep is not None and self._marks(ctx, prep):
            docs = fill.documents(ctx, docs, _listed(result), prep, self._paragraphs(ctx), lambda d: _readable(ctx, d))
        plan = self._plan(ctx)
        if plan:  # each document named for its line's party and role (documents/planned.py)
            result, docs = planned.rename(result, docs, plan, lambda d: _readable(ctx, d), ctx.keep)
        # Code writes the firm's formatting by role, from its examples, before any check reads the draft:
        # formatting is code's (format_apply.py), never the drafter's to copy.
        refs = self._references(ctx)  # the one answer the writer and both checks take (reference.py)
        docs = format_apply.documents(docs, lambda d: _readable(ctx, d), ctx.keep, refs, MAX_KEPT_BYTES)
        out = {"result": result, "documents": docs, "usage_micros": reply.get("usage_micros", 0)}
        if prep is not None:
            out["prepared"] = prep  # every later run of the job reads this set, never the matter again
        choice = chosen.read(_examples_dir(ctx, self.spec))
        if choice:  # whose examples and rules, and each file's tier, as the workspace chose them
            out["examples_choice"] = choice
        fallback = reference.fallbacks(docs, lambda d: _readable(ctx, d), refs)
        if fallback:  # a document with no example of its own kind of set: the format check's alone
            out["format_fallback"] = fallback
        if self.spec.exhibits:
            out["unfiled_pdfs"] = sorted({n for n in left | set(refused) if n.lower().endswith(".pdf")})
        return Done(out)

    def _verdict(self, ctx: Ctx, call_key: str, drafted: dict[str, Any]) -> list[dict[str, Any]] | None:
        """Every finding across the documents ([] when all are clean), or None when the check is unreadable.

        Refused as unreadable: no check.json, a finding that is not an object, or a document of result.json
        with a numbered request that has no verdict.
        """
        reads = [*self._check_reads(ctx, drafted), *(_kept(d, f"draft/{d['name']}") for d in drafted["documents"])]
        wanted = _listed(drafted["result"])
        named = {"examples": _example_names(ctx, self.spec)}
        said = self.spec.check_brief(documents=wanted, **named) + planned.check_brief(self._plan(ctx))
        brief = with_voice(said, _examples_dir(ctx, self.spec))
        brief = prepared.check_brief(brief, levers.full_check(ctx))  # the firm's check_scope switch
        reply = ctx.work(call_key, brief, reads=reads, timeout_s=RUN_TIMEOUT_S, model=models.of(call_key))
        verdict = _json_file(ctx, reply, "check.json") if reply.get("ok") else None
        if verdict is None or not isinstance(verdict.get("documents"), list):
            return None
        entries = [d for d in verdict["documents"] if isinstance(d, dict)]
        if any(not isinstance(d.get("file"), str) for d in entries):
            return None
        got = {d["file"]: d for d in entries}
        findings = self._code(ctx, drafted)
        for want in wanted:
            if want["file"] not in got:
                return None  # a listed document the check never covered: not clean, unchecked
            one = verdicts.document_findings(self.spec.checker_codes, self.spec.numbered, want, got[want["file"]])
            if one is None:
                return None
            findings += one
        return findings

    def _check_reads(self, ctx: Ctx, drafted: dict[str, Any]) -> list[Any]:
        """What a check run reads: the kind's own (Spec.reads), else the library and the whole prepared set (the
        default, ``check_scope: full``), or, for a firm that opts into ``check_scope: cited`` (levers.py), only
        the matter pages the draft cites (prepared.cited_reads)."""
        if self.spec.reads is not None:
            return self.spec.reads(ctx)
        prep = prepared.of_job(ctx, drafted if "prepared" in drafted else ctx.result_of("draft"))
        if levers.full_check(ctx):
            return [*_inputs(ctx), *prepared.reads(prep)]
        return [*_inputs(ctx), *prepared.cited_reads(ctx, prep, drafted["result"])]

    def _code(self, ctx: Ctx, drafted: dict[str, Any]) -> list[dict[str, Any]]:
        """Code's own findings on a draft (code_checks): what it verifies itself, never what it judges."""
        found = _missing_exhibits(drafted) if self.spec.exhibits else []
        found += [dict(f) for f in drafted.get("exhibit_findings") or []]  # noted, never held
        found += code_checks.markup_findings(drafted["documents"], lambda d: _readable(ctx, d))
        ids = code_checks.id_findings(drafted["documents"], lambda d: _readable(ctx, d))
        said = frozenset(f["file"] for f in ids)
        found += code_checks.mark_findings(drafted["documents"], lambda d: _readable(ctx, d), _layout(ctx), said)
        found += ids
        if self.spec.counted:
            found += code_checks.count_findings(_listed(drafted["result"]))
        found += planned.findings(self._plan(ctx), _listed(drafted["result"]))
        # Every kind's Word files keep the firm's spacing and underline by role (format_check), and a held kind's
        # strict.py's rule, each against the reference the writer wrote it to (reference.py).
        found += reference.findings(drafted["documents"], lambda d: _readable(ctx, d), self._references(ctx))
        if self.spec.page_check is not None:
            found += self.spec.page_check(
                ctx, _listed(drafted["result"]), drafted["documents"], partial(_readable, ctx)
            )
        if self.spec.code_check is not None:
            said = (ctx.inputs()["ask"], self._answers(ctx), *self._decided(ctx).values())
            # A planned kind also checks each set against the firm's example it says it was made from.
            examples = {"examples": _example_texts(ctx, self.spec)} if self.spec.planned else {}
            found += self.spec.code_check(
                *said, _listed(drafted["result"]), drafted["documents"], lambda d: _readable(ctx, d), **examples
            )
        return found

    def _filed_with_note(
        self,
        ctx: Ctx,
        drafted: dict[str, Any],
        first: list[dict[str, Any]],
        noted: list[dict[str, Any]],
        hold_round: bool = True,
    ) -> Outcome:
        """The draft goes on to filing with what is left for the attorney; held only on code's own finding.

        Code's own HOLD finding first gets one more revision, written from those findings alone (no agent is
        asked whether to make it); what that revision still holds keeps the draft from being filed.
        """
        # The checker's findings are advice; code's own HOLD findings keep the draft from being filed.
        own = self._code(ctx, drafted)
        holds = [f for f in own if f["code"] in self.spec.held]
        if holds and hold_round:
            fixed = self._draft(ctx, "holdfix", holds, earlier=drafted["documents"])
            if not isinstance(fixed, Done):
                return fixed
            # The checker's advice stands; code's own findings are its findings on the revised documents.
            kept = [f for f in noted if f not in own]
            again = kept + [f for f in self._code(ctx, fixed.result) if f["code"] not in self.spec.held]
            return self._filed_with_note(ctx, {**fixed.result, "revised": True}, first, again, hold_round=False)
        # What code noted about the exhibits it cut is for the attorney only (discovery/exhibits.py NOTE_ONLY), as
        # is what a kind's own code noted of what it filled in (code_notes: the demand's blank record fields).
        notes_of_code = [*(drafted.get("exhibit_notes") or []), *(drafted.get("code_notes") or [])]
        notes_of_code += _tie_notes(drafted["documents"], lambda d: _readable(ctx, d), self._references(ctx))
        noted = [*noted, *(dict(f) for f in notes_of_code)]
        if holds:
            codes = sorted({f["code"] for f in holds})
            stop = next((c for c in self.spec.stop_order if c in codes), DRAFT_CHECK_FAILED)
            return _held(ctx, stop, f"{len(holds)} findings: {', '.join(codes)}", first or holds)
        # The court's forms code filled (forms_step.py), each filed beside the sets with its section of the note.
        forms = forms_step.of(ctx) if self.spec.forms else {"documents": [], "notes": []}
        form_docs = [dict(d) for d in forms.get("documents") or []]
        noted = [*noted, *(dict(f) for f in forms.get("notes") or [])]
        noted += planned.order_notes(ctx) if self.spec.planned else []  # the plan's own lines (Does, dismissals)
        made = {d["name"] for d in [*drafted["documents"], *form_docs]}
        noted = [{**f, "file": f["file"] if f.get("file") in made else None} for f in noted]
        filed = [*_scrubbed(ctx, drafted["documents"]), *form_docs]
        done = {**drafted, "documents": filed, "findings": first, "noted": noted}
        if not noted:
            return Done(done)
        lead = self.spec.note_lead if drafted["documents"] else forms_step.lead(self.kind_dir)
        data = file_marks.scrub(companion.docx(noted, self.notes, companion.rules_of(_rules_text(ctx)), lead))
        done["documents"] = [*done["documents"], dict(ctx.keep(companion.NAME, data))]
        return Done(done)

    def _check(self, ctx: Ctx) -> Outcome:
        """One check, one revision when it finds something, one more check; then filed with its note.

        A check that gives no usable verdict never holds a finished draft (two of two real jobs were held
        that way on 2026-12-06 with their documents made): the note says the documents were not checked.
        """
        drafted = ctx.result_of("draft")
        if drafted.get("skipped") == forms_step.FORM_ONLY:
            # A request for the court's form alone: no draft to check; the forms and their note are filed.
            return self._filed_with_note(ctx, {**drafted, "revised": False}, [], [], hold_round=False)
        findings = self._verdict(ctx, "check", drafted)
        if findings is None:
            findings = self._code(ctx, drafted)  # code's own findings get their one revision all the same
            if not findings:
                return self._filed_with_note(ctx, {**drafted, "revised": False}, [], _unchecked(drafted))
        if not findings:
            return self._filed_with_note(ctx, {**drafted, "revised": False}, [], [])
        ctx.save({"findings": findings})
        revised = self._draft(ctx, "redraft", findings)
        if not isinstance(revised, Done):
            return revised
        again = self._verdict(ctx, "recheck", revised.result)
        if again is None:
            # Not checked, and what code itself still finds is noted beside it (a HOLD finding holds below).
            again = _unchecked(revised.result) + self._code(ctx, revised.result)
        return self._filed_with_note(ctx, {**revised.result, "revised": True}, findings, again)

    def _file(self, ctx: Ctx) -> Outcome:
        checked = ctx.result_of("check")
        matter = ctx.inputs()["matter"]
        revising = _revising(ctx)
        replaced = sorted({str(d["revises"]) for d in checked["documents"] if revising and d.get("revises")})
        if replaced:
            # Before anything is filed: every delivered file a new version replaces is still the one the revision
            # read (a version this job already filed counts as read), so one document is never revised over a
            # set-mate the firm has changed since. A seat that cannot answer defers the job (WorkDeferred).
            got = ctx.read("delivered_unchanged", {"matter": matter, "files": replaced})
            stale = [*(got.get("changed") or []), *(got.get("unknown") or [])]
            if stale:
                return NeedHelp(
                    DELIVERED_CHANGED, tried=f"changed since the revision read them: {', '.join(stale)}"[:300]
                )
        for i, doc in enumerate(checked["documents"]):
            # The document's identity, never its words: the runner's tables hold no document text.
            payload = {"name": doc["name"], "sha256": doc["sha256"], "size": doc["size"], "matter": matter}
            if revising and doc.get("revises"):
                payload["revises"] = doc["revises"]  # a new version of that delivered file, in place
            if doc["name"] == companion.NAME:
                payload["role"] = "attorney_notes"  # never listed later as a document to revise
            elif doc.get("role") == forms_step.ROLE:
                # The court's form code filled (forms_step.py): its own role, never a draft the Word lane revises
                # and never an exhibit; the delivery counts it as the job's document where nothing else is.
                payload["role"] = forms_step.ROLE
                if doc.get(forms_step.FINGERPRINT):  # kept in the filing record: our set, known when served back
                    payload[forms_step.FINGERPRINT] = doc[forms_step.FINGERPRINT]
            elif doc.get("role") == "exhibit" or str(doc["name"]).lower().endswith(".pdf"):
                # An exhibit PDF code cut from the matter's pages, on a first draft or a revision: never a draft
                # to revise. A first draft records it so only after the seat has the revisions release, whose
                # recorder takes the role (review of #4446, 2026-12-08).
                payload["role"] = "exhibit"
            if revising and doc.get("role") == "exhibit_index":
                payload["role"] = "exhibit_index"  # the old lane's index file, revised: never a draft to revise
            if revising and doc.get("beside"):
                payload["beside"] = doc["beside"]  # a new exhibit goes in the folder of the set it belongs to
            ctx.effect(f"file_document:{i}", matter, payload)
        # The count a reply can say: how many requests (or whole documents) the filed note names.
        noted = companion.noted_requests(checked.get("noted") or [])
        return Done({"filed": len(checked["documents"]), "noted_requests": noted})
