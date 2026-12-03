"""`merge`: same-date, same-provider fragments become one entry. Code merges
what is set arithmetic over text the map pass already wrote (union the
paragraphs, keep every citation, headings in canonical order, fullest
provider wording) and states each sentence of the visit once: a sentence
another sentence of the same entry and heading restates
(`merge_falsify.restates`, applied by `merge_collapse`) is dropped and its
citations placed right after the sentence that survives it. It routes to the
model only the clusters code will not decide:

  * a cluster it cannot parse exactly (unknown heading, uncited paragraph, a
    fragment whose date or provider disagrees with the cluster header, a
    fragment count that disagrees, date labels that disagree);
  * two same-subsection paragraphs that read as the same sentence but carry
    different numbers or dates (the disagreement the prompt marks; code never
    writes that marker).

THE MODEL NEVER DELETES TEXT. It arranges and marks. The one rule for what may
be dropped lives in `merge_falsify`, beside the falsifier that must agree with
it. They disagreed once (2026-09-15): a same-citation reworded pair was routed
to the model, the prompt told it to collapse, the falsifier refused the
collapse, and a client's run died at $62 on twenty-nine such clusters.

2026-12-02 (chron-visit-once): the collapse was same-citation only, so a visit
printed in two exhibits, or read in two windows, was stated once per window
(47% of a delivered chronology's words). It now works across citations,
sentence by sentence, with page text deciding which pages are copies
(`page_texts`). Single-fragment visits run the same collapse at assemble.

Thirteen ledgers priced the model doing all of this at 8% of a run. Whatever
merged the cluster, the falsifier proves nothing was lost before the stage
exits 0; a lost citation, paragraph, entry or restated fact is exit 3, 4, 5
or 6.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from . import merge_collapse as MC, merge_falsify as mf, merge_model
from .assemble import norm_provider
from .base import StageRun, read_json

# Routing thresholds are the ROUTER's: they decide what the model is asked to
# mark. The collapse rule (what code may drop) is `merge_falsify.restates`.
JACCARD_ROUTE = 0.8
NUMBER_ROUTE = 0.5  # number-set Jaccard that marks two paragraphs as the
NUMBER_SHARED = 3  # same measurements, when they share this many
NUMBER = mf.NUMBER
#: Why the falsifier refused, per exit code (`merge_falsify.check`): the dag's
#: REFUSED reasons for this stage.
FALSIFIED = {
    3: "merge_lost_citation: the merge falsifier found a citation lost",
    4: "merge_lost_paragraph: the merge falsifier found a paragraph lost",
    5: "merge_lost_entry: the merge falsifier found an entry lost",
    6: "merge_lost_fact: the merge falsifier found a fact of a sentence stated once lost",
}


class RouteError(Exception):
    pass


def parse_fragment(text: str, cluster: dict[str, Any], hd: mf.Headings) -> dict[str, Any]:
    lines = [ln.rstrip() for ln in text.strip().splitlines()]
    if len(lines) < 2:
        raise RouteError("fragment shorter than its two-line header")
    m = mf.DATE_LINE.match(lines[0].strip())
    if not m:
        raise RouteError(f"bad date line: {lines[0][:40]!r}")
    iso = f"{m.group(3)}-{m.group(1)}-{m.group(2)}"
    if iso != cluster["date"]:
        raise RouteError(f"fragment date {iso} != cluster {cluster['date']}")
    label = (m.group(4) or "").strip()
    head = lines[1].strip()
    if "|" not in head:
        raise RouteError("provider line without '|'")
    provider, _, first = head.rpartition("|")
    provider, first = provider.strip(), first.strip()
    if norm_provider(provider) != cluster["key"]:
        raise RouteError(f"provider key {norm_provider(provider)!r} != cluster key {cluster['key']!r}")
    first_h = hd.canon_heading(first)
    if first_h is None:
        raise RouteError(f"unknown first heading {first[:40]!r}")
    paras: list[tuple[str, str, str, str]] = []
    buf: list[str] = []
    cur = first_h
    for raw in lines[2:]:
        line = raw.strip()
        if not line:
            if buf:
                raise RouteError(f"uncited paragraph: {' '.join(buf)[:60]!r}")
            continue
        if not buf:
            h = hd.canon_heading(line)
            if h is not None:
                cur = h
                continue
            # A bare Title Case line that is not a heading we know and carries
            # no citation is a heading outside the menu, never prose.
            if (
                not mf.CITE.search(line)
                and len(line) < 60
                and line[:1].isupper()
                and not line.endswith((".", ",", ";"))
            ):
                raise RouteError(f"unknown heading {line[:40]!r}")
        buf.append(line)
        if mf.CITE_END.search(line):
            prose, cite = mf.split_cited(" ".join(buf))
            paras.append((cur, prose, cite, "\n".join(buf)))
            buf = []
    if buf:
        raise RouteError(f"uncited paragraph: {' '.join(buf)[:60]!r}")
    if not paras:
        raise RouteError("fragment carries no cited paragraph")
    return {"label": label, "provider": provider, "first_heading": first_h, "paras": paras}


def merge_detail(
    cluster: dict[str, Any], hd: mf.Headings, *, force: bool = False, sigs: MC.Sigs | None = None
) -> tuple[str | None, list[str], MC.Collapse]:
    """`merge_cluster` with what the collapse dropped and what the clinical
    values rule kept (for the log and the rehearsal)."""
    col = MC.Collapse()
    if cluster["date"] is None:
        return None, ["cluster header did not parse"], col
    if len(cluster["fragments"]) != cluster["n"]:
        return None, [f"header says {cluster['n']} fragments, found {len(cluster['fragments'])}"], col
    reasons: list[str] = []
    frags = []
    for f in cluster["fragments"]:
        try:
            frags.append(parse_fragment(f, cluster, hd))
        except RouteError as exc:
            reasons.append(str(exc))
    if reasons:
        return None, reasons, col
    labels = {f["label"] for f in frags}
    if len(labels) > 1:
        return None, [f"date labels differ: {sorted(labels)}"], col
    label = labels.pop()
    by_heading: dict[str, list[MC.Para]] = {}
    seen: set[tuple[str, str]] = set()
    pos = 0
    for fi, f in enumerate(frags):
        for h, prose, cite, raw in f["paras"]:
            k = (mf.norm_text(prose), cite)
            if k in seen:
                continue  # the same paragraph with the same citation: one statement
            seen.add(k)
            p = MC.para(h, raw, lambda _cs, fi=fi: frozenset({fi}), pos)
            pos += len(p.sents) + 1
            by_heading.setdefault(h, []).append(p)
    for h, ps in by_heading.items():  # main's paragraph rule, same citation only (`yields_to`)
        norms = [mf.norm_text(p.prose) for p in ps]
        by_heading[h] = [
            p
            for i, p in enumerate(ps)
            if not any(j != i and q.cite == p.cite and mf.yields_to(norms[i], norms[j]) for j, q in enumerate(ps))
        ]
    # near-duplicates the code will not adjudicate, read before the collapse:
    # a collapse must never hide two records that differ (2026-12-02 review)
    for h, ps in by_heading.items():
        plist = [(p.prose, p.cite) for p in ps]
        for i in range(len(plist)):
            for j in range(i + 1, len(plist)):
                (pa, ca), (pb, cb) = plist[i], plist[j]
                jac = mf.jaccard(mf.tokens(pa), mf.tokens(pb))
                na, nb = set(NUMBER.findall(pa)), set(NUMBER.findall(pb))
                njac = mf.jaccard(na, nb) if (na or nb) else 1.0
                conflict = bool(na - nb) and bool(nb - na)
                if conflict and (jac >= JACCARD_ROUTE or (njac >= NUMBER_ROUTE and len(na & nb) >= NUMBER_SHARED)):
                    reasons.append(
                        f"{h}: near-duplicate (J={jac:.2f}, numbers J={njac:.2f}) with different "
                        f"numbers/dates ({ca} vs {cb})"
                    )
                # Any other pair -- a content word differs, or one carries a
                # number the other lacks with no two-sided conflict -- is kept
                # as two paragraphs, unmarked. Nothing is lost or adjudicated.
    if reasons and not force:
        return None, reasons, col
    col = MC.collapse(by_heading, sigs or {})
    head = f"{cluster['date'][5:7]}/{cluster['date'][8:10]}/{cluster['date'][:4]}" + (f" {label}" if label else "")
    provider = max((f["provider"] for f in frags), key=len)
    text = _written(by_heading, head, provider, hd)
    if col.drops and mf.check(_as_cluster(cluster), text, hd)[0] != 0:
        # the collapse proves itself here: a drop the falsifier would refuse
        # is undone, and the cluster merges as it did before the collapse
        for ps in by_heading.values():
            for p in ps:
                for st in p.sents:
                    st.to, st.extra = None, []
        col, text = MC.Collapse(), _written(by_heading, head, provider, hd)
    return text, [], col


def _as_cluster(cluster: dict[str, Any]) -> str:
    n = len(cluster["fragments"])
    return (
        f"##### CLUSTER {cluster['date']} | {cluster['key']} ({n} fragment{'s' if n != 1 else ''})\n"
        + "\n---FRAGMENT-BREAK---\n".join(cluster["fragments"])
        + "\n\n"
    )


def _written(by_heading: dict[str, list[MC.Para]], head: str, provider: str, hd: mf.Headings) -> str:
    kept = {h: [t for p in ps if (t := MC.render(p))] for h, ps in by_heading.items()}
    kept = {h: ts for h, ts in kept.items() if ts}
    headings = sorted(kept, key=hd.index)
    first = headings[0]
    out = [head, f"{provider} | {first}", ""]
    for h in headings:
        if h != first:
            out += [h, ""]
        for t in kept[h]:
            out += [t, ""]
    return "\n".join(out).rstrip() + "\n"


def merge_cluster(
    cluster: dict[str, Any],
    hd: mf.Headings,
    *,
    force: bool = False,
    pages: MC.Pages | None = None,
    sigs: MC.Sigs | None = None,
) -> tuple[str | None, list[str]]:
    """(entry_text, reasons); entry_text is None when routed to the model.

    `pages`: exhibit number -> that exhibit's page texts (index 0 is p. 1),
    what decides which cited pages are copies (`merge_collapse`); None is
    tier 1 only. `sigs` is the same, precomputed once per stage.

    `force` keeps the entry instead of routing when the ONLY thing stopping the
    code is a near-duplicate it will not adjudicate. Both paragraphs are kept,
    unmarked: the code declines to decide which of two readings is right, and
    leaving both is lossless. It never forces past a STRUCTURAL problem (an
    unparsed header, a fragment count that disagrees, a fragment that will not
    parse, or differing date labels) - those would produce a wrong entry, not
    a verbose one.
    """
    text, reasons, _ = merge_detail(cluster, hd, force=force, sigs=sigs if sigs is not None else MC.page_sigs(pages))
    return text, reasons


def salvage_entry(
    cluster: dict[str, Any], hd: mf.Headings, pages: MC.Pages | None = None, *, sigs: MC.Sigs | None = None
) -> str:
    """One entry for a cluster the model could not merge. Never None.

    Order of preference: the in-code union with near-duplicates kept (`force`,
    restated sentences still stated once), then a plain concatenation of the
    cluster's fragments under a single date line. Both keep every citation and
    every fact, which is what the falsifier measures; what the second gives up
    is the DEDUPLICATION. A verbose chronology beats no chronology - the
    alternative this replaces was returning nothing for the whole matter.
    """
    entry, _ = merge_cluster(cluster, hd, force=True, pages=pages, sigs=sigs)
    if entry:
        return entry
    frags = [f for f in cluster["fragments"] if f.strip()]
    if not frags:
        return ""
    lines = frags[0].strip().splitlines()
    out = [lines[0].strip()]  # the date line, from the first fragment
    provider = lines[1].split("|")[0].strip() if len(lines) > 1 and "|" in lines[1] else ""
    for i, f in enumerate(frags):
        fl = f.strip().splitlines()
        if len(fl) < 2:
            continue
        body = fl[1:]
        if i and provider and body[0].startswith(provider + " |"):
            # the provider is already named on line 2; later fragments carry
            # their heading alone so the entry reads as one block
            body[0] = body[0].split("|", 1)[1].strip()
        out += body
    return "\n".join(out).rstrip() + "\n"


def merge_all_detail(
    clusters_text: str, hd: mf.Headings, sigs: MC.Sigs
) -> tuple[list[dict], dict[int, str], list[dict], MC.Collapse]:
    clusters = mf.parse_clusters(clusters_text)
    code: dict[int, str] = {}
    route: list[dict[str, Any]] = []
    total = MC.Collapse()
    for i, c in enumerate(clusters, 1):
        entry, reasons, col = merge_detail(c, hd, sigs=sigs)
        if entry is None:
            route.append({"id": i, "date": c["date"], "key": c["key"], "reasons": reasons})
        else:
            code[i] = entry
            total.drops += col.drops
            total.refused += col.refused
    return clusters, code, route, total


def merge_all(
    clusters_text: str, hd: mf.Headings, pages: MC.Pages | None = None
) -> tuple[list[dict], dict[int, str], list[dict]]:
    clusters, code, route, _ = merge_all_detail(clusters_text, hd, MC.page_sigs(pages))
    return clusters, code, route


def collapse_single(
    text: str, date: str, key: str, hd: mf.Headings, sigs: MC.Sigs, frag_of: MC.FragOf | None = None
) -> tuple[str, MC.Collapse]:
    """One written entry through the same collapse, edited in place: a
    single-fragment visit at assemble, or the model's merge of a routed
    cluster (`frag_of` from that cluster's fragments). The entry comes back
    unchanged when nothing restates, or when the full falsifier, run on the
    entry before and after, finds a fact a drop lost: the drops are the
    code's, held to every check."""
    out, col = MC.collapse_entry(text, hd, sigs, frag_of)
    if not col.drops:
        return text, MC.Collapse()
    src = f"##### CLUSTER {date} | {key} (1 fragment)\n{text.strip()}\n\n"
    if mf.check(src, out, hd)[0] != 0:
        return text, MC.Collapse()
    return out, col


def page_texts(slug_dir: Path, unit: str, exhibit: dict[str, int] | None = None) -> dict[int, list[str]]:
    """Exhibit number -> its page texts (index 0 is p. 1), from the job's
    page-marked text files (text/<id>.txt) mapped through the exhibit map.

    The pages clusters.md cites are these per-file pages: merge runs right
    after assemble, which writes the map writer's own "(FILE: name, p. N)"
    page numbers through `assemble.substitute` unchanged; the windows were
    cut from text/<id>.txt at its [p.N] markers (`chunking.py`). Page strip
    and the exhibit merge renumber pages only later (`strip`, `exhibit_merge`).
    A file whose name two records share is left out (no page text: tier 1).
    """
    from ..medchron.update.select import pages_of_text  # lazy: select imports the stage tree
    from .coverage import file_key

    if exhibit is None:
        exhibit = read_json(slug_dir / "runs" / unit / "exhibit_map.json", {})
    recs: dict[str, list[dict[str, Any]]] = {}
    for f in read_json(slug_dir / "units" / f"{unit}.json", []):
        if isinstance(f, dict) and f.get("id") and f.get("name"):
            recs.setdefault(file_key(f), []).append(f)  # the name assemble's exhibit map is keyed by
    out: dict[int, list[str]] = {}
    for name, ex in (exhibit or {}).items():
        rs = recs.get(name) or []
        if len(rs) != 1:
            continue
        tp = slug_dir / "text" / f"{rs[0]['id']}.txt"
        if not tp.is_file() and rs[0].get("text_path"):
            tp = Path(str(rs[0]["text_path"]))
        if not tp.is_file():
            continue
        pg = pages_of_text(tp.read_text(encoding="utf-8", errors="replace"))
        if pg:
            out[int(ex)] = [pg.get(i, "") for i in range(1, max(pg) + 1)]
    return out


def rehearse(target: StageRun | str | Path) -> list[str]:
    """The $0 half. Given a StageRun (`jobs rehearse`): what the code merge
    decides and what would go to the model, read off `clusters.md`; calls
    nothing, writes nothing. Given a saved job directory: the collapse
    rehearsal (`merge_rehearse`), which writes only its drops file."""
    if not isinstance(target, StageRun):
        from . import merge_rehearse

        return merge_rehearse.rehearse(Path(target))[1]
    sr = target
    p = sr.slug_dir / "runs" / sr.unit.unit / "clusters.md"
    if not p.is_file():
        return ["no clusters.md yet (assemble has not run)"]
    src = p.read_text(encoding="utf-8")
    if not src.strip():
        return ["no clusters to merge"]
    clusters, code, route, col = merge_all_detail(
        src, mf.Headings.from_config(sr.cfg), MC.page_sigs(page_texts(sr.slug_dir, sr.unit.unit))
    )
    n = len(clusters)
    out = [
        f"{n} clusters: {len(code)} merged in code, {len(route)} routed to the model ({100 * len(route) // max(n, 1)}%)",
        f"  {len(col.drops)} restated sentence(s) collapsed, {len(col.refused)} kept by the clinical-values rule",
    ]
    hist: dict[str, int] = {}
    for r in route:
        for reason in r.get("reasons") or []:
            k = _reason_key(str(reason))
            hist[k] = hist.get(k, 0) + 1
    out += [f"  {v}x {k}" for k, v in sorted(hist.items(), key=lambda kv: -kv[1])[:10]]
    return out


def _reason_key(reason: str) -> str:
    return re.sub(r"'[^']*'|\d+(?:\.\d+)?", "_", reason)[:110]


def run(sr: StageRun) -> int:
    d = sr.slug_dir / "runs" / sr.unit.unit
    src = (d / "clusters.md").read_text(encoding="utf-8")
    if not src.strip():
        (d / "merged.md").write_text("", encoding="utf-8")
        sr.log("no clusters to merge")
        return 0
    hd = mf.Headings.from_config(sr.cfg)
    pages = page_texts(sr.slug_dir, sr.unit.unit)
    sigs = MC.page_sigs(pages)
    clusters, code, route, col = merge_all_detail(src, hd, sigs)
    n = len(clusters)
    sr.log(f"{n} clusters: {len(code)} merged in code, {len(route)} routed to the model ({len(route) / n * 100:.0f}%)")
    sr.log(
        f"  page text for {len(pages)} exhibit(s); {len(col.drops)} restated sentence(s) stated once, "
        f"{len(col.refused)} kept by the clinical-values rule"
    )
    for r in route:
        sr.log(f"  route #{r['id']} {r['date']} {r['key']}: {'; '.join(r['reasons'])[:140]}")
    (d / "merged_code.md").write_text("\n".join(code[i] for i in sorted(code)), encoding="utf-8")
    (d / "merge_route.json").write_text(
        json.dumps({"clusters": n, "code": sorted(code), "routed": route}, indent=1), encoding="utf-8"
    )
    model: dict[int, str] = {}
    by_code = set(code)  # clusters the code collapse wrote; the model's are held to checks 3 to 5
    if route:
        blocks = [b for b in mf.CLUSTER_SPLIT.split(src.strip()) if b.strip()]
        picked = [blocks[r["id"] - 1] for r in route]
        got = merge_model.merge_blocks(sr, d, picked, hd)
        # A cluster the model did not merge (its batch was falsified, or it is
        # too long to send) is salvaged in code; every other keeps the model's
        # entry. 2026-09-23: one unmergeable cluster used to fail the stage;
        # 2026-11-19: it still discarded every other batch's accepted result.
        salvaged = [r for r, e in zip(route, got) if e is None]
        by_code |= {r["id"] for r in salvaged}
        if salvaged:
            sr.log(f"salvaging {len(salvaged)} of {len(route)} routed cluster(s) in code")
        for r, e in zip(route, got):
            model[r["id"]] = e if e is not None else salvage_entry(clusters[r["id"] - 1], hd, sigs=sigs)
        (d / "merged_model.md").write_text("\n\n".join(e.rstrip() for e in got if e is not None), encoding="utf-8")
    parts = [code.get(i) or model.get(i) or "" for i in range(1, n + 1)]
    # The model's wording is checked as before the collapse (checks 3 to 5);
    # the collapse then runs over the model's entries, and its drops are the
    # code's, each entry held to the full falsifier (`collapse_single`).
    rc, rep = mf.check(src, "\n\n".join(p.rstrip() for p in parts), hd, code=by_code)
    for line in rep:
        sr.log(line)
    # The pre-routing collapse ran over every cluster the code wrote: its record.
    MC.record(
        d,
        "merge",
        len(col.drops),
        "\n\n".join(f for i in code for f in clusters[i - 1]["fragments"]),
        "\n\n".join(code[i] for i in sorted(code)),
    )
    stated, pre, post = MC.Collapse(), [], []
    for r in route:
        i = r["id"]
        if rc == 0 and i not in by_code and model.get(i):
            c = clusters[i - 1]
            parts[i - 1], c1 = collapse_single(
                model[i], c["date"], c["key"], hd, sigs, MC.frags_by_page(c["fragments"])
            )
            stated.drops += c1.drops
            pre.append(model[i])
            post.append(parts[i - 1])
    if pre:  # the post-model pass ran: its own record
        sr.log(f"  model-merged entries: {len(stated.drops)} restated sentence(s) stated once")
        MC.record(d, "merge_model", len(stated.drops), "\n\n".join(pre), "\n\n".join(post))
    (d / "merged.md").write_text("\n\n".join(p.rstrip() for p in parts), encoding="utf-8")
    return rc


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "rehearse":
        from . import merge_rehearse

        sys.exit(merge_rehearse.main(sys.argv[2:]))
    sys.exit("usage: python -m jobs.stages.merge rehearse <job_dir> [--unit U] [--config firm.yaml] [--out FILE]")
