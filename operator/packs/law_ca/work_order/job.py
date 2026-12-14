"""The request planner, dry: the law pack's ``work_order`` kind (planner design v2, PR 1, as reworked 2026-12-09).

Judgment goes to an agent; code keeps the safety lines (records_contract.order). The kind sends, files and
asks nothing: no effect is declared, so nothing on a seat changes.

Steps (kind.toml declares them):

1. ``index`` (code, unpaid): the matter's listing, its party records (other side and client) and the
   request's own words (subject and new text, quoted history cut off), kept for the read.
2. ``read`` (agent), two runs:
   * ``pick``: from the listing, which of the matter's filed papers, and which of its saved emails (a
     dismissal signed and not yet filed is known only from one), tell who the defendants are (at most
     :data:`MAX_OPEN` in all, each an id of the listing);
   * ``read``: those files' text, which code fetched and pinned by sha256 (doc_pages ``file_text``: a scanned
     page as the seat's page store already transcribed it, an email's head and body), with the request and
     the records; it returns the structured answer (records_contract.order ``ANSWER_KEYS``), each planned
     party's role from :data:`ROLES` when the papers state it.
   Each dismissal the read claims is read a second time on its cited page by a separate run (``set_reads``
   ``dismissal_reads``), and which sets each party gets is decided from the read's cell table and a second,
   independent text read that must agree with it (``decide_sets``, work_order/set_reads.py).
   Code checks the answer (``order.build``): a failed check is the stop ``order_check_failed``, which the
   runner's second agent may send back to the read once (kind.toml ``second = true``, ``second_rounds = 1``),
   and then holds; an unsure answer or too many lines holds. A passing answer is the order, kept as
   ``order.json``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common
from packs.law_ca.documents import propounded, second_look
from packs.law_ca.work_order import page_read, papers, set_reads
from records_contract import matters, order, set_names
from workrunner.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

#: v2 (2026-12-11): the pick may choose the matter's saved emails, the read may leave a party out on a dismissal
#: signed and not yet filed, and may give a party's role from ``ROLES``.
#: v3 (2026-12-13): the read is told the kind's set types and what a request naming none means, both from code
#: (``{set_types}``, ``{default_sets}``: form interrogatories among them), and may give each defendant's kind
#: and the caption's county, case number and first plaintiff with quotes (records_contract.order ``case_of``).
#: v4 (2026-12-13, one home for the sets): the read declares one entry per set type the words mention, a general
#: ask and an answer's mode (records_contract.order ``read_of``) in place of ``scope.set_types`` and
#: ``form_interrogatories``; the kind decides the lines (packs/law_ca/documents/sets_decided.py). A read of an
#: older brief is adapted to that shape by code (``v4_of``), so there is one decision.
#: v5 (2026-12-13, two reads): the read gives the cell table of which sets each party gets (``refs``, ``cells``,
#: ``passing``) in place of v4's sets, general ask and answer mode, and each claimed dismissal's effect and signing
#: words; a second, independent text read (work_order/set_reads.py) must agree with it. A job indexed on v4 or
#: older keeps its own brief for the papers read; its sets part is ignored and the text stand-in reads for it.
BRIEFS = "v5"
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"
WORK_FAILED = "work_failed"
PICK, ANSWER = "pleadings.json", "order_read.json"
PICK_RUNS = ("pick", "pick:again")
READ_RUNS = ("read", "read:again")
#: The most distinct papers one read opens (papers.py ``MAX_OPEN``; the never-cut classes aside).
MAX_OPEN = papers.MAX_OPEN
#: The most lines one order may carry (parties times set types).
MAX_LINES = 30
PICK_CEILING_MICROS = 500_000
READ_CEILING_MICROS = 3_000_000
RUN_TIMEOUT_S = 1800
#: The kinds an order is made for, and the set types each may plan (the allowed types: form interrogatories
#: among them). What a request that names none means is the index's own record (documents/planned.py).
SET_TYPES = {"discovery_set": propounded.SETS}
#: What a request that names no set means, per kind, when the index kept none (the work order's own index).
DEFAULT_SETS = {"discovery_set": propounded.DEFAULT_SETS}


def _listed(values: Any) -> str:
    return " | ".join(json.dumps(str(v)) for v in values) or "none"


#: The roles a planned party may carry, per kind, each with a quote from the papers (records_contract.order
#: ``_roles``): the driver of the vehicle, its owner, or the employer of either. A closed list: any other is
#: refused, and a role the papers do not settle is left out or said unsure.
ROLES = {"discovery_set": ("driver", "owner", "employer")}


class Unusable(ValueError):
    """A run left no file code can use."""


def _row(raw: dict[str, Any]) -> dict[str, str]:
    return {"id": str(raw["id"]), "name": str(raw.get("name") or ""), "folder": str(raw.get("folder") or "")}


def _records(raw: Any) -> dict[str, list[str]]:
    """The matter's party records: the other side's names and the client's."""
    rows = [p for p in (raw or {}).get("parties") or [] if isinstance(p, dict) and p.get("name")]
    return {side: [str(p["name"]) for p in rows if p.get("side") == side] for side in ("other", "client")}


#: How the firm's answer to a kind's question is set beside the request the reads are given.
ANSWER_HEAD = set_reads.ANSWER_HEAD


def index_step(ctx: Ctx, answer: str | None = None) -> Outcome:
    """The listing, the party records and the request's own words, kept for the read. ``answer``: the firm's
    answer to a question the kind asked before planning (documents/planned.py), read with the request."""
    given = ctx.inputs()
    matter = str(given["matter"])
    listed = Path(str(ctx.read("listing", {"matter": matter})["path"]))
    rows = [_row(r) for r in json.loads(listed.read_text(encoding="utf-8")) if isinstance(r, dict) and r.get("id")]
    records = _records(ctx.read("matter_parties", {"matter": matter}))
    request = f"{given.get('subject') or ''}\n{matters.new_text(str(given['ask']))}".strip()
    if answer:
        request = f"{request}\n\n{ANSWER_HEAD}\n{answer.strip()}"
    return Done(
        {
            "briefs": BRIEFS, "listing": rows, "records": records, "request": request,
            "request_sha256": hashlib.sha256(request.encode("utf-8")).hexdigest(),
            "listing_ref": common.keep_json(ctx, "listing.json", rows),
            "records_ref": common.keep_json(ctx, "records.json", records),
            "request_ref": dict(ctx.keep("request.txt", request.encode("utf-8"))),
        }
    )  # fmt: skip


def picked(value: Any, listing: list[dict[str, str]], email_hits: list[str] | tuple[str, ...] = ()) -> papers.Chosen:
    """The papers to open (packs/law_ca/work_order/papers.py ``chosen``): code chooses the complaints,
    amendments, dismissals and cross-complaints by the law's names for them, and the pick run's list is only a
    ranking for the rest. Thirteen picks are cut to the room, never refused; an id not in the listing is
    skipped. ``email_hits``: the saved emails code found that may show a dismissal (workrunner_adapters/
    order_pages.py), opened beside the papers, outside the cap. Unusable only when a pick file has no list and
    code finds no paper by name either."""
    files = value.get("files") if isinstance(value, dict) else None
    got = papers.chosen(listing, files if isinstance(files, list) else [], email_hits)
    if not got.ids:
        raise Unusable("pleadings.json without a usable list of files, and no paper named as a pleading")
    return got


def _usable(ctx: Ctx, keys: tuple[str, ...], brief: str, reads: list[Any], ceiling: int, take: Any) -> Any:
    """A run's file as ``take`` reads it, run once more when it is unusable; the stop's tried line otherwise."""
    for key in keys:
        reply = ctx.work(key, brief, reads=reads, timeout_s=RUN_TIMEOUT_S, max_cost_micros=ceiling)
        if not reply.get("ok") and reply.get("error_code") != "no_output":
            return f"{key}: {reply.get('error_code') or 'failed'}"
        try:
            return (take(common.json_out(ctx, reply, PICK if key.startswith("pick") else ANSWER)),)
        except Unusable:
            continue
    return f"{keys[0]}: no usable file after one more run"


def _opened(ctx: Ctx, matter: str, chose: papers.Chosen, record: list[str],
            listing: list[dict[str, str]]) -> tuple[dict[str, Any], list[Any]]:  # fmt: skip
    """Each chosen paper read once (papers ``open_distinct``: a copy under another id, or a near copy, opens
    once and its id resolves to the one kept), its pages and sha256 pinned. The read is served what papers
    ``served`` gives of a long file; code checks quotes against every page. Also: the names code saw after
    "Defendant" in the complaints (papers ``seen``), the opened files that are saved emails, and the counts of
    papers cut for room, dropped as copies and unreadable."""
    got = papers.open_distinct(chose.ids, lambda fid: ctx.read("file_text", {"matter": matter, "file": fid}))
    # The scanned pleading pages no store holds, read by machine within its cap (page_read.py), merged into the
    # pages, bytes and sha256 before anything is kept, so each pin is of the text the read is given.
    pages_read = page_read.read(ctx, matter, got, chose.classes)
    pages, sha = dict(got.pages), dict(got.sha256)
    for alias, kept in got.aliases.items():
        pages[alias], sha[alias] = got.pages[kept], got.sha256[kept]
    reads, names, seen = [], {}, []
    for n, fid in enumerate(got.pages, 1):
        cls = chose.classes.get(fid)
        text = "\f".join(papers.served(got.pages[fid], cls, record))
        reads.append(common.ref(dict(ctx.keep(f"file-{n}.txt", text.encode("utf-8"))), f"file-{n}.txt"))
        names[f"file-{n}.txt"] = fid
        if cls == papers.COMPLAINT:
            seen += [s for s in papers.seen(got.pages[fid]) if not any(order.same(s, x) for x in seen)]
    reads.append(common.ref(common.keep_json(ctx, "opened.json", names), "opened.json"))
    emails = tuple(fid for fid in pages if fid in chose.emails or fid in _emails(listing))
    counts = {"opened": len(got.pages), "not_opened": chose.not_opened, "aliases": dict(got.aliases),
              "unreadable": len(got.unreadable)} | page_read.summary(pages_read)  # fmt: skip
    return {"pages": pages, "sha256": sha, "seen": tuple(seen), "emails": emails, "counts": counts,
            "pages_read": pages_read}, reads  # fmt: skip


def _machine_read(made: dict[str, Any], pages_read: page_read.PageReads, record: list[str]) -> None:
    """Each planned party's source marked ``machine`` when it is on a page read by machine; such a party whose
    name matches no party record gets the note asking the firm to confirm its spelling (page_read.py)."""
    for party in made.get("parties") or []:
        source = party.get("source")
        if not isinstance(source, dict):
            continue
        source["machine"] = page_read.machine(source, pages_read)
        name = str(party.get("name_as_printed") or "")
        if source["machine"] and not any(order.same(name, r) for r in record):
            made.setdefault("notes", []).append(page_read.MACHINE_NOTE.format(name=name))


def _email_hits(ctx: Ctx, matter: str, records: list[str]) -> dict[str, Any]:
    """The saved emails that may show a dismissal, found by their words at $0 (the doorway's ``email_hits``
    read, workrunner_adapters/order_pages.py): ``{"hits": [ids newest first], "unread": n}``. A doorway that
    cannot answer gives none, never a hold: the pick may still choose an email."""
    try:
        got = ctx.read("email_hits", {"matter": matter, "records": records})
    except (KeyError, ValueError, OSError):
        got = {}
    got = got if isinstance(got, dict) else {}
    hits = [str(h) for h in got.get("hits") or [] if isinstance(h, str)]
    unread = got.get("unread")
    return {"hits": hits, "unread": unread if type(unread) is int else 0}


def _emails(listing: list[dict[str, str]]) -> set[str]:
    """The listing's ids that are saved emails by their name (an email shows a dismissal signed, never filed)."""
    return {r["id"] for r in listing if Path(str(r.get("name") or "")).suffix.lower() in papers.EMAILS}


def decide_sets(ctx: Ctx, kind: str, made: dict[str, Any], index: dict[str, Any], defaults: Any,
                answer: str | None = None, fresh: bool = False) -> Any:  # fmt: skip
    """Which sets each planned party gets, from two reads that must agree (work_order/set_reads.py ``decide``):
    read A is the papers read's own table (``made["read"]``) on brief v5, the text stand-in on an older one."""
    request = str(index.get("request") or "").split(ANSWER_HEAD)[0].strip()
    return set_reads.decide(
        ctx, briefs=str(index.get("briefs") or BRIEFS), read_a=made.get("read"), request=request,
        parties=list(made.get("parties") or []), set_types=SET_TYPES.get(kind, ()), defaults=tuple(defaults),
        answer=answer, fresh=fresh, stated=made.get("stated_count"),
    )  # fmt: skip


def read_step(ctx: Ctx) -> Outcome:
    """The papers chosen, read, and the answer checked by code; the order when every check holds, with its lines
    as the one decision of which sets each party gets (``decide_sets``) makes them for a kind that makes sets.
    Dry: an unsettled decision leaves no line and says why (``unsettled``), never asks."""
    kind = str(ctx.inputs()["kind"])
    got = read(ctx, kind, "index")
    if not isinstance(got, Done) or kind not in SET_TYPES:
        return got
    from packs.law_ca.documents import sets_decided  # the kind's decision: imported where a dry order uses it

    made, index = dict(got.result), ctx.result_of("index")
    defaults = index.get("default_sets") or DEFAULT_SETS.get(kind, ())
    decided = decide_sets(ctx, kind, made, index, defaults)
    if decided.settled:
        made = sets_decided.with_lines(made, decided, kind, str(ctx.inputs()["matter"]))
    made = {**made, "unsettled": [g.why for g in decided.gaps], "reply_lines": order.reply_lines(made)}
    common.keep_json(ctx, "order.json", made)
    ctx.save(made)
    return Done(made)


def read(ctx: Ctx, kind: str, index: str) -> Outcome:
    """``read_step`` for a job of ``kind`` whose index step is ``index``: this kind's own, or a document kind
    that plans its request before drafting (packs/law_ca/documents/planned.py). The firm's answer to a question
    the kind asked is never read here: the papers read is not paid for again (design of #4611, section 3); the
    answer's own two text reads read it (``decide_sets``)."""
    given = ctx.inputs()
    planned = ctx.result_of(index)
    if ctx.should_pause():
        return Retry()
    base = [common.ref(planned["request_ref"], "request.txt")]
    pick_brief = common.brief("pick", planned["briefs"], BRIEF_DIR, BRIEFS)
    hits = _email_hits(ctx, str(given["matter"]), list(planned["records"]["other"]))
    got = _usable(ctx, PICK_RUNS, pick_brief, [*base, common.ref(planned["listing_ref"], "listing.json")],
                  PICK_CEILING_MICROS, lambda v: picked(v, planned["listing"], hits["hits"]))  # fmt: skip
    if isinstance(got, str):
        return NeedHelp(WORK_FAILED, tried=got)
    texts, opened = _opened(ctx, str(given["matter"]), got[0], list(planned["records"]["other"]), planned["listing"])
    roles = " | ".join(json.dumps(r) for r in ROLES.get(kind, ())) or "none"
    defaults = planned.get("default_sets") or DEFAULT_SETS.get(kind, ())
    read_brief = (
        common.brief("read", planned["briefs"], BRIEF_DIR, BRIEFS)
        .replace("{roles}", roles)
        .replace("{set_types}", _listed(SET_TYPES.get(kind, ())))
        .replace("{default_sets}", _listed(defaults))
    )
    brief = second_look.with_note(read_brief, ctx.second_note())
    reads = [*base, common.ref(planned["records_ref"], "records.json"), *opened]
    briefs = str(planned["briefs"])
    got_read: Any = _usable(ctx, READ_RUNS, brief, reads, READ_CEILING_MICROS, lambda v: _answer(v, briefs))
    if isinstance(got_read, str):
        return NeedHelp(WORK_FAILED, tried=got_read)
    facts = order.Facts(
        request=planned["request"], pages=texts["pages"], sha256=texts["sha256"],
        record=tuple(planned["records"]["other"]), clients=tuple(planned["records"]["client"]),
        set_types=tuple(SET_TYPES.get(kind, ())), max_lines=MAX_LINES, roles=tuple(ROLES.get(kind, ())),
        emails=texts["emails"], seen=texts["seen"],
    )  # fmt: skip
    req = order.Request(ref=str(given.get("request_ref") or ""), text_sha256=planned["request_sha256"], kind=kind,
                        matter=str(given["matter"]))  # fmt: skip
    # Each dismissal the read claims, read a second time on its cited page by a separate run (set_reads.py).
    seconds = set_reads.dismissal_reads(ctx, got_read[0], texts["pages"])
    made = order.build(req, got_read[0], facts, seconds)
    made.update(texts["counts"], email_hits=len(hits["hits"]), emails_unread=hits["unread"])
    _machine_read(made, texts["pages_read"], list(planned["records"]["other"]))
    made["reply_lines"] = order.reply_lines(made)
    common.keep_json(ctx, "order.json", made)
    ctx.save(made)
    if made["ending"] in order.HELD:
        return NeedHelp(made["ending"], tried=f"{made['ending']}: {', '.join(made['problems']) or 'held'}")
    return Done(made)


def v4_of(answer: dict[str, Any]) -> dict[str, Any]:
    """A read in the v4 shape (records_contract.order ``read_of``). A read of brief v3 or older (a job indexed
    before v4, read on its own brief) is adapted by code:

    * a scope quote that names no set ("Please propound discovery to Jane Doe") is a general ask for every
      covered party, with no set entries (the usual sets are the kind's decision), never a "for all" claim per
      set quoting words that name none;
    * a scope quote that names a set: each ``scope.set_types`` entry is a set asked "for all" with that quote;
    * the form, when the read gave ``form_interrogatories`` with a quote that names the form, takes that read's
      lists and quotes, in either case.

    A v4 read, or an answer with no usable scope, is returned as it is (the order's checks then judge it)."""
    if order.is_v4(answer):
        return answer
    scope = answer.get("scope")
    if not isinstance(scope, dict) or not isinstance(scope.get("set_types"), list):
        return answer
    quote = scope.get("quote")
    general = None if set_names.types(str(quote or "")) else {"for": "all", "quote": quote}
    form = answer.get("form_interrogatories")
    form = form if isinstance(form, dict) else {}
    form_named = any(
        propounded.FROGS in set_names.types(str(form.get(k) or "")) for k in ("for_quote", "not_for_quote")
    )
    sets = []
    for set_type in scope["set_types"]:
        entry = {"set_type": set_type, "for": "all", "for_quote": quote, "not_for": None, "not_for_quote": None}
        if set_type == propounded.FROGS and form_named:
            entry.update({k: form.get(k) for k in ("for", "for_quote", "not_for", "not_for_quote")})
        elif general is not None:
            continue
        sets.append(entry)
    rest = {k: v for k, v in answer.items() if k != "form_interrogatories"}
    scope_rest = {k: v for k, v in scope.items() if k != "set_types"}
    return {**rest, "scope": scope_rest, "sets": sets, "general": general, "answer_mode": None}


def _answer(value: Any, briefs: str = BRIEFS) -> dict[str, Any]:
    """The read's file as an object: a v5 read with its cell table's lists (code verifies the table itself:
    sets_decided ``table``), a v4 read in its shape, an older one adapted (``v4_of``). A read whose sets are not
    in its brief's shape is unusable, so the run goes once more (never a question to the firm)."""
    if not isinstance(value, dict):
        raise Unusable("order_read.json is not an object")
    if set_reads.number(briefs) >= 5:
        if not all(isinstance(value.get(k), list) for k in ("refs", "cells")):
            raise Unusable("order_read.json without its cell table")
        return {**value, "passing": value.get("passing") if isinstance(value.get("passing"), list) else []}
    if set_reads.number(briefs) >= 4 and order.read_of(value) is None:
        raise Unusable("order_read.json without its sets in the declared shape")
    return v4_of(value)


STEPS = {"index": index_step, "read": read_step}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    try:
        return STEPS[step_id](ctx)
    except common.BriefTooNew as exc:
        return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """The runner checks nothing more: code checked the answer in the step (records_contract.order)."""
    return CheckVerdict(ok=True)


__all__ = [
    "BRIEFS",
    "DEFAULT_SETS",
    "MAX_LINES",
    "MAX_OPEN",
    "PICK_RUNS",
    "READ_RUNS",
    "ROLES",
    "SET_TYPES",
    "check_step",
    "decide_sets",
    "index_step",
    "picked",
    "read",
    "read_step",
    "run_step",
    "v4_of",
]
