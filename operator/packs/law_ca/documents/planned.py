"""A document kind that plans its request before it drafts (planner design v2, PR 2): the request planner's
order (packs/law_ca/work_order), read inside the kind's own job, and one document drafted per line of it.

Why. Drafting took a request whole: "to each defendant still in the action" was one request, so a request
that named several parties, or none by name, was finished by hand (two requests on 2026-12-09).

The steps, declared in the kind's kind.toml before ``draft``:

- ``order_index`` (code, unpaid): the planner's index (work_order ``index_step``): the matter's listing, its
  party records and the request's own words, and what a request naming no set means for this job
  (``default_sets``: the form beside the three only where the library step found the firm's own served form
  sets). It decides nothing about sets and asks nothing (design of #4611, section 3).
- ``order`` (agent): the planner's read (work_order ``read``), checked by code (records_contract.order). An
  order code holds (``order.HELD``) drafts nothing and asks the firm nothing: the seat driver ends it
  ``needs_smd:<code>`` (workrunner_adapters/seat_order.py). Who the parties are is never a question to the
  firm. Which sets each party gets is decided here, once, from two independent reads that must agree (the
  papers read's cell table and a separate text read, a third on disagreement: work_order/set_reads.py), each
  verified by documents/sets_decided.py; the order's lines, each with its ``source``, are then the only home
  of that decision: the drafter's brief, code's checks, the forms step and the note all read them. A request
  the decision cannot settle asks the kind's one question, ``set_unclear``, once, round one's agreed cells kept
  frozen; the answer's own two text reads decide the open cells, and an answer that still does not settle them
  is the declared hold ``set_still_unclear``. The papers are never read again for the answer. A planned party
  left with no line is listed as not covered (``not_requested``), so the reply never names a party that got
  nothing.
- ``reply`` (version 7, before ``library``): a reply in a delivered job's thread (``reply_of``), read by two
  blind text reads (documents/reply_read.py) before anything else is paid; a change only, or nothing asked, ends
  the job done with nothing drafted or sent; a new request's agreed cells are the order's cells.

A revision skips both: the delivered documents already name their parties (documents/revise/flow.py).

The draft (documents/job.py): the drafter is told the plan (``brief``): one document per line, its party as
the papers print it, its role where the order gives one, and the line's number in result.json. Code then
names each Word file for its party and role (``rename``), so two sets never share a name, and checks that
every line has exactly one document and every document one line (``findings``, held after its one revision
as ``plan_not_followed``). The reply's words about who is covered are the order's own fixed lines
(records_contract.order ``reply_lines``), carried to the seat in the delivery record.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common
from packs.law_ca.documents import propounded, role_example, sets_decided
from packs.law_ca.work_order import job as work_order
from records_contract import file_names, matters, order
from workrunner.api import Ask, Ctx, Done, NeedHelp, Outcome

INDEX, ORDER, REPLY = "order_index", "order", "reply"
#: A draft that left a line of the plan without its document, or made one for no line: held after one revision.
NOT_FOLLOWED = "plan_not_followed"
#: The kind's one question when the decision cannot settle which sets, or for whom (kind.toml
#: ``[questions.set_unclear]``), asked at most once per job, before any draft.
NO_SET = "set_unclear"
#: The firm's answer to that question still does not settle it: held for SMD, never guessed, never asked again.
STILL_UNCLEAR = "set_still_unclear"
#: Every stop of the plan that waits on SMD and never on the firm.
NEEDS_SMD = (*order.HELD, STILL_UNCLEAR)
MAX_NAME = 180
SKIPPED = {"skipped": "revision"}
#: The index result's record of what a request that names no set means for this job.
DEFAULT_KEY = "default_sets"
#: The order's record that the usual sets went out and the library was not ready for the form, which the
#: firm never mentioned: the note says the form was not prepared and why (documents/forms_step.py).
FORM_SKIPPED_KEY = "form_not_prepared"


@dataclass(frozen=True)
class Line:
    """One line of the order: its number, the set it makes, the party as the papers print it, its role, and why
    it is on the order (sets_decided ``NAMED``/``GENERAL``/``DEFAULT``/``ANSWER``; None on an order made before
    lines carried it)."""

    n: int
    set_type: str
    party: str
    role: str | None
    source: str | None = None
    #: Every verified role of the party (records_contract.order_rules ``roles``); its first is ``role``.
    roles: tuple[str, ...] = ()


def _revising(ctx: Ctx) -> bool:
    return ctx.inputs().get("revise") is True


def forms_ready(ctx: Ctx) -> bool:
    """Whether the job's library step found the firm's own served form sets on the current form. A library step
    run before it recorded this (an in-flight job of version 4) did not look: the library is read now, never
    taken to hold none (S4 of #4611's review)."""
    try:
        held = ctx.result_of("library")
    except Exception:  # noqa: BLE001 - no library result (a stand-in, or a step that never ran): not ready
        return False
    if isinstance(held, dict) and isinstance(held.get("forms_ready"), bool):
        return held["forms_ready"]
    try:
        now = ctx.read("library", {"matter": ctx.inputs()["matter"]})
    except Exception:  # noqa: BLE001 - the library could not be read now: not known to be ready
        return False
    return isinstance(now, dict) and now.get("forms_ready") is True


def index_step(ctx: Ctx) -> Outcome:
    """The planner's index; a revision plans nothing. Nothing about sets is decided or asked here: it records
    what a request naming no set means for this job. The step declares no question (kind.toml): an answer a job of
    an earlier version had is read by the order step, beside the request (work_order ``with_answer``)."""
    if _revising(ctx):
        return Done(dict(SKIPPED))
    got = work_order.index_step(ctx)
    if isinstance(got, Done) and isinstance(got.result, dict):
        return Done({**got.result, DEFAULT_KEY: list(propounded.default_sets(forms_ready(ctx)))})
    return got


def _index(ctx: Ctx) -> dict[str, Any]:
    try:
        index = ctx.result_of(INDEX)
    except Exception:  # noqa: BLE001 - no index result (a stand-in): the request alone
        index = {}
    return index if isinstance(index, dict) else {}


def _request(ctx: Ctx, index: dict[str, Any]) -> str:
    """The firm's request as the planner read it (the index's, any answer an earlier version set beside it cut
    off); a stand-in index without it reads the request's own new words."""
    kept = str(index.get("request") or "")
    if kept:
        return kept.split(work_order.ANSWER_HEAD)[0].strip()
    given = ctx.inputs()
    return f"{given.get('subject') or ''}\n{matters.new_text(str(given.get('ask') or ''))}".strip()


#: The reply step's routes (packs/law_ca/documents/reply_read.py): a new request, a change to a delivered set, both,
#: or neither. Only a new request (alone or with a change) plans and drafts; the others end the job with nothing
#: drafted or sent, and the seat's driver hands a change to the revision of that delivery.
NEW, NEW_AND_REVISION, REVISION, NOT_A_REQUEST = "new", "new_and_revision", "revision", "not_a_request"
#: What every later step of a reply job that asks for nothing new returns.
REPLY_ENDED = {"skipped": "reply"}


def reply_step(ctx: Ctx) -> Outcome:
    """A reply in a delivered job's thread (the broker passed ``reply_of``): two blind text reads of the reply say
    whether it asks for a new set, a change to a delivered one, both or neither (reply_read ``decide``), before
    any library question, pick or papers read is paid for. Reads that cannot agree on a made cell ask the kind's
    one question; its answer is read by the order step as a request's answer, every cell open. A job that is no
    reply skips it."""
    if not ctx.inputs().get("reply_of"):
        return Done({"skipped": "no reply"})
    from packs.law_ca.documents import reply_read  # the reply's reads: imported where a reply job uses them

    got = dict(reply_read.decide(ctx))
    if got.get("route") == NO_SET:
        if ctx.answer(NO_SET) is None:
            return Ask(NO_SET)
        return Done({**got, "route": NEW, "cells": None})  # the order step reads the answer, every cell open
    return Done(got)


def _reply(ctx: Ctx) -> dict[str, Any] | None:
    """The reply step's result, or None for a job with none (no reply, or a job of a version before the step)."""
    try:
        got = ctx.result_of(REPLY)
    except Exception:  # noqa: BLE001 - a job saved before version 7 never ran it
        return None
    return got if isinstance(got, dict) and "route" in got else None


def reply_ended(ctx: Ctx) -> bool:
    """Whether the job is a reply that asks for nothing new: a change only, or neither. Its later steps plan,
    draft, check and file nothing (documents/job.py ``run_step``)."""
    got = _reply(ctx)
    return got is not None and got.get("route") in (REVISION, NOT_A_REQUEST)


def reply_decision(cells: list[Any], parties: list[dict[str, Any]]) -> Any:
    """A reply's agreed new cells (reply_read ``verdict``: each with the party's name as printed on the delivery's
    facts, its set and its agreed outcome) as the order's decision, never read again. Each name is matched to the
    one order party it is (records_contract.order ``same``); a name that is no order party, or two, is a gap, so
    the kind asks its one question: never a guess and never a dropped set. Every other cell is not made."""
    outcomes = {(str(p["id"]), st): sets_decided.OUT_NOT for p in parties for st in sets_decided.ALL_SETS}
    gaps = []
    for cell in cells:
        name = str(cell.get("name") or "") if isinstance(cell, dict) else ""
        hits = [str(p["id"]) for p in parties if name and order.same(name, str(p["name_as_printed"]))]
        if len(hits) != 1 or cell.get("set") not in sets_decided.ALL_SETS:
            gaps.append(sets_decided.Gap(None, f"the reply's party {name!r} is {len(hits)} parties of the order"))
            continue
        outcomes[(hits[0], str(cell["set"]))] = str(cell.get("outcome"))
    if gaps:
        return sets_decided.Decision(gaps=gaps)
    made = sets_decided._made_of(outcomes)  # the one home of a made cell's source
    refused = {k for k, o in outcomes.items() if o == sets_decided.OUT_NOT}
    # The sets the reply named, as its reads agreed them (no word of the reply is read here).
    named = frozenset(st for (_, st), o in outcomes.items() if o == sets_decided.OUT_NAMED)
    return sets_decided.Decision(made, refused, [], named, agreed=outcomes)


def _decided(ctx: Ctx, kind: str, made: dict[str, Any], index: dict[str, Any], answer: str | None) -> Any:
    """Which sets each party gets: a reply's agreed new cells as they are (no second sets read), else the two
    reads (work_order ``decide_sets``)."""
    defaults = tuple(index.get(DEFAULT_KEY) or propounded.default_sets(False))
    reply = _reply(ctx)
    if reply is not None and reply.get("route") in (NEW, NEW_AND_REVISION) and reply.get("cells") is not None:
        return reply_decision(reply["cells"], list(made.get("parties") or []))
    fresh = reply is not None  # a reply's own question: no round one stands behind its answer
    return work_order.decide_sets(ctx, kind, made, index, defaults, answer=answer, fresh=fresh)


def _count_differs(made: dict[str, Any], decided: Any) -> bool:
    """A number of parties the request states (the papers read's quoted ``stated_count``) that is not the number
    of parties the decision gives a set: the firm's words and the decision disagree, so the firm is asked."""
    stated = made.get("stated_count")
    return type(stated) is int and stated != len({pid for pid, _ in decided.made})


def order_step(ctx: Ctx, kind: str) -> Outcome:
    """The planner's read, code's checks and the one decision of which sets each party gets; a held order drafts
    nothing; a revision plans nothing. Not settled: the one question, with round one's agreed and open cells kept
    in order.json, or, once the firm has answered it, the declared hold ``set_still_unclear``."""
    if _revising(ctx):
        return Done(dict(SKIPPED))
    answer = ctx.answer(NO_SET)
    try:
        got = work_order.read(ctx, kind, INDEX)
    except common.BriefTooNew as exc:
        return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))
    if not isinstance(got, Done):
        return got
    made = dict(got.result)
    index = _index(ctx)
    ready = propounded.FROGS in (index.get(DEFAULT_KEY) or [])
    decided = _decided(ctx, kind, made, index, answer)
    unsettled = not decided.settled or (answer is None and _count_differs(made, decided))
    if unsettled:
        if answer:
            return NeedHelp(STILL_UNCLEAR, tried="; ".join(g.why for g in decided.gaps)[:300] or "no set")
        common.keep_json(ctx, "order.json", {**made, "sets": sets_decided.stored(decided)})
        return Ask(NO_SET)
    usual = sets_decided.OUT_USUAL in decided.agreed.values()
    skipped = usual and not ready and propounded.FROGS not in decided.mentioned
    made = {**sets_decided.with_lines(made, decided, kind, str(ctx.inputs()["matter"])), FORM_SKIPPED_KEY: skipped}
    if len(made["lines"]) > work_order.MAX_LINES:
        return NeedHelp(order.TOO_MANY_LINES, tried=f"{len(made['lines'])} lines")
    common.keep_json(ctx, "order.json", made)
    return Done(made)


#: The note's code for a line the plan itself wrote (records_contract.order ``notes``: the Doe defendants left out, a
#: dismissal signed and not filed, a name read from a scanned page): the line itself is its detail.
ORDER_NOTE = "order_note"


def order_notes(ctx: Ctx) -> list[dict[str, Any]]:
    """The order's own note lines, each as a line of the filed note; none for a job with no order."""
    try:
        made = ctx.result_of(ORDER)
    except KeyError:
        return []
    said = made.get("notes") if isinstance(made, dict) else None
    lines = [str(x) for x in said or [] if isinstance(x, str) and x.strip()]
    return [{"file": None, "request": None, "code": ORDER_NOTE, "rule": None, "detail": x} for x in lines]


def lines(made: Any) -> list[Line]:
    """The order's lines, each with its party's printed name, role and source; [] for none (a revision, no order)."""
    if not isinstance(made, dict) or made.get("ending") not in (order.PLANNED, order.NOT_PLANNED):
        return []
    parties = {p["id"]: p for p in made.get("parties") or []}
    out = []
    for ln in made.get("lines") or []:
        p = parties[ln["to_party"]]
        role = p.get("role")
        source = ln.get("source")
        roles = tuple(str(r["value"]) for r in p.get("roles") or [] if isinstance(r, dict) and r.get("value"))
        line = Line(int(ln["n"]), str(ln["set_type"]), str(p["name_as_printed"]), role and str(role["value"]),
                    str(source) if source else None, roles or ((str(role["value"]),) if role else ()))  # fmt: skip
        out.append(line)
    return out


def of(ctx: Ctx) -> list[Line]:
    """The job's plan: the order step's lines, or [] when the job has none (a revision, or a job run before
    the step existed, which a test's stand-in plays)."""
    try:
        return lines(ctx.result_of(ORDER))
    except KeyError:
        return []


def reply_lines(made: Any) -> list[str]:
    """The reply's fixed lines for a job's order (records_contract.order ``reply_lines``); [] when it has none."""
    return order.reply_lines(made) if lines(made) else []


def _who(line: Line) -> str:
    """The party as the briefs name it: as printed, then every verified role (role_example ``brief_name``)."""
    return role_example.brief_name(line.party, line.roles or ((line.role,) if line.role else ()))


def word_lines(plan: list[Line]) -> list[Line]:
    """The lines the drafter makes in Word: every line but the court's form, which code fills
    (documents/forms_step.py). The briefs, the names and the line check see only these."""
    return [ln for ln in plan if ln.set_type in propounded.WORD_SETS]


def form_lines(plan: list[Line]) -> list[Line]:
    """The lines code fills on the court's form (documents/forms_step.py)."""
    return [ln for ln in plan if ln.set_type == propounded.FROGS]


def _rows(plan: list[Line]) -> str:
    return "\n".join(f"- Line {ln.n}: {propounded.NAMES[ln.set_type]} to {_who(ln)}." for ln in word_lines(plan))


def check_brief(plan: list[Line]) -> str:
    """What the checker is told of the plan: who each set goes to, so it confirms the addressee by the plan."""
    if not word_lines(plan):
        return ""
    return (
        "\n\nCode read the request and the matter's papers and planned who the sets go to, one document per "
        f"line:\n{_rows(plan)}\nEach document's file name carries its party. Where this says who a set goes to, "
        "it is the party the request names: confirm each document is addressed to its line's party, as printed, "
        "and to no other."
    )


def brief(plan: list[Line]) -> str:
    """What the drafter is told of the plan: one document per line, and the party it goes to."""
    if not word_lines(plan):
        return ""
    rows = _rows(plan)
    return (
        "\n\nCode read the request and the matter's papers and decided who the sets go to; do not decide it "
        'yourself, and do not stop with "set_unclear" over which party a set goes to. Make one document for '
        "each line below, and no other, each addressed to that line's party as printed:\n"
        f"{rows}\n"
        'In result.json give each document "line": <its line number>, "example": <the file name of the firm\'s '
        'example it started from>, and, for a party named above with a role, "example_role_quote": <words of that '
        "example that show its party in that role>. Name each Word file as the firm names "
        "its own sets in the matter's file, with the party's name in it. Write each set from the firm's base and "
        "its example of that kind of set. A later party's set may start from an earlier party's set of the same "
        "kind only where nothing turns on who responds: change the party's name, the definition of YOU and "
        "YOUR, and every request about that party's own conduct. Where the firm's examples ask a party in one "
        "role (the driver, the owner, the employer) different requests, follow the example for that party's "
        "role; never add requests for a role the examples do not show."
    )


def file_name(current: str, line: Line, taken: set[str]) -> str:
    """The file's name with its party (and role) in it, as the drafter named it where it already names them;
    never one ``taken`` holds (case aside)."""
    path = Path(current)
    stem = path.stem
    if not order.same(line.party, stem):
        stem = f"{stem} - {file_names.part(line.party)}"
    if line.role and line.role not in re.findall(r"[a-z]+", stem.lower()):
        stem = f"{stem} ({line.role})"
    stem = stem[: MAX_NAME - len(path.suffix)].rstrip(" .")
    name = f"{stem}{path.suffix}"
    if name.casefold() in taken:
        name = f"{stem} - line {line.n}{path.suffix}"
    taken.add(name.casefold())
    return name


def _line_of(entry: dict[str, Any], plan: list[Line]) -> Line | None:
    n = entry.get("line")
    return next((ln for ln in word_lines(plan) if type(n) is int and ln.n == n), None)


def rename(
    result: dict[str, Any],
    docs: list[dict[str, Any]],
    plan: list[Line],
    read: Callable[[dict[str, Any]], bytes],
    keep: Callable[[str, bytes], Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """result.json and the made Word files with each document named for its line's party: a file it cannot
    read whole keeps its name (the line check still holds it if it has none)."""
    listed = [d for d in result.get("documents") or [] if isinstance(d, dict)]
    by_name = {str(d.get("name")): d for d in docs}
    taken = {str(d.get("file", "")).casefold() for d in listed if _line_of(d, plan) is None}
    names: dict[str, str] = {}
    moved: dict[str, dict[str, Any]] = {}
    for entry in listed:
        line, doc = _line_of(entry, plan), by_name.get(str(entry.get("file")))
        data = read(doc) if line is not None and doc is not None else b""
        if line is None or doc is None or not data:
            continue
        names[doc["name"]] = file_name(doc["name"], line, taken)
        moved[doc["name"]] = _kept_as(doc, names[doc["name"]], data, keep)
    if not names:
        return result, docs
    entries = [_entry_as(d, names) for d in result.get("documents") or []]
    return {**result, "documents": entries}, [moved.get(d["name"], d) for d in docs]


def _kept_as(doc: dict[str, Any], name: str, data: bytes, keep: Callable[[str, bytes], Any]) -> dict[str, Any]:
    """The same bytes kept under the new name, with whatever else the job noted of the document."""
    rest = {k: v for k, v in doc.items() if k not in ("name", "sha256", "size")}
    return {**rest, **dict(keep(name, data))}


def _entry_as(entry: Any, names: dict[str, str]) -> Any:
    if not isinstance(entry, dict):
        return entry
    return {**entry, "file": names.get(str(entry.get("file")), entry.get("file"))}


def _finding(file: str | None, say: str) -> dict[str, Any]:
    return {"file": file, "request": None, "code": NOT_FOLLOWED, "rule": None, "say": say}


def findings(plan: list[Line], listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Code's own findings on a planned draft: a line with no document, a line made twice, a document for no line.
    The court's form lines are code's to fill, never the drafter's: they are not looked for here."""
    plan = word_lines(plan)
    if not plan:
        return []
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for entry in listed:
        line = _line_of(entry, plan)
        if line is None:
            say = 'This document is for no line of the plan: give its "line", or leave it out.'
            out.append(_finding(entry["file"], say))
            continue
        if line.n in seen:
            out.append(_finding(entry["file"], f"Line {line.n} has more than one document: make one."))
        seen.add(line.n)
    for ln in plan:
        if ln.n not in seen:
            say = f"Line {ln.n} ({propounded.NAMES[ln.set_type]} to {_who(ln)}) has no document: make it."
            out.append(_finding(None, say))
    return out


__all__ = [
    "DEFAULT_KEY",
    "FORM_SKIPPED_KEY",
    "INDEX",
    "NEEDS_SMD",
    "NEW",
    "NEW_AND_REVISION",
    "NOT_A_REQUEST",
    "REPLY",
    "REPLY_ENDED",
    "REVISION",
    "NOT_FOLLOWED",
    "ORDER_NOTE",
    "NO_SET",
    "ORDER",
    "STILL_UNCLEAR",
    "Line",
    "brief",
    "check_brief",
    "file_name",
    "findings",
    "form_lines",
    "forms_ready",
    "index_step",
    "lines",
    "of",
    "order_notes",
    "order_step",
    "rename",
    "reply_ended",
    "reply_lines",
    "reply_step",
    "word_lines",
]
