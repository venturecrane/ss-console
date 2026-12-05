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
"""

from __future__ import annotations

import json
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
            ctx.sr.log(f"compose: {what} FAILED (resumable): {exc}")

    return task


def _chunk(ctx: Ctx, row: dict[str, Any], k: int, text: str, n: int) -> tuple[dict[str, Any], list[Any], int]:
    """(chunk k's extract answer, its gap rows, how many of them parse) of packet `row` read in `n` chunks."""
    i, at = int(row["i"]), f"{row['vid']}.p{row['i']}.c{k}"
    got = ctx.ask(EXTRACT, "extract", str(i) if n == 1 else f"{i}.x{k}", text, FR.valid, at, EXTRACT_TOKENS)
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


def run(sr: StageRun, d: Path, rows: list[dict[str, Any]]) -> int:
    """Every visit packet of `rows` extracted, every visit written; 0, or ``compose.INFRA_EXIT``."""
    from .compose import INFRA_EXIT

    ctx = context(sr, d)
    rows = [r for r in rows if r["kind"] == R.VISIT]
    visits = R.visits_by_id(R.read(d) or {})
    replies = extract_all(ctx, rows)
    by_vid: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(rows, key=lambda r: (str(r["vid"]), int(r["part"]))):
        by_vid.setdefault(str(r["vid"]), []).append(r)
    ready = {v: m for v, m in by_vid.items() if all(int(p["i"]) in replies for p in m)}
    sr.log(f"compose (fact list): {len(rows)} packets of {len(by_vid)} visits extracted, "
           f"{len(by_vid) - len(ready)} visit(s) waiting on a failed extract")  # fmt: skip
    _pool([_guarded(ctx, f"visit {v} write", lambda v=v, m=m: write_visit(ctx, v, visits[v], m, replies))
           for v, m in ready.items()])  # fmt: skip
    if ctx.failed:
        sr.log(f"MAP INCOMPLETE (fact list, resumable; saved answers are kept): {ctx.failed[:8]}")
        return INFRA_EXIT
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
