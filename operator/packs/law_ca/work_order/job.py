"""The request planner's first step, dry: the law pack's ``work_order`` kind (planner design v2, PR 1).

It turns one request into a work order (records_contract.order) and sends, files and asks nothing: no effect
is declared, so nothing on a seat changes. Code decides every field; the agent runs only point at the
complaint's defendant block, and code admits it (block.py).

Steps (kind.toml declares them):

1. ``index`` (code, unpaid): the matter's listing; its pleadings listed by name (complaint, amendment,
   cross-complaint, dismissal, answer) and the operative complaint chosen by its name's amendment; that
   complaint's page 1 text kept with the sha256 of the text it came from; the matter's party records; the
   request's own words (subject and new text, quoted history cut off) and the sets it asks for, read by the
   kind's own code (propounded.read).
2. ``block`` (agent): two independent reads, ``block:1`` and ``block:2``, neither seeing the other, each with
   one more run when it leaves no usable file; none when there is no complaint page to read.
3. ``plan`` (code, unpaid): the block admitted or refused (block.admit), and the order planned by the shared
   rules (records_contract.order.plan), kept as ``order.json``.
4. ``settle`` (code, unpaid): a held ending holds the job under its own stop; any other finishes it.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common
from packs.law_ca.documents import propounded
from packs.law_ca.work_order import block as block_mod
from records_contract import matters, order
from workrunner.api import CheckVerdict, Ctx, Done, NeedHelp, Outcome, Retry

BRIEFS = "v1"
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"
WORK_FAILED = "work_failed"
BLOCK = "block.json"
#: Each read's keys: its first, and the one more run a read that left no usable file gets.
BLOCK_RUNS = (("block:1", "block:1:again"), ("block:2", "block:2:again"))
BLOCK_CEILING_MICROS = 1_000_000
RUN_TIMEOUT_S = 1200
#: The kinds whose work is served on a party: an order has one line per party for these.
TAKES_PARTY = ("discovery_set",)
#: The page a caption is read from.
PAGE = 1


class Unusable(ValueError):
    """A read left no file code can use."""


def _row(raw: dict[str, Any]) -> dict[str, str]:
    return {"id": str(raw["id"]), "name": str(raw.get("name") or ""), "folder": str(raw.get("folder") or "")}


def pleadings(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """The matter's own pleadings by file name, each with its kind (block.pleading_kind): only files in its
    pleadings folder (block.own_pleading), never an exemplar, a form or the library."""
    out = []
    for r in rows:
        if not block_mod.own_pleading(r):
            continue
        kind = block_mod.pleading_kind(r["name"])
        if kind is not None:
            out.append({**r, "kind": kind})
    return out


#: A role that makes our client a defendant: "Defendant" or "Defendants", never "Cross-Defendant".
_DEFENDS = re.compile(r"(?i)^\s*defendants?\b(?!\s*-)")


def defends(role: Any) -> bool:
    """Whether a client record's role makes our client a defendant ("Cross-Defendant" does not)."""
    return bool(_DEFENDS.match(str(role)))


def _records(raw: Any) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    """The matter's other-side party names, its client names, and whether our client is a defendant (a
    client record whose role is defendant)."""
    rows = [p for p in (raw or {}).get("parties") or [] if isinstance(p, dict)]
    other = tuple(str(p["name"]) for p in rows if p.get("side") == "other" and p.get("name"))
    clients = tuple(str(p["name"]) for p in rows if p.get("side") == "client" and p.get("name"))
    defend = any(p.get("side") == "client" and any(defends(r) for r in p.get("roles") or []) for p in rows)
    return other, clients, defend


def _text(ctx: Ctx, matter: str, file_id: str) -> bytes:
    return Path(str(ctx.read("file_text", {"matter": matter, "file": file_id})["path"])).read_bytes()


def _page_one(ctx: Ctx, matter: str, complaint: dict[str, str] | None) -> dict[str, Any]:
    """The complaint's page 1 as printed, and its caption column (block.caption_column), which the reads see."""
    if complaint is None:
        return {}
    data = _text(ctx, matter, complaint["id"])
    page = data.decode("utf-8", errors="replace").split("\f")[PAGE - 1]
    return {
        "file_id": complaint["id"],
        "text_sha256": hashlib.sha256(data).hexdigest(),
        "page": PAGE,
        "page_ref": dict(ctx.keep("page1-whole.txt", page.encode("utf-8"))),
        "column_ref": dict(ctx.keep("page1.txt", block_mod.caption_column(page).encode("utf-8"))),
    }


def _does(ctx: Ctx, matter: str, found: list[dict[str, str]]) -> dict[str, Any]:
    """The true names the matter's Doe amendments give, read by code from each one's text; ``unread`` when
    one's name cannot be read (the order is then held, never planned without it)."""
    names, unread = [], False
    for p in (p for p in found if p["kind"] == "doe_amendment"):
        got = block_mod.doe_name(_text(ctx, matter, p["id"]).decode("utf-8", errors="replace"))
        unread = unread or got is None
        names += [got] if got else []
    return {"names": names, "unread": unread}


def index_step(ctx: Ctx) -> Outcome:
    """The listing's pleadings, the operative complaint's page 1, the party records and the request's words."""
    given = ctx.inputs()
    matter = str(given["matter"])
    listed = Path(str(ctx.read("listing", {"matter": matter})["path"]))
    rows = [_row(r) for r in json.loads(listed.read_text(encoding="utf-8")) if isinstance(r, dict) and r.get("id")]
    found = pleadings(rows)
    complaint = block_mod.operative([p for p in found if p["kind"] == "complaint"])
    record, clients, defend = _records(ctx.read("matter_parties", {"matter": matter}))
    request = f"{given.get('subject') or ''}\n{matters.new_text(str(given['ask']))}".strip()
    kind = str(given["kind"])
    sets = propounded.read(request).sets if kind == "discovery_set" else ()
    return Done(
        {
            "briefs": BRIEFS, "pleadings": found, "complaint": complaint, "caption": _page_one(ctx, matter, complaint),
            "record": list(record), "clients": list(clients), "ours_defend": defend, "request": request,
            "does": _does(ctx, matter, found), "dismissals": [p["name"] for p in found if p["kind"] == "dismissal"],
            "request_sha256": hashlib.sha256(request.encode("utf-8")).hexdigest(), "sets": list(sets),
        }
    )  # fmt: skip


def span_of(value: Any) -> str | None:
    """A read's span: a string, or None when it said the page has none; Unusable for anything else."""
    if not isinstance(value, dict) or "span" not in value:
        raise Unusable("block.json without a span")
    span = value["span"]
    if span is not None and not isinstance(span, str):
        raise Unusable("a span that is not text")
    return span


def _read(ctx: Ctx, keys: tuple[str, ...], brief: str, reads: list[Any]) -> tuple[str | None, int] | str:
    """One read's span, run once more when its file is unusable; the stop's tried line otherwise."""
    spent = 0
    for key in keys:
        reply = ctx.work(key, brief, reads=reads, timeout_s=RUN_TIMEOUT_S, max_cost_micros=BLOCK_CEILING_MICROS)
        spent += common.usage(reply)
        if not reply.get("ok") and reply.get("error_code") != "no_output":
            return f"{key}: {reply.get('error_code') or 'failed'}"
        try:
            return span_of(common.json_out(ctx, reply, BLOCK)), spent
        except Unusable:
            continue
    return f"{keys[0]}: no usable file after one more run"


def block_step(ctx: Ctx) -> Outcome:
    """Two independent reads of page 1, each pointing at one span; none without a complaint page."""
    planned = ctx.result_of("index")
    caption = planned["caption"]
    if not caption:
        return Done({"spans": None, "usage_micros": 0})
    brief = common.brief("block", planned["briefs"], BRIEF_DIR, BRIEFS)
    reads = [common.ref(caption["column_ref"], "page1.txt")]
    spans: list[str | None] = []
    spent = 0
    for keys in BLOCK_RUNS:
        if ctx.should_pause():
            return Retry()
        got = _read(ctx, keys, brief, reads)
        if isinstance(got, str):
            return NeedHelp(WORK_FAILED, tried=got)
        spans.append(got[0])
        spent += got[1]
    return Done({"spans": spans, "usage_micros": spent})


def plan_step(ctx: Ctx) -> Outcome:
    """The block admitted or refused by code, then the order by the shared rules; kept as order.json."""
    given, planned = ctx.inputs(), ctx.result_of("index")
    spans = ctx.result_of("block")["spans"]
    caption = planned["caption"]
    admitted, refused = None, None
    if caption and spans is not None:
        column = ctx.kept(caption["column_ref"]).decode("utf-8")
        page = ctx.kept(caption["page_ref"]).decode("utf-8")
        got = block_mod.admit(spans[0], spans[1], column, page)
        if isinstance(got, str):
            refused = got
        else:
            admitted = order.Admitted(
                block=got.block, role=got.role, file_id=caption["file_id"], sha256=caption["text_sha256"],
                page=caption["page"], quote=got.quote,
            )  # fmt: skip
    req = order.Request(
        ref=str(given.get("request_ref") or ""), text=planned["request"], text_sha256=planned["request_sha256"],
        kind=str(given["kind"]), matter=str(given["matter"]), takes_party=str(given["kind"]) in TAKES_PARTY,
        sets=tuple(planned["sets"]), record=tuple(planned["record"]), ours_defend=bool(planned["ours_defend"]),
        clients=tuple(planned["clients"]), doe_names=tuple(planned["does"]["names"]),
        doe_unread=bool(planned["does"]["unread"]), dismissals=tuple(planned["dismissals"]),
    )  # fmt: skip
    made = order.plan(req, admitted)
    made["reads"] = {"spans_agree": bool(spans) and spans[0] == spans[1], "admitted": admitted is not None,
                     "refused": refused, "complaint": bool(caption), "pleadings": len(planned["pleadings"])}  # fmt: skip
    made["reply_lines"] = order.reply_lines(made)
    made["order_ref"] = common.keep_json(ctx, "order.json", {k: v for k, v in made.items() if k != "order_ref"})
    return Done(made)


def settle_step(ctx: Ctx) -> Outcome:
    """A held ending holds the job under its own stop (nothing runs); any other finishes it."""
    made = ctx.result_of("plan")
    if made["ending"] in order.HELD:
        return NeedHelp(str(made["ending"]), tried=f"order {made['ending']}")
    return Done({"ending": made["ending"], "lines": len(made["lines"])})


STEPS = {"index": index_step, "block": block_step, "plan": plan_step, "settle": settle_step}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    try:
        return STEPS[step_id](ctx)
    except common.BriefTooNew as exc:
        return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """The runner checks nothing a read said: code admitted or refused the block (block.admit)."""
    return CheckVerdict(ok=True)


__all__ = [
    "BLOCK_RUNS",
    "BRIEFS",
    "TAKES_PARTY",
    "block_step",
    "check_step",
    "index_step",
    "defends",
    "plan_step",
    "pleadings",
    "run_step",
    "settle_step",
    "span_of",
]
