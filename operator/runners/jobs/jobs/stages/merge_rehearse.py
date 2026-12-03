"""The collapse rehearsed on a saved job, at $0: no model call, and nothing
written but the drops file.

    python -m jobs.stages.merge rehearse <job_dir> [--unit U] [--config firm.yaml] [--out FILE]

`job_dir` is a COPY of a job (the matter's slug directory, holding runs/,
text/ and units/, or a job directory with one data/<slug>/ under it). Over
its runs/<unit>/clusters.md and entries.md, with page text from text/, it
prints:

* how many cited pages resolved to page text, N of M, and refuses (exit 1)
  below 100%: a page that does not resolve has no copy partner, so a
  rehearsal over it would understate the collapse and say nothing true;
* the restated share before (the job's own merged.md and entries.md) and
  after (this code's collapse), by ONE instrument (`restated_share`): the
  words of sentences whose distinctive words are 80% or more found in
  earlier sentences of the same entry;
* a second restated share that leaves out every sentence carrying a number,
  a clock time or a typed word (negation, laterality, qualifier, hedge or
  time word) absent from earlier sentences of its entry: the restatement
  that is plainly the same words again;
* words before and after, overall and per entry; drops by tier; drops the
  clinical-values rule refused (the saving it gives up);
* every drop that relied on an equivalence-table entry (`merge_words.EQUIV`);
* every drop where a matched block (`merge_block`) lifted the clinical-values
  rule, with the clock time nearest the block on each page, and how many of
  those name two different times (the pass condition is zero);
* the falsifier's verdict on the new merge, after its final pass
  (`merge.final_pass`, which undoes any entry it refuses).

Every dropped sentence is written beside its survivor to the drops file
(default <job_dir>/collapse-rehearsal-drops.md) for hand reading.
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from ..medchron import config as config_mod
from ..medchron.update import values as V
from . import merge as M, merge_collapse as MC, merge_falsify as mf, merge_words as W
from .assemble import norm_provider

RESTATED = 0.8


def restated_share(text: str, hd: mf.Headings) -> tuple[int, int]:
    """(restated words, words) over every sentence of every entry of `text`."""
    restated = total = 0
    for e in mf.parse_entries(text):
        earlier: set[str] = set()
        for raw in mf.raw_paragraphs(e["body"], hd):
            for prose, _ in mf.units(raw):
                n = mf.norm_text(prose)
                words = mf.WORD.findall(n)
                distinct = mf.content_words(n)
                total += len(words)
                if distinct and len(distinct & earlier) >= RESTATED * len(distinct):
                    restated += len(words)
                earlier |= distinct
    return restated, total


TYPED = mf.NEGATION | mf.LATERALITY | mf.QUALIFIERS | W.MARKER_WORDS


def plain_share(text: str, hd: mf.Headings) -> tuple[int, int]:
    """`restated_share` leaving out every sentence that carries a number,
    clock time or typed word absent from the earlier sentences of its entry."""
    restated = total = 0
    for e in mf.parse_entries(text):
        earlier: set[str] = set()
        seen: set[str] = set()
        for raw in mf.raw_paragraphs(e["body"], hd):
            for prose, _ in mf.units(raw):
                n = mf.norm_text(prose)
                words = mf.WORD.findall(n)
                distinct = mf.content_words(n)
                typed = (set(words) & TYPED) | V.fact_numbers(n)
                total += len(words)
                if distinct and len(distinct & earlier) >= RESTATED * len(distinct) and typed <= seen:
                    restated += len(words)
                earlier |= distinct
                seen |= typed
    return restated, total


def per_entry(before: str, after: str) -> list[str]:
    """Words before and after, per entry (entries in the same order)."""
    out = []
    for a, b in zip(mf.parse_entries(before), mf.parse_entries(after)):
        wa, wb = MC._words(a["body"]), MC._words(b["body"])
        if wa != wb:
            out.append(f"  {a['date_line']} {a['provider_line'][:50]}: {wa} -> {wb} words")
    return out


def _slug(job_dir: Path) -> Path:
    if (job_dir / "runs").is_dir():
        return job_dir
    found = [p for p in sorted((job_dir / "data").glob("*")) if (p / "runs").is_dir()]
    if len(found) != 1:
        raise SystemExit(f"{job_dir}: no runs/ here and not exactly one data/<slug>/runs (found {len(found)})")
    return found[0]


def _unit(slug: Path, unit: str | None) -> str:
    if unit:
        return unit
    units = [p.name for p in sorted((slug / "runs").iterdir()) if (p / "clusters.md").is_file()]
    if len(units) != 1:
        raise SystemExit(f"name the unit with --unit (found {units})")
    return units[0]


def resolution(texts: list[str], pages: dict[int, list[str]]) -> tuple[int, int, int, list[str]]:
    """(cited pages with text, cited pages, file-name citations, examples of
    pages without text)."""
    n = m = files = 0
    miss: list[str] = []
    for t in texts:
        for c in mf.CITE.findall(t):
            if mf.FILE_CITE.match(c):
                files += 1
                continue
            for ex, p in sorted(MC.cited_pages(c) or ()):
                m += 1
                got = pages.get(ex) or []
                if 0 < p <= len(got) and got[p - 1].strip():
                    n += 1
                elif len(miss) < 10:
                    miss.append(f"Exhibit {ex} p. {p}")
    return n, m, files, miss


def _pct(a: int, b: int) -> str:
    return f"{100 * a / b:.1f}%" if b else "n/a"


def rehearse(job_dir: Path, unit: str | None = None, config: str | None = None, out: Path | None = None):
    """(rc, report lines)."""
    slug = _slug(job_dir)
    u = _unit(slug, unit)
    d = slug / "runs" / u
    hd = mf.Headings.from_config(config_mod.load(config))
    clusters_src = (d / "clusters.md").read_text(encoding="utf-8")
    entries_old = (d / "entries.md").read_text(encoding="utf-8") if (d / "entries.md").is_file() else ""
    merged_old = (d / "merged.md").read_text(encoding="utf-8") if (d / "merged.md").is_file() else ""
    pages = M.page_texts(slug, u)
    n, m, files, miss = resolution([clusters_src, entries_old], pages)
    lines = [f"cited pages resolved to text: {n} of {m} ({_pct(n, m)}); file-name citations (no exhibit): {files}"]
    if n < m or m == 0:
        lines += [f"  no text: {x}" for x in miss]
        lines.append("REFUSED: every cited page must resolve to page text before the rehearsal means anything")
        return 1, lines
    sigs = MC.page_sigs(pages)
    clusters, code, route, col = M.merge_all_detail(clusters_src, hd, sigs)
    old = mf.parse_entries(merged_old)
    items: list[M.Final] = []
    pre: list[int] = []  # routed clusters whose model entry was kept, then collapsed
    for i, c in enumerate(clusters, 1):
        if i in code:
            items.append(M.Final(c["fragments"], code[i], col.plains[i]))
        elif len(old) == len(clusters):  # a routed cluster: the model's entry, collapsed as the stage would
            text, c1 = M.collapse_single(
                old[i - 1]["body"], c["date"], c["key"], hd, sigs, MC.frags_by_page(c["fragments"])
            )
            items.append(M.Final([old[i - 1]["body"]], text, old[i - 1]["body"]))
            pre.append(i)
            col.drops += c1.drops
            col.refused += c1.refused
        else:
            items.append(M.Final(c["fragments"], M.salvage_entry(c, hd, sigs=sigs), M.plain_entry(c, hd)))
    parts, rep_final, undone = M.final_pass(items, hd)
    merged_new = "\n\n".join(p.rstrip() for p in parts)
    src_in = d / "entries_in.md"
    singles_src = src_in.read_text(encoding="utf-8") if src_in.is_file() else entries_old
    fin = []
    for e in mf.parse_entries(singles_src):
        dm = mf.DATE_LINE.match(e["date_line"])
        key = norm_provider(e["provider_line"].rpartition("|")[0])
        if dm is None:
            fin.append(M.Final([e["body"]], e["body"], e["body"]))
            continue
        iso = f"{dm.group(3)}-{dm.group(1)}-{dm.group(2)}"
        text, c1 = M.collapse_single(e["body"], iso, key, hd, sigs)
        fin.append(M.Final([e["body"]], text, e["body"]))
        col.drops += c1.drops
        col.refused += c1.refused
    singles, rep_s, undone_s = M.final_pass(fin, hd)
    entries_new = "\n\n".join(singles)
    rb, wb = restated_share(merged_old + "\n\n" + entries_old, hd)
    ra, wa = restated_share(merged_new + "\n\n" + entries_new, hd)
    pb_, _ = plain_share(merged_old + "\n\n" + entries_old, hd)
    pa_, _ = plain_share(merged_new + "\n\n" + entries_new, hd)
    merged_model = "\n\n".join((old[i - 1]["body"] if i in pre else p).rstrip() for i, p in enumerate(parts, 1))
    rc, rep = mf.check(clusters_src, merged_model, hd, code=set(range(1, len(clusters) + 1)) - set(pre))
    rc = rc or (6 if rep_final or rep_s else 0)
    tiers = Counter(x.tier for x in col.drops)
    given_up = sum(len(mf.WORD.findall(mf.norm_text(b))) for b, _ in col.refused)
    equiv = [x for x in col.drops if x.equiv]
    lifted = [x for x in col.drops if x.lifted and x.block is not None]
    unequal = [x for x in lifted if x.block is not None and x.block.b_time != x.block.a_time]
    lines += [
        f"clusters: {len(clusters)} ({len(code)} in code, {len(route)} routed: the model's entries, collapsed)",
        f"restated share before: {_pct(rb, wb)} ({rb} of {wb} words)",
        f"restated share after:  {_pct(ra, wa)} ({ra} of {wa} words)",
        f"restated share, no new number, time or typed word: before {_pct(pb_, wb)} ({pb_} of {wb} words), "
        f"after {_pct(pa_, wa)} ({pa_} of {wa} words)",
        f"words: {wb} before, {wa} after ({_pct(wb - wa, wb)} fewer)",
        "drops by tier: " + (", ".join(f"{k} {v}" for k, v in sorted(tiers.items())) or "none"),
        f"kept by the clinical-values rule: {len(col.refused)} sentence(s), {given_up} words (the saving given up)",
        f"drops relying on the equivalence table: {len(equiv)}",
    ]
    lines += [f"  EQUIV {x.dropped!r} -> {x.survivor!r}" for x in equiv]
    lines.append(
        f"drops where a matched block lifted the clinical-values rule: {len(lifted)}, "
        f"{len(unequal)} with unequal nearest times (must be 0)"
    )
    lines += [
        f"  BLOCK {x.dropped!r} {x.block.b_page}@{x.block.b_time or '-'} / {x.block.a_page}@{x.block.a_time or '-'}"
        for x in lifted
        if x.block is not None
    ]
    lines.append(
        f"final falsifier: {undone + undone_s} entr(ies) undone, {len(rep_final) + len(rep_s)} fact(s) lost after undo"
    )
    lines.append("words per entry (entries the collapse changed):")
    lines += per_entry(merged_old, merged_new) + per_entry(singles_src, entries_new)
    lines.append(f"falsifier on the new merge: {rep[-1]}")
    lines += [f"  {x}" for x in rep if "LOST" in x][:20]
    lines += [f"  {x}" for x in (rep_final + rep_s)[:20]]
    path = out or (job_dir / "collapse-rehearsal-drops.md")
    body = [f"# {len(col.drops)} dropped sentence(s), each with the sentence that kept its citation\n"]
    for x in col.drops:
        body.append(
            f"## {x.tier} | {x.heading}\nDROPPED: {x.dropped} {' '.join(x.dropped_cites)}\n"
            f"KEPT:    {x.survivor} {' '.join(x.survivor_cites)}\n"
        )
    body.append(f"\n# {len(col.refused)} kept by the clinical-values rule\n")
    body += [f"KEPT TWICE: {b}\n  restates: {a}\n" for b, a in col.refused]
    path.write_text("\n".join(body), encoding="utf-8")
    lines.append(f"drops written to {path}")
    return (1 if rc else 0), lines


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.stages.merge rehearse")
    ap.add_argument("job_dir")
    ap.add_argument("--unit")
    ap.add_argument("--config", help="the firm config (default: the seat's)")
    ap.add_argument("--out", help="the drops file")
    a = ap.parse_args(argv)
    rc, lines = rehearse(Path(a.job_dir), a.unit, a.config, Path(a.out) if a.out else None)
    print("\n".join(lines))
    return rc
