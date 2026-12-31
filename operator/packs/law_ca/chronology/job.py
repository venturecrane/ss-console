"""The medical chronology as a kind of work: one agent reads and writes, a second checks, code decides the rest.

Steps (kind.toml declares them; this module and its neighbours run them):

1. ``library`` (code): no chronology base or no example in the firm's Document Library asks for them; a base
   not in the short form (short_form.py) goes to SMD, ``base_not_short_form``, before anything is read.
2. ``inventory`` (code) and ``sort`` (agent, one cheap run per group of files): which files are medical
   records or bills (sorting.py); every other file is listed in the review notes, never read.
   ``pages`` (code, unpaid): the allowance check on the records' and bills' pages, then the batch plan
   (plan.py). Over the allowance the declared question is asked and nothing is read until a plain yes; a
   no or anything else goes to a person. The plan and the brief version are saved in the result.
3. ``read`` (agent): one records run per batch under its own ceiling, key ``records:<n>`` (brief ``records``),
   reporting only each page's patient and birth date, for ``whose``, and the billed lines, for the worksheet
   (reading.py). A settled batch replays free; the runner is asked before every batch whether to pause. A run
   that left no result is run once more, key ``records:<n>:again`` (``read_batch``); only a second empty one
   goes to help.
4. ``whose`` (code): whose each page is, and the bills on the client's pages (whose.py).
   ``labels``, ``visits``, ``facts`` and ``merge``: the client's pages labelled and cut into visits by code,
   each visit's facts read as a list and merged (visit_steps.py, visit_facts.py).
5. ``write``, ``revise`` and 6. ``check``: the firm's form and each visit's entry from its rows (or from the
   prose writer for a visit with no row); the measured reviser reads each entry written from rows again
   against the chunks its facts were read from, its additions checked and inserted by code (visit_revise.py);
   ``check`` runs the page check on prose entries and builds the table's rows (visit_write.py).
   ``measure``: the chronology measured against the bar on a sample of its visits by two readers and code, with
   one repair round; nothing below runs unless it is MET (measure.py).
7. ``cite``, 8. ``exhibits`` (code; ``cite`` pays for its image reads): finish.py. ``compose``: code builds the
   chronology in the firm's short form from its own results, one agent run writes only the narrative code cannot
   (on an update, only what the new records change), and code checks it before anything is filed
   (compose_narrative.py, compose_build.py, compose_check.py). 9. ``file`` (code).

An update (input ``revise``) plans only the files the covered record lacks and inserts its rows into the
chronology as it stands on the matter (update.py).

ONE METHOD. The inventory records ``visit_facts``. A job a seat planned on the retired gist method (or before
methods were recorded) goes to a person at its next step after planning (``method_retired``): this code has
no other way to make it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, compose_narrative, filing, finish, measure, pages, plan, reading, short_form
from packs.law_ca.chronology import direct, provider_groups, sorting, whose
from packs.law_ca.chronology import visit_facts, visit_revise, visit_steps, visit_write
from document_deliverables.runs.api import Ask, CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry


def _matter(ctx: Ctx) -> str:
    return str(ctx.inputs()["matter"])


def _revising(ctx: Ctx) -> bool:
    return ctx.inputs().get("revise") is True


def library(ctx: Ctx) -> Outcome:
    """Code decides before any paid work: no accepted base, or no accepted example, asks the firm; a base that is
    not in the short form goes to SMD (short_form.py), before anything is read."""
    held = ctx.read("library", {"matter": _matter(ctx)})
    base, examples = int(held.get("base") or 0), int(held.get("examples") or 0)
    if base == 0 or examples == 0:
        return Ask("example_needed")
    chosen, lacks = short_form.choose_base(Path(str(ctx.read("firm_base", {"matter": _matter(ctx)})["path"])))
    if chosen is None:
        return NeedHelp(short_form.STOP, tried=lacks)
    # The base that passed is the one compose builds on (compose.firm_base), never another file of the folder.
    return Done({"base": base, "examples": examples, "base_file": chosen.name})


def _allowance(ctx: Ctx, count: int) -> Outcome | None:
    """None when the job may read ``count`` pages; else the question, or help on any answer but yes."""
    left = ctx.inputs()["pages_left"]  # 0 or below when the firm's cycle is already past its allowance
    approved = ctx.inputs().get("allowance_approved_pages")
    room = max(left, 0) + (approved if type(approved) is int and approved > 0 else 0)
    if count <= room:
        return None  # within what is left, or SMD's approval past it covers the rest
    answer = ctx.answer("over_page_allowance")
    if answer is None:
        ctx.save(
            {"pages": count, "pages_left": left, "approved_pages": approved}
        )  # the counts a report of the waiting job reads
        return Ask("over_page_allowance")
    said = pages.answer_is(answer)
    if said == "yes":
        return None
    return NeedHelp("allowance_declined" if said == "no" else "allowance_answer_unclear", tried=f"{count} pages")


def pages_step(ctx: Ctx) -> Outcome:
    """The records and bills to read (sorting.py), the allowance check on their pages, the batch plan."""
    listed = ctx.result_of("inventory")
    todo = [{**f, "pages": [pages.from_json(p) for p in f["pages"]]} for f in listed["todo"]]
    judged = ctx.result_of("sort")["sorted"]
    read, aside = sorting.split(todo, judged)
    if not read:
        return NeedHelp("no_records", tried=f"{len(aside)} files, none of them medical records or bills")
    count = pages.page_count(read)
    held = _allowance(ctx, count)
    if held is not None:
        return held
    folder = Path(str(ctx.read("records", {"matter": _matter(ctx)})["path"]))
    flat = [p for f in read for p in f["pages"]]
    batches: list[dict[str, Any]] = []
    unshown: list[dict[str, Any]] = []
    for planned_batch in plan.batches(flat):
        made = plan.keep_batch(ctx, folder, len(batches), planned_batch)
        unshown += made.pop("unshown")
        if made["pages"]:
            batches.append(made)
    return Done(
        {
            "briefs": listed["briefs"],
            "method": common.method(listed),
            "inventory": listed["inventory"],
            "files": sorting.listed(read),
            "set_aside": aside,
            "bills": sorting.bills(read, judged),
            "not_read": listed["not_read"],
            "words": sorting.word_notes(listed["words"], ctx.result_of("sort")["sorted"]),
            "duplicates": listed["duplicates"],
            "batches": batches,
            "unshown": unshown,
            "pages": count,
            "pages_left": ctx.inputs()["pages_left"],
            "calls": direct.planned(ctx),
        }
    )


#: The keys a batch's runs go under: its first, and the one more run a run that left no result gets. A run
#: that left no result is settled as its key's answer (it replays as a failure), so the one more run needs
#: a key of its own; it is a new paid run inside the job's cap, and it too replays once settled.
RECORDS_KEYS = ("records:{n}", "records:{n}:again")


def _empty(ctx: Ctx, reply: dict[str, Any]) -> bool:
    """A run that left no usable read.json: the agent finished without writing it (``no_output``), or wrote
    one that is cut short, null or not kept, or other files but not it. A run that failed otherwise (time,
    budget, its own exit) is not run again."""
    if not reply.get("ok"):
        return reply.get("error_code") == "no_output"
    return common.json_out(ctx, reply, "read.json") is None


def read_batch(ctx: Ctx, n: int, brief: str, reads: list[Any], calls: bool = False) -> tuple[dict[str, Any], int, bool]:
    """Batch ``n``'s run: its reply, what its runs cost, and whether it was run a second time. At most two
    runs, bounded by ``RECORDS_KEYS``: a second empty run is the batch's answer and goes to help as before.

    The one more run reserves under the job's cap like any other: when the cap has no room for it, the firm is
    asked the cost question, as for any run the cap refuses (test_real_kind_case.py pins this)."""
    spent, again = 0, False
    for key in RECORDS_KEYS:
        reply = direct.work(ctx, key.format(n=n), brief, reads=reads, answer="read.json", direct=calls,
                            timeout_s=common.READ_TIMEOUT_S, max_cost_micros=common.READ_CEILING_MICROS)  # fmt: skip
        spent += common.usage(reply)
        if not _empty(ctx, reply) or key == RECORDS_KEYS[-1]:
            return reply, spent, again
        again = True
    raise AssertionError("unreachable: the last key returns")


def read_step(ctx: Ctx) -> Outcome:
    """One saved run per batch. A pause between batches is not an attempt; a usage limit is the runner's."""
    planned = ctx.result_of("pages")
    brief = common.brief("records", planned["briefs"])
    out: list[dict[str, Any]] = []
    spent = 0
    again: list[int] = []
    for n, batch in enumerate(planned["batches"]):
        if ctx.should_pause():
            return Retry()
        reads = [common.ref(batch["input"], "batch.json"), *(common.ref(i) for i in batch["images"])]
        reply, cost, ran_again = read_batch(ctx, n, brief, reads, direct.on(ctx, planned))
        spent += cost
        if ran_again:
            again.append(n)
        if not reply.get("ok"):
            return NeedHelp("work_failed", tried=f"read batch {n + 1}: {reply.get('error_code') or 'failed'}")
        try:
            out.append(reading.parse(n, common.json_out(ctx, reply, "read.json"), batch["pages"]))
        except reading.ReadError as exc:
            return NeedHelp("work_failed", tried=f"read batch {n + 1}: {exc}")
    return Done({"batches": out, "usage_micros": spent, "read_again": again})


def whose_step(ctx: Ctx) -> Outcome:
    planned = ctx.result_of("pages")
    read = ctx.result_of("read")
    reported: dict[str, dict[str, Any]] = {}
    for batch in read["batches"]:
        reported.update(batch["pages"])
    # A page the seat could not render was never read: the notes name it apart, never as a page whose
    # reader named no one.
    unshown = {pages.key(u["file"], u["page"]) for u in planned.get("unshown") or []}
    files = [
        {"file": f["file"], "pages": [p for p in f["pages"] if pages.key(f["file"], p["page"]) not in unshown]}
        for f in planned["files"]
    ]
    inputs = ctx.inputs()
    client = {"name": inputs["client_name"], "birth_date": inputs.get("client_birth_date")}
    client["other_names"] = inputs.get("client_other_names") or []
    co = [c for c in inputs.get("co_clients") or [] if isinstance(c, dict) and isinstance(c.get("name"), str)]
    today = datetime.fromtimestamp(ctx.now(), tz=UTC).date()
    verdicts = whose.decide(files, reported, client, today, co)
    counts = whose.by_verdict(verdicts)
    if whose.mostly_others(verdicts):
        others, of = counts.get("other_patient", 0), len(verdicts) - counts.get("co_client", 0)
        return NeedHelp("client_identity_unclear", tried=f"{others} of {of} pages name another patient")
    kept = whose.keep(read["batches"], verdicts)
    done = {**kept, "verdicts": verdicts, "left_out": whose.left_out(verdicts), "by_verdict": counts}
    done |= {"co_client_pages": whose.co_client_pages(verdicts), "unreported_kept": whose.unreported_kept(verdicts)}
    return Done({**done, "unnamed_files": whose.unnamed_files(verdicts)})


#: The steps after planning: a job planned on a method this code no longer has goes to a person at the first.
AFTER_PLANNING = frozenset(
    {
        "read",
        "whose",
        "labels",
        "visits",
        "facts",
        "merge",
        "write",
        "revise",
        "check",
        "measure",
        "cite",
        "group",
        "compose",
        "file",
    }
)


class Chronology:
    """The kind's steps, with its words from the kind's folder."""

    def __init__(self, kind_dir: Path) -> None:
        self.words = common.words(kind_dir)
        self.steps: dict[str, Callable[[Ctx], Outcome]] = {
            "library": library,
            "inventory": sorting.inventory_step,
            "sort": sorting.sort_step,
            "pages": pages_step,
            "read": read_step,
            "whose": whose_step,
            "labels": visit_steps.labels_step,
            "visits": visit_steps.visits_step,
            "facts": visit_facts.facts_step,
            "merge": visit_facts.merge_step,
            "write": visit_write.write_visits,
            "revise": visit_revise.revise_step,
            "check": visit_write.check_visits,
            "measure": measure.measure_step,
            "cite": lambda ctx: finish.cite_step(ctx, self.words),
            "group": provider_groups.group_step,
            "exhibits": finish.exhibits_step,
            "compose": compose_narrative.compose_step,
            "file": lambda ctx: filing.file_step(ctx, self.words),
        }

    def run_step(self, step_id: str, ctx: Ctx) -> Outcome:
        if ctx.should_pause():
            return Retry()
        if step_id in AFTER_PLANNING and (planned := common.method(ctx.result_of("pages"))) != common.VISIT_FACTS:
            return NeedHelp(common.METHOD_RETIRED, tried=f"planned on the {planned} method")
        try:
            return self.steps[step_id](ctx)
        except common.BriefTooNew as exc:
            # Every step reads its brief before its first paid run, so nothing is paid on the way here.
            return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))

    def check_step(self, step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
        """The runner checks nothing an agent read: the separate check run and code's own checks are the check."""
        return CheckVerdict(ok=True)
