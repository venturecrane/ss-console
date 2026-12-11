"""`map` in the visit-first form with the fact-list writer
(``chronology.visit_writer: fact_list``). Paid.

For each visit, every packet is EXTRACTED on its own, in chunks of at most
``levers.visit_extract_pages`` pages (``medchron/visits/fact_chunks``), one
request per chunk (``prompts/visit-extract-system.md``: rows, never prose; a
later part never sees an earlier part's answer), each chunk then read once
more for what its rows missed (the GAP PASS, ``prompts/visit-gap-system.md``,
``levers.visit_gap_pass``), the rows of all its packets are MERGED and
nothing in a row's words is changed (``medchron/visits/facts_merge``), and the
entry is WRITTEN once from the list (``medchron/visits/fact_write``),
checked by code and repaired once. Each packet's map file is written by code
from its extract and the visit's entry (``fact_rows.map_text``), so assemble,
the re-cut, coverage and the Limitations sentence read what they always read.

Every paid answer is saved by the hash of its request (``saved_answers``,
``visit_answers/``): a resume, or a re-cut that leaves a packet's text as it
was, pays nothing for it. Each visit is worked through on every run, the
saved answers making the unchanged ones $0, so a visit that a re-cut changed
is written again from its new rows. Usage rows go to ``usage.jsonl`` labelled
by packet (``NN`` the extract of a packet read whole, ``NN.xK`` and ``NN.gK``
chunk K's extract and gap, ``NN.write`` the visit's write requests, under its
first packet), so ``visit_price`` re-prices from what was spent.

What each visit came to is recorded in ``visit_facts/<vid>.json``: rows
extracted, rows that did not parse, rows after the merge, the
entry's words and ceiling, over the ceiling, rows missing and numbers stray
after the repair, repeats, and the rows themselves. A stray number left after
the repair holds the job under the number class in ``visit_check``
(``held_numbers``).

A request with no valid answer after its attempts fails the stage resumable
(``compose.INFRA_EXIT``): the answers that came back are kept.

A VISIT WITH NO ROW (2026-12-05: a redo held at map on three visits whose
first packet carried no entry). A chunk whose every row was dropped (a page
it does not show, or a row that does not parse) is asked ONCE more, with
``RETRY_NOTE`` added to its request (a new request, paid; every other saved
answer is unchanged). A visit with no row after that:

* nothing was dropped and a page carries care by the listing's guards
  (``care_on``: a care heading or sentence, a drug or a labelled value): a
  real note may hold a fact the extract missed, so the visit goes to the
  prose writer (``to_prose``, ``prose_rows``; ``compose_visits._write``).
* nothing was dropped and no page carries care: its pages hold no medical
  fact. Its first packet's map says so (``NO_FACT``), which the entry count
  accepts (``compose_visits``), ``visit_check`` does not count it a visit
  without an entry, the Limitations lists its pages (``no_fact_pages``), and
  the delivered row counts it (``redo.visit_counts``). Its record says
  ``no_fact``.
* rows were dropped: a fault. Its map holds no entry, so the map holds the
  job, and its record and ``visit_holds.json`` name why (``held``).
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from .. import llm
from ..limits import LimitHold
from ..medchron.visits import (
    fact_chunks as FK,
    fact_rows as FR,
    fact_write as FW,
    facts_check as FC,
    facts_merge as FM,
    record as R,
)
from . import saved_answers as SA
from .base import StageRun, append_jsonl

EXTRACT, WRITE, GAP = "visit-extract-system", "visit-write-system", "visit-gap-system"
ANSWERS = "visit_answers"
DIR = "visit_facts"
STAGE = "compose"
#: Token caps: a large packet lists hundreds of rows.
EXTRACT_TOKENS, WRITE_TOKENS, RETRY_TOKENS = 32_000, 32_000, 64_000
#: Added to a chunk's request once when every row of its answer was dropped (A VISIT WITH NO ROW).
RETRY_NOTE = (
    "\n\n(Read again: every row of the last answer named a page this request does not show or did not parse. "
    "Name each row's file and page exactly as the FILE and PAGE headers print them.)"
)
#: A visit's first packet map when its pages hold no medical fact (A VISIT WITH NO ROW).
NO_FACT = "none in this chunk: no medical fact on these pages"
WORKERS = 8


@dataclass
class Ctx:
    sr: StageRun
    d: Path
    model: str
    systems: dict[str, str]
    hd: Any
    omit: bool
    per_row: float
    failed: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    #: One lock per request text: two visits asking the same thing at once pay once
    #: and never write the same saved-answer file together.
    asking: dict[str, threading.Lock] = field(default_factory=dict)
    #: A $0 count (``map_resume``): saved answers are read, nothing is asked; `reused` and `wanted` tally them.
    dry: bool = False
    reused: int = 0
    wanted: int = 0

    def usage(self, label: str, max_tokens: int) -> Callable[[Any], None]:
        def row(r: Any) -> None:
            u = getattr(r, "usage", None)
            with self.lock:
                append_jsonl(self.d / "usage.jsonl", {"chunk": label, "in": int(getattr(u, "input_tokens", 0) or 0),
                                                      "out": int(getattr(u, "output_tokens", 0) or 0),
                                                      "stop": getattr(r, "stop_reason", None), "max_tokens": max_tokens})  # fmt: skip

        return row

    def ask(self, prompt: str, kind: str, label: str, user: str, validate: Any, key: str, max_tokens: int) -> Any:
        with self.lock:
            one = self.asking.setdefault(SA.request_hash(self.systems[prompt], self.model, user), threading.Lock())
        with one:
            return self._ask(prompt, kind, label, user, validate, key, max_tokens)

    def _ask(self, prompt: str, kind: str, label: str, user: str, validate: Any, key: str, max_tokens: int) -> Any:
        if self.dry:
            got = SA.saved(self.systems[prompt], self.model, user, self.d / ANSWERS, kind, validate)
            with self.lock:
                self.reused, self.wanted = self.reused + (got is not None), self.wanted + (got is None)
            if got is None:
                raise SA.AskFailed(kind, key, 0, "not saved (a $0 count)")
            return got
        return SA.ask(self.sr.doorway, self.systems[prompt], self.model, user, self.d / ANSWERS, stage=STAGE,
                      kind=kind, key=key, validate=validate, max_tokens=max_tokens, retry_max_tokens=RETRY_TOKENS,
                      log=self.sr.log, on_reply=self.usage(label, max_tokens))  # fmt: skip


def context(sr: StageRun, d: Path) -> Ctx:
    from ..medchron import form as FORM, prompts
    from ..medchron.config import ADMIN_OMIT
    from .merge_falsify import Headings

    admin = FORM.of(sr)
    systems = {p: prompts.load(p, sr.cfg, admin_pages=admin) for p in (EXTRACT, WRITE, GAP)}
    systems[GAP] = f"{systems[GAP].rstrip()}\n\n{systems[EXTRACT]}"  # the gap's own task, then the extract's rules
    per_row = float(sr.cfg.get("levers", FW.LEVER) or FC.WORDS_PER_ROW)
    return Ctx(sr, d, llm.model_for(sr.cfg, "composition"), systems, Headings.from_config(sr.cfg),
               admin == ADMIN_OMIT, per_row)  # fmt: skip


def _pool(tasks: list[Callable[[], None]]) -> None:
    from ..medchron.audit.run import run_pool

    run_pool(tasks, WORKERS)


def _guarded(ctx: Ctx, what: str, fn: Callable[[], object]) -> Callable[[], None]:
    def task() -> None:
        try:
            fn()
        except LimitHold:
            raise
        except SA.AskFailed as exc:
            with ctx.lock:
                ctx.failed.append(f"{what}: {exc.reason}")
            if not ctx.dry:
                ctx.sr.log(f"compose: {what} FAILED (resumable): {exc}")

    return task


def _chunk(ctx: Ctx, row: dict[str, Any], k: int, text: str, n: int) -> tuple[dict[str, Any], list[Any], int]:
    """(chunk k's extract answer, its gap rows, how many of them parse) of packet `row` read in `n` chunks."""
    i, at = int(row["i"]), f"{row['vid']}.p{row['i']}.c{k}"
    label = str(i) if n == 1 else f"{i}.x{k}"
    got = ctx.ask(EXTRACT, "extract", label, text, FR.valid, at, EXTRACT_TOKENS)
    mine, dropped = FR.on_pages(got.get("rows") or [], text)
    if dropped and not mine:  # every row dropped: asked once more (A VISIT WITH NO ROW)
        got = ctx.ask(EXTRACT, "extract", f"{label}.r", text + RETRY_NOTE, FR.valid, f"{at}.retry", EXTRACT_TOKENS)
        mine, dropped = FR.on_pages(got.get("rows") or [], text)
    got = {**got, "rows": mine, "dropped": dropped}
    if not FK.gap_on(ctx.sr.cfg):
        return got, [], 0
    found = FR.rows_of(got, text, f"c{k}")[0]
    gap = ctx.ask(GAP, "gap", f"{i}.g{k}", FK.gap_request(text, found), FR.valid, f"{at}.gap", EXTRACT_TOKENS)
    extra, off = FR.on_pages(gap.get("rows") or [], text)
    got["dropped"] = dropped + off
    return got, extra, len(extra)


def extract_all(ctx: Ctx, rows: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Every packet's answer, by packet number: its chunks' extract answers joined, the gap rows appended
    (``gap_rows`` counts them). A packet with a failed chunk is absent and named in ``ctx.failed``."""
    most = FK.pages_lever(ctx.sr.cfg)
    cut = {int(r["i"]): FK.chunks(R.packet_text(ctx.d, r), most) for r in rows}
    got: dict[tuple[int, int], tuple[dict[str, Any], list[Any], int]] = {}

    def one(row: dict[str, Any], k: int, text: str) -> None:
        ans = _chunk(ctx, row, k, text, len(cut[int(row["i"])]))
        with ctx.lock:
            got[(int(row["i"]), k)] = ans

    _pool([_guarded(ctx, f"packet {r['i']} chunk {k} extract", lambda r=r, k=k, c=c: one(r, k, c))
           for r in rows for k, c in enumerate(cut[int(r["i"])], 1)])  # fmt: skip
    out: dict[int, dict[str, Any]] = {}
    for i, parts in cut.items():
        mine = [got.get((i, k)) for k in range(1, len(parts) + 1)]
        if all(m is not None for m in mine):
            joined = {key: [x for m in mine if m for x in m[0].get(key) or []] for key in ("rows", *FR.LISTS)}
            joined["rows"] += [x for m in mine if m for x in m[1]]
            out[i] = {**joined, "gap_rows": sum(m[2] for m in mine if m),
                      "dropped": sum(int(m[0].get("dropped") or 0) for m in mine if m)}  # fmt: skip
    return out


def rows_of_visit(ctx: Ctx, mine: list[dict[str, Any]], replies: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """The visit's rows: read, merged and numbered R1.., with the counts."""
    texts = [R.packet_text(ctx.d, p) for p in mine]
    rows: list[FM.Row] = []
    bad = 0
    for p, text in zip(mine, texts):
        got, n = FR.rows_of(replies[int(p["i"])], text, f"p{p['i']}")
        rows, bad = rows + got, bad + n + int(replies[int(p["i"])].get("dropped") or 0)
    merged, stats = FM.merge(rows)
    clean = [replace(r, id=f"R{n}") for n, r in enumerate(merged, 1)]
    gap = sum(int(replies[int(p["i"])].get("gap_rows") or 0) for p in mine)
    return {"rows": clean, "texts": texts, "extracted": len(rows), "unparsed": bad, "gap": gap,
            "merged": stats.get("rows_out", len(clean)), "by_key": stats.get("merged_by_key", 0),
            "by_words": stats.get("merged_by_words", 0)}  # fmt: skip


def _maps(ctx: Ctx, mine: list[dict[str, Any]], got: dict[str, Any], replies: dict[int, dict[str, Any]],
          entry: str, index: str) -> None:  # fmt: skip
    from ..medchron import left_out as LO

    for k, (p, text) in enumerate(zip(mine, got["texts"])):
        names = set(FR.pages(text))
        cited = {c[1] for r in got["rows"] for c in r.cites if c[1] in names} if entry else set()
        body = FR.map_text(text, replies[int(p["i"])], entry if k == 0 else "", index if k == 0 else "", cited,
                           ctx.omit)  # fmt: skip
        LO.write_map(ctx.d, f"map-{int(p['i']):02d}.md", body, ctx.omit, text)


def write_visit(ctx: Ctx, vid: str, visit: dict[str, Any], mine: list[dict[str, Any]],
                replies: dict[int, dict[str, Any]]) -> dict[str, Any]:  # fmt: skip
    """One visit: rows, the written entry, the packets' map files and the record."""
    from ..medchron.visits.packets import us_date

    got = rows_of_visit(ctx, mine, replies)
    if not got["rows"]:
        return _no_row(ctx, vid, mine, got, replies)
    date, iso = us_date(str(visit["date"])), str(visit["date"])
    fac = str(visit.get("facility") or "the facility named in the record")
    first = int(mine[0]["i"])

    def ask(user: str, validate: Any, key: str) -> Any:
        return ctx.ask(WRITE, "write", f"{first}.write", user, validate, key, WRITE_TOKENS)

    w = FW.write(ask, got["rows"], ctx.hd, vid, ctx.per_row, [date, iso])
    by_id = {r.id: r for r in got["rows"]}
    entry = FW.entry(date, fac, w.paras, by_id)
    names = [h[1] for h in FR.headers(got["texts"][0])]
    index = f"{iso} | {fac} | {FR.codes([replies[int(p['i'])] for p in mine])} | {names[0] if names else '--'}"
    _maps(ctx, mine, got, replies, entry, index)
    rec = {"vid": vid, "packets": [int(p["i"]) for p in mine], "rows_extracted": got["extracted"],
           "rows_unparsed": got["unparsed"], "gap_rows": got["gap"], "rows_after_merge": got["merged"], "merged_by_key": got["by_key"],
           "merged_by_words": got["by_words"], "code_appended": w.appended, "attached": w.attached, "restated": w.restated, "shorten_refused": w.refused,
           "absent_before_repair": w.absent, "conflicts": w.conflicts, "loose": w.loose,
           "appended_after_shorten": w.appended_after_shorten, "write_groups": w.groups,
           "words": FC.words(entry), "cite_words": FW.cite_words(entry), "ceiling": w.ceiling,
           "over_ceiling": int(FC.words(entry) > w.ceiling), "shortened": w.shortened, "repaired": w.repaired,
           "missing_after_repair": w.missing, "stray_after_repair": w.stray,
           "repeats": FW.repeats(FW.joined(w.paras), [date, iso]), "write_calls": w.calls,
           "rows": [{"id": r.id, "cat": r.cat, "fact": r.fact, "neg": r.neg, **FR.key_fields(r),
                     "cites": [list(c) for c in r.cites]} for r in got["rows"]]}  # fmt: skip
    (ctx.d / DIR).mkdir(exist_ok=True)
    (ctx.d / DIR / f"{vid}.json").write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    return rec


def _no_row(ctx: Ctx, vid: str, mine: list[dict[str, Any]], got: dict[str, Any],
            replies: dict[int, dict[str, Any]]) -> dict[str, Any]:  # fmt: skip
    """A visit with no row (A VISIT WITH NO ROW): its maps and its record."""
    from ..medchron import left_out as LO

    fault = got["unparsed"] > 0
    rec = {"vid": vid, "packets": [int(p["i"]) for p in mine], "rows_extracted": got["extracted"],
           "rows_unparsed": got["unparsed"], "gap_rows": got["gap"], "rows_after_merge": 0, "words": 0}  # fmt: skip
    if not fault and any(care_on(t) for t in got["texts"]):
        rec["to_prose"] = True
        ctx.sr.log(f"compose (fact list): visit {vid} has no row but a page carries care: sent to the prose writer")
        return _record(ctx, vid, rec)
    for k, (p, text) in enumerate(zip(mine, got["texts"])):
        body = FR.map_text(text, replies[int(p["i"])], "", "", set(), ctx.omit)
        if k == 0 and not fault:
            body = body.replace("## ENTRIES\nnone in this chunk", f"## ENTRIES\n{NO_FACT}", 1)
        LO.write_map(ctx.d, f"map-{int(p['i']):02d}.md", body, ctx.omit, text)
    pages: dict[str, set[int]] = {}
    for t in got["texts"]:
        for name, ps in FR.pages(t).items():
            pages.setdefault(name, set()).update(ps)
    if fault:
        rec["held"] = (
            f"every one of the {got['unparsed']} rows extracted named a page outside its request or did not parse"
        )
    else:
        rec["no_fact"], rec["no_fact_pages"] = True, [[n, sorted(ps)] for n, ps in pages.items() if ps]
    ctx.sr.log(f"compose (fact list): visit {vid} has no row: {rec.get('held') or 'no medical fact on its pages'}")
    return _record(ctx, vid, rec)


def _record(ctx: Ctx, vid: str, rec: dict[str, Any]) -> dict[str, Any]:
    (ctx.d / DIR).mkdir(exist_ok=True)
    (ctx.d / DIR / f"{vid}.json").write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    return rec


def care_on(packet: str) -> bool:
    """A page of `packet` carries care by the listing's guards (``nonvisits.page_class``: a care heading or
    sentence, a drug or a labelled value); the packet's own header lines are not read."""
    from ..medchron.visits import listing as LS

    body = "\n".join(x for x in packet.splitlines() if not x.startswith("[visit ") and not FR.headers(x))
    if LS._blocks(body):
        return True
    # A bare "cc" heading alone is a cover sheet's carbon-copy line ("Cc: ..."), not a chief complaint:
    # it counts only beside a second care signal (2026-12-05).
    hits = {m.group(0).strip().lower() for m in LS.CARE.finditer(body)}
    return len(hits) > 1 or any(not re.match(r"cc\s*(?::|$)", h) for h in hits)


def prose_rows(d: Path, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The visit packets of `rows` whose visit this writer sent to the prose writer (``to_prose``)."""
    sent = {str(r["vid"]) for r in rows if r["kind"] == R.VISIT and (read(d, str(r["vid"])) or {}).get("to_prose")}
    return [r for r in rows if r["kind"] == R.VISIT and str(r["vid"]) in sent]


def no_fact_visits(d: Path) -> int:
    """How many visits of run dir `d` this writer recorded as holding no medical fact."""
    return sum(1 for p in (Path(d) / DIR).glob("*.json") if (read(d, p.stem) or {}).get("no_fact"))


def run(sr: StageRun, d: Path, rows: list[dict[str, Any]]) -> int:
    """Every visit packet of `rows` extracted, every visit written; 0, or ``compose.INFRA_EXIT``."""
    from .compose import INFRA_EXIT

    ctx = context(sr, d)
    return _run(ctx, rows, INFRA_EXIT)


def count_unpaid(sr: StageRun, d: Path, rows: list[dict[str, Any]]) -> tuple[int, int]:
    """(saved answers reused, new requests wanted) for `rows`, at $0: the run with every unsaved request
    counted and not asked. A request behind an unsaved one is not reached, so `wanted` is a floor."""
    ctx = context(sr, d)
    ctx.dry = True
    _run(ctx, rows, 0)
    return ctx.reused, ctx.wanted


def _run(ctx: Ctx, rows: list[dict[str, Any]], infra: int) -> int:
    sr, d = ctx.sr, ctx.d
    rows = [r for r in rows if r["kind"] == R.VISIT]
    visits = R.visits_by_id(R.read(d) or {})
    replies = extract_all(ctx, rows)
    by_vid: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(rows, key=lambda r: (str(r["vid"]), int(r["part"]))):
        by_vid.setdefault(str(r["vid"]), []).append(r)
    ready = {v: m for v, m in by_vid.items() if all(int(p["i"]) in replies for p in m)}
    if not ctx.dry:
        sr.log(f"compose (fact list): {len(rows)} packets of {len(by_vid)} visits extracted, "
               f"{len(by_vid) - len(ready)} visit(s) waiting on a failed extract")  # fmt: skip
    _pool([_guarded(ctx, f"visit {v} write", lambda v=v, m=m: write_visit(ctx, v, visits[v], m, replies))
           for v, m in ready.items()])  # fmt: skip
    if ctx.failed and not ctx.dry:
        sr.log(f"MAP INCOMPLETE (fact list, resumable; saved answers are kept): {ctx.failed[:8]}")
        return infra
    return 0


def facts_form(d: Path) -> bool:
    """The unit of run dir `d` recorded the fact-list writer (``medchron/form.visit_writer``)."""
    from ..medchron import form as FORM
    from ..medchron.config import WRITER_FACTS

    return FORM._record(Path(d).parent.parent, Path(d).name).get("visit_writer") == WRITER_FACTS


def read(d: Path, vid: str) -> dict[str, Any] | None:
    p = Path(d) / DIR / f"{vid}.json"
    try:
        got = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def held_numbers(d: Path, vid: str) -> list[dict[str, Any]]:
    """A ``visit_check`` problem of the number class for each number the
    visit's entry states that no row holds, left after the write's repair."""
    rec = read(d, vid) or {}
    return [{"kind": "number", "para": -1, "stray": k, "by": "fact_list"} for k in rec.get("stray_after_repair") or []]


__all__ = ["ANSWERS", "DIR", "facts_form", "held_numbers", "read", "run", "write_visit"]
