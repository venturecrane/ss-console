"""The medical chronology as a kind of work: one agent reads and writes, a second checks, code decides the rest.

Steps (kind.toml declares them; this module and its neighbours run them):

1. ``library`` (code): no chronology base or no example in the firm's Document Library asks for them.
2. ``inventory`` (code) and ``sort`` (agent, one cheap run per group of files): which files are medical
   records or bills (sorting.py); every other file is listed in the review notes, never read.
   ``pages`` (code, unpaid): the allowance check on the records' and bills' pages, then the batch plan
   (plan.py). Over the allowance the declared question is asked and nothing is read until a plain yes; a
   no or anything else goes to a person. The plan and the brief version are saved in the result.
3. ``read`` (agent): one run per batch under its own ceiling, key ``read:<n>``, values only (reading.py).
   A settled batch replays free; the runner is asked before every batch whether to pause. A run that left
   no result is run once more, key ``read:<n>:again`` (``read_batch``); only a second empty one goes to help.
   For the visit-facts method no gist is read: each batch is a records run instead (key ``records:<n>``,
   brief ``records``, read's words with its entries and merges removed), reporting only each page's patient
   and birth date, for ``whose``, and the billed lines, for the worksheet. Any entry or merge it returns anyway
   is not kept.
4. ``whose`` (code): whose each page is, what is kept, which merges stand (whose.py).
   ``labels``, ``visits``, ``facts`` and ``merge`` run only for a job planned with the ``visit_facts`` method
   (the ``method`` input, recorded at ``inventory``): the client's pages labelled and cut into visits by code,
   each visit's facts read as a list and merged (visit_steps.py, visit_facts.py). Any other job passes them at
   no cost.
5. ``write`` and 6. ``check`` (agents): write_check.py; for the visit-facts method, the firm's form and each
   visit's entry from its rows (or from the prose writer for a visit with no row), with ``revise`` between
   them: each entry written from rows read again by the measured reviser against the chunks its facts were
   read from, its additions checked and inserted by code (visit_revise.py). ``check`` runs the page check on
   prose entries (and on every entry only if ``visit_write.PAGE_CHECK`` is turned on) and builds the
   table's rows (visit_write.py).
7. ``cite``, 8. ``exhibits``, 9. ``file`` (code; ``cite`` pays for its image reads): finish.py.

An update (input ``revise``) plans only the files the covered record lacks and inserts its rows into the
chronology as it stands on the matter (update.py).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, filing, finish, pages, plan, reading, sorting, whose, write_check
from packs.law_ca.chronology import visit_facts, visit_revise, visit_steps, visit_write
from workrunner.api import Ask, CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry


def _matter(ctx: Ctx) -> str:
    return str(ctx.inputs()["matter"])


def _revising(ctx: Ctx) -> bool:
    return ctx.inputs().get("revise") is True


def library(ctx: Ctx) -> Outcome:
    """Code decides before any paid work: no accepted base, or no accepted example, asks the firm."""
    held = ctx.read("library", {"matter": _matter(ctx)})
    base, examples = int(held.get("base") or 0), int(held.get("examples") or 0)
    if base == 0 or examples == 0:
        return Ask("example_needed")
    return Done({"base": base, "examples": examples})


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
    read, aside = sorting.split(todo, ctx.result_of("sort")["sorted"])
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
            "not_read": listed["not_read"],
            "words": sorting.word_notes(listed["words"], ctx.result_of("sort")["sorted"]),
            "duplicates": listed["duplicates"],
            "batches": batches,
            "unshown": unshown,
            "pages": count,
            "pages_left": ctx.inputs()["pages_left"],
        }
    )


#: The keys a batch's runs go under: its first, and the one more run a run that left no result gets. A run
#: that left no result is settled as its key's answer (it replays as a failure), so the one more run needs
#: a key of its own; it is a new paid run inside the job's cap, and it too replays once settled.
READ_KEYS = ("read:{n}", "read:{n}:again")
#: The batch runs of a visit-facts job: who each page is of and the billed lines, never a gist.
RECORDS_KEYS = ("records:{n}", "records:{n}:again")


def _empty(ctx: Ctx, reply: dict[str, Any]) -> bool:
    """A run that left no usable read.json: the agent finished without writing it (``no_output``), or wrote
    one that is cut short, null or not kept, or other files but not it. A run that failed otherwise (time,
    budget, its own exit) is not run again."""
    if not reply.get("ok"):
        return reply.get("error_code") == "no_output"
    return common.json_out(ctx, reply, "read.json") is None


def read_batch(ctx: Ctx, n: int, brief: str, reads: list[Any], keys: tuple[str, str] = READ_KEYS) -> tuple[dict[str, Any], int, bool]:  # fmt: skip
    """Batch ``n``'s run: its reply, what its runs cost, and whether it was run a second time. At most two
    runs, bounded by ``READ_KEYS``: a second empty run is the batch's answer and goes to help as before.

    The one more run reserves under the job's cap like any other: when the cap has no room for it, the firm is
    asked the cost question, as for any run the cap refuses (test_real_kind_case.py pins this)."""
    spent, again = 0, False
    for key in keys:
        reply = ctx.work(
            key.format(n=n),
            brief,
            reads=reads,
            timeout_s=common.READ_TIMEOUT_S,
            max_cost_micros=common.READ_CEILING_MICROS,
        )
        spent += common.usage(reply)
        if not _empty(ctx, reply) or key == keys[-1]:
            return reply, spent, again
        again = True
    raise AssertionError("unreachable: the last key returns")


def read_step(ctx: Ctx) -> Outcome:
    """One saved run per batch. A pause between batches is not an attempt; a usage limit is the runner's."""
    planned = ctx.result_of("pages")
    records = common.method(planned) == common.VISIT_FACTS
    brief = common.brief("records" if records else "read", planned["briefs"])
    out: list[dict[str, Any]] = []
    spent = 0
    again: list[int] = []
    for n, batch in enumerate(planned["batches"]):
        if ctx.should_pause():
            return Retry()
        reads = [common.ref(batch["input"], "batch.json"), *(common.ref(i) for i in batch["images"])]
        reply, cost, ran_again = read_batch(ctx, n, brief, reads, RECORDS_KEYS if records else READ_KEYS)
        spent += cost
        if ran_again:
            again.append(n)
        if not reply.get("ok"):
            return NeedHelp("work_failed", tried=f"read batch {n + 1}: {reply.get('error_code') or 'failed'}")
        try:
            answer = common.json_out(ctx, reply, "read.json")
            out.append(reading.parse(n, _records_only(answer) if records else answer, batch["pages"]))
        except reading.ReadError as exc:
            return NeedHelp("work_failed", tried=f"read batch {n + 1}: {exc}")
    return Done({"batches": out, "usage_micros": spent, "read_again": again})


def _records_only(answer: Any) -> Any:
    """A records run's answer as read takes it: its pages and billed lines, and no entry or merge."""
    if not isinstance(answer, dict):
        return answer
    billing = [{**b, "entry": None} if isinstance(b, dict) else b for b in reading.as_list(answer.get("billing"))]
    return {"pages": answer.get("pages"), "billing": billing, "entries": [], "merges": []}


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


def _by_method(ctx: Ctx, gist: Callable[[Ctx], Outcome], visit_facts: Callable[[Ctx], Outcome]) -> Outcome:
    """The step as the job's method makes it (common.method): a job planned without one is the gist's."""
    return visit_facts(ctx) if common.method(ctx.result_of("pages")) == common.VISIT_FACTS else gist(ctx)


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
            "write": lambda ctx: _by_method(ctx, write_check.write_step, visit_write.write_visits),
            "revise": visit_revise.revise_step,
            "check": lambda ctx: _by_method(ctx, write_check.check_step, visit_write.check_visits),
            "cite": lambda ctx: finish.cite_step(ctx, self.words),
            "exhibits": lambda ctx: finish.exhibits_step(ctx, self.words),
            "file": lambda ctx: filing.file_step(ctx, self.words),
        }

    def run_step(self, step_id: str, ctx: Ctx) -> Outcome:
        if ctx.should_pause():
            return Retry()
        try:
            return self.steps[step_id](ctx)
        except common.BriefTooNew as exc:
            # Every step reads its brief before its first paid run, so nothing is paid on the way here.
            return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))

    def check_step(self, step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
        """The runner checks nothing an agent read: the separate check run and code's own checks are the check."""
        return CheckVerdict(ok=True)
