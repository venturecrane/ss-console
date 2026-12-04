"""`coverage_gate`: END-TO-END COVERAGE. $0.

Every defect this pipeline produced was the same species: a step dropped
source content while everything downstream still looked complete. This is
the invariant that subsumes the class: EVERY FILE PULLED FROM THE MATTER MUST
BE ACCOUNTED FOR IN THE FINAL DOCUMENT, either cited in it or on an explicit
exclusion list with a stated reason. Anything in neither set is unexplained
loss, and the run does not ship (exit 1, which the driver holds on).

Set arithmetic over artifacts that already exist, so it costs nothing and
cannot be satisfied by a step merely claiming success. The pre-gate walks
the whole matter: a pulled file must belong to SOME unit, be a
byte-duplicate, be name-excluded, or be a documented orphan
(`orphans.json`, written by `decisions.orphans` with a reason per row). The
exclusion reasons come from the firm config (`coverage.exclusions`) and
print in full every run, because a silent explanation is how an omission
class enters. A citation counts only where prose carries it: a bare
citation on a line of its own once let two exhibits pass this gate while
appearing nowhere in the chronology.

Since 2026-10-23 an uncited unit file with no other account is split by what
the composer said it found (``entry_counts``), because the two cases are
opposites and only one of them is a question:

* ``entries: 0`` on every FILES-SEEN line for the file: the composer read it
  and drew no entry from it. That is the record's own statement, so it is
  explained by rule (``rule_rows``), written to ``coverage_decisions.json``
  with ``by: "rule"``, and named to the firm in the Records Reviewed and
  Limitations section. Curtis held seven times on SMD-only questions; this
  was one shape of them.
* ``entries: N`` above zero, where every citation of the file in the full
  assembly (``full_cites.json``) left with a block the ``filter`` stage
  removed by rule: a block naming another patient (``omitted_coclient.json``)
  or a pre-incident encounter reviewed and not itemized
  (``omitted_preincident.json``). Each removed block records the citations it
  carried, so the file is explained by rule with that factual reason and
  named in Limitations, never held (2026-10-24: a joint matter's shared intake
  form, stripped as the co-plaintiff's, held a finished chronology).
* no FILES-SEEN line for a one-page file the composer was given whole in a
  piece it answered, and no line of any map cites it (``silent_reads``): it
  drew no entry from it, which is what ``entries: 0`` says, so it is
  explained by the same rule (2026-11-06: an emailed signature graphic held
  a finished chronology and SMD accounted for it by hand).
* every page of the file set aside by ``visit_cut`` as a repeat print of a
  visit another file states (``set_aside_files``, plan chron-visit-first):
  the writer never saw it, so it drew no entry; explained by rule with the
  file it repeats, and named in Limitations, never held.
* ``entries: N`` above zero otherwise, or no FILES-SEEN line at all: the
  composer drew entries from it (or never accounted for it) and the document
  cites none. That is pipeline LOSS, never a disclosure (the 08-27 rule: no
  record the map read is dropped into a sentence about what was not cited),
  and it holds as an integrity stop (exit 1). Until 2026-10-24 the gate first
  asked for a rebuild from ``build_doc``; that rebuild could not change the
  answer (this gate reads ``entries_scoped_final.md`` and ``page_map.json``,
  both written before ``build_doc``), so it was removed.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from ..medchron import coverage_decide
from .base import StageRun, read_json, read_jsonl
from .chunking import pieces_pages
from .units import billing_stem

EXT_OK = {".pdf", ".docx", ".doc", ".tif", ".tiff", ".jpg", ".jpeg", ".png"}
CITE_ALONE = re.compile(r"\(Exhibit \d+(?: - p\. [0-9,\s\-]+)?\)")


def file_key(r: dict[str, Any]) -> str:
    return r["name"] + (r.get("ext") or "")


def exclusions(cfg: Any) -> list[tuple[re.Pattern, str]]:
    return [(re.compile(str(x["match"])), str(x["reason"])) for x in (cfg.get("coverage", "exclusions") or [])]


def classify_name(name: str, rules: list[tuple[re.Pattern, str]]) -> str | None:
    """The firm's name rules as the pull applies them (``name_rules``): a
    billing rule never explains away a file whose name says it is a record."""
    from .name_rules import excluded_by_name

    return excluded_by_name(name, rules)


SEEN_LINE = re.compile(
    r"=== FILE: (?P<name>.+?)(?: \(fileId (?P<id>[\w.-]+)[^)]*\))?(?: \[part \d+/\d+\])?(?: \[continued\])? ===\s*\|?\s*"
    r"(?P<what>nothing extractable: [^\n]+|billing-dates: \d+|entries: \d+[^\n]*)"
)


def composer_dispositions(run_dir: Path, unit_files: list[dict[str, Any]]) -> dict[str, str]:
    """Per unit file, the composer's own account of it from the maps' FILES-SEEN
    blocks: a file it read and found nothing citable in says why (`nothing
    extractable: <reason>`), and a file that fed only the billing chart says
    `billing-dates: N`. That is the record's own statement, written by the
    stage that read every page, and it is the reason this gate lacked on
    2026-09-16: 97 pleadings, filings, photos and letters, each with a stated
    reason, held the run because the firm's name table had never met them.
    `entries: 0` with no reason explains nothing, so it is not returned.

    The billing-dates account is read wherever it appears in the line, not only
    at its start. The composer writes it BOTH alone (`billing-dates: 29`) and
    combined with the entry count (`entries: 0, billing-dates: 332`), and a
    prefix test saw only the first form. Live 2026-09-23 on an A&P matter: two
    ledgers carrying 348 dates of service between them -- a records-vendor
    upload and a scanner batch -- were each written as `entries: 0,
    billing-dates: N`, matched no billing name pattern, and held a finished
    chronology at the last gate. Entries above zero is NOT this case: such a
    file has citable content and its absence from the document is a real
    question, so it stays unexplained."""
    id_to_name = {f["id"]: file_key(f) for f in unit_files}
    out: dict[str, str] = {}
    for p in sorted(run_dir.glob("map-*.md")):
        for m in SEEN_LINE.finditer(p.read_text(encoding="utf-8")):
            name = id_to_name.get(m.group("id") or "", m.group("name").strip())
            what = m.group("what").strip()
            bills = re.search(r"billing-dates:\s*(\d+)", what)
            entries = re.search(r"entries:\s*(\d+)", what)
            if what.startswith("nothing extractable:"):
                out.setdefault(name, "composer: " + what[len("nothing extractable:") :].strip())
            elif bills and int(bills.group(1)) > 0 and not (entries and int(entries.group(1)) > 0):
                out.setdefault(
                    name,
                    f"evidenced billing dates only ({bills.group(1)}); the billing chart carries them",
                )
    # A file split across pieces has one line per piece. When any piece gave
    # entries the file is a source, so another piece's "nothing extractable"
    # (since 2026-10-24 also compose's "not read (...)" for pages no reader
    # took) never explains it: uncited, it is loss (the 08-27 rule).
    sources = {n for n, c in entry_counts(run_dir, unit_files).items() if c > 0}
    return {n: why for n, why in out.items() if n not in sources}


#: Who wrote a rule row in coverage_decisions.json (coverage_decide's shape).
RULE_BY = "rule"
NO_ENCOUNTER = "read in full; it contains no dated medical encounter"
#: The factual reasons for a file every entry of which a ``filter`` rule removed.
COCLIENT_REASON = "its entries record another patient's care, and were left out of this chronology by rule"
PREINCIDENT_REASON = (
    "its entries record pre-incident care that was reviewed and not itemized (routine or unrelated care with "
    "no bearing on the claimed injuries); it remains available on request"
)
OMITTED = (("coclient", "omitted_coclient.json"), ("preincident", "omitted_preincident.json"))


def omitted_by_rule(run_dir: Path) -> dict[str, str]:
    """``{file_key: reason}`` for each file whose EVERY citation in the full
    assembly left with a block the ``filter`` stage removed by rule. The
    removed blocks record their citations (``cites``: per-file exhibit, file,
    count); the full assembly's counts are ``full_cites.json``, written by the
    same ``filter`` run from the assembly before any removal. A file with even
    one citation outside a removed block is not explained here: that citation
    was kept, and its absence is loss."""
    counts = read_json(run_dir / "full_cites.json", None)
    if not isinstance(counts, dict):
        return {}
    total = {int(k): int(v) for k, v in counts.items()}
    gone: dict[int, dict[str, int]] = {}
    names: dict[int, str] = {}
    for kind, fname in OMITTED:
        for row in read_json(run_dir / fname, []) or []:
            for c in (row.get("cites") if isinstance(row, dict) else None) or []:
                n = int(c.get("exhibit") or 0)
                if c.get("file"):
                    names[n] = str(c["file"])
                gone.setdefault(n, {})[kind] = gone.get(n, {}).get(kind, 0) + int(c.get("n") or 1)
    out: dict[str, str] = {}
    for n, kinds in gone.items():
        if n in names and total.get(n) and sum(kinds.values()) >= total[n]:
            if set(kinds) == {"coclient"}:
                out[names[n]] = COCLIENT_REASON
            elif set(kinds) == {"preincident"}:
                out[names[n]] = PREINCIDENT_REASON
            else:
                out[names[n]] = f"{COCLIENT_REASON}; the rest {PREINCIDENT_REASON[len('its entries ') :]}"
    return out


#: The factual reason for a file every page of which ``visit_cut`` set aside as
#: a repeat print of a visit another file states (plan chron-visit-first).
REPEAT_REASON = "every page of it repeats a record printed in {cover}, which this chronology cites; set aside by rule"
#: The recorded source of that rule row.
REPEAT_SOURCE = "coverage_gate: visit_cut set every page of the file aside as a repeat print (visits.json)"


def set_aside_files(run_dir: Path) -> dict[str, str]:
    """``{file id: reason}`` for each file ``visit_cut`` set aside as a repeat
    print (``visits.json``): a visit's print (``aside``) or a window copy of
    another file's page (``residual_aside``), with every other page of it left
    out as administrative or billing (``layout.left_out``) and none kept in a
    visit, an addendum or a window. The writer never sees it, so it draws no
    entry; it is explained by rule and named in Limitations, never held as
    loss. Empty outside the visit-first form."""
    from ..medchron.visits import layout, record as R

    rec = R.read(run_dir)
    if rec is None:
        return {}
    gone = layout.left_out_pages(layout.relation(run_dir))
    kept = {str(r.get("file_id")) for r in rec.get("residual") or []
            if not all((str(r.get("file_id")), int(p)) in gone for p in r.get("pages") or [])}  # fmt: skip
    aside: dict[str, str] = {}
    for v in rec.get("visits") or []:
        kept |= {str(w.get("file_id")) for w in (v.get("kept") or []) + (v.get("addenda") or [])}
        for a in v.get("aside") or []:
            aside.setdefault(str(a.get("file_id")), str((a.get("cover") or {}).get("file") or "another file"))
    for a in rec.get("residual_aside") or []:
        aside.setdefault(str(a.get("file_id")), str((a.get("cover") or {}).get("file") or "another file"))
    return {fid: REPEAT_REASON.format(cover=cover) for fid, cover in aside.items() if fid not in kept}


def _left_out_files(run_dir: Path) -> set[str]:
    """Visit-first files every page of which is an administrative or billing
    page no window carries (``visits/layout.left_out_files``)."""
    from ..medchron.visits import layout

    return layout.left_out_files(run_dir)


def _left_out_reason() -> str:
    from ..medchron.visits import layout

    return layout.LEFT_OUT_REASON


def entry_counts(run_dir: Path, unit_files: list[dict[str, Any]]) -> dict[str, int]:
    """Per unit file, the entries the composer said it drew from the file,
    summed over every FILES-SEEN line that carries a count (a file split
    across chunks has one line per part, and a part with entries makes the
    file a source even when another part had none). A file the maps never
    name, or name only with another account, is absent."""
    id_to_name = {f["id"]: file_key(f) for f in unit_files}
    out: dict[str, int] = {}
    for p in sorted(run_dir.glob("map-*.md")):
        for m in SEEN_LINE.finditer(p.read_text(encoding="utf-8")):
            entries = re.search(r"entries:\s*(\d+)", m.group("what"))
            if entries:
                name = id_to_name.get(m.group("id") or "", m.group("name").strip())
                out[name] = out.get(name, 0) + int(entries.group(1))
    return out


#: The recorded source of a rule row for a file the composer read and left unnamed.
SILENT_SOURCE = (
    "coverage_gate: the file's whole text, one page, was in a piece the composer answered "
    "({piece}); no line of any map names it, so it drew no entry from it"
)


def silent_reads(run_dir: Path, unit_files: list[dict[str, Any]]) -> dict[str, str]:
    """``{file_key: piece}`` for each one-page file the composer was given
    whole and answered without a word about: the file's header, with its
    fileId and no part label, sits in a ``chunk-*.txt`` whose ``map-*.md``
    came back, no FILES-SEEN line accounts for it, and no line of any map
    cites it. The map is the composer's whole answer to the piece, so a file
    it never cites drew no entry, which is what ``entries: 0`` says.

    WHY (2026-10-22, a client seat): an emailed one-page image, a signature
    graphic too large for the tiny-image rule, held a finished chronology
    because the composer wrote lines for its siblings and none for it, and
    SMD had to account for it by hand. Not this rule, and still held: a file
    no answered piece carried (never read), a file split into parts or of
    more than one page (a reader skipping a record is the loss this gate
    exists for), and a file any map cites (a source, uncited, is loss)."""
    by_id = {str(f.get("id")): file_key(f) for f in unit_files}
    maps = sorted(run_dir.glob("map-*.md"))
    answers = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in maps)
    accounted = {by_id.get(m.group("id") or "", m.group("name").strip()) for m in SEEN_LINE.finditer(answers)}
    out: dict[str, str] = {}
    for mp in maps:
        chunk = mp.with_name("chunk-" + mp.name[len("map-") :]).with_suffix(".txt")
        if not chunk.is_file():
            continue
        for piece in pieces_pages(chunk.read_text(encoding="utf-8", errors="replace")):
            name = by_id.get(str(piece.get("file_id")))
            if not name or name in accounted or name in out or piece["pages"] is None or len(piece["pages"]) != 1:
                continue
            if not re.search(rf"FILE:\s*{re.escape(name)}\s*[,)]", answers):
                out[name] = chunk.stem
    return out


def _tiny_image(raw_by_id: dict[str, dict[str, Any]], f: dict[str, Any]) -> str | None:
    """The orphans decision's measured-size rule, applied to a unit file: an
    image under 8 KB is an email signature or spacer graphic. Curtis held at
    this gate on one such emailed image (2026-10-22) whose seven siblings the
    composer had accounted for and it had not."""
    from ..medchron.decisions import _tiny_image_reason

    return _tiny_image_reason(raw_by_id.get(str(f.get("id"))) or f)


def _settled(name: str, f: dict[str, Any], billing_names: set[str], rules: list, said: dict[str, str]) -> str | None:
    """Every account of an uncited file that is not the composer's entry count."""
    if f.get("compose_skip"):
        return f"compose skipped: {f['compose_skip']}"
    if billing_stem(name) in billing_names or name in billing_names:
        return "in the authored billing-chart set (billing chart carries it)"
    return classify_name(name, rules) or said.get(name)


def _billing_names(d: Path) -> set[str]:
    spec = read_json(d / "billing_docs.json", [])
    return {b["name"] for b in (spec.get("docs") if isinstance(spec, dict) else spec) or []}


def cited_files(slug_dir: Path, unit: str) -> tuple[set[str], set[int]] | None:
    """(cited unit files, hollow exhibits) for the assembled body, or None when
    no body exists. One reader for the gate and for ``rule_rows``, so a file the
    document cites can never also be named to the firm as one no entry is
    drawn from."""
    rd = slug_dir / "runs" / unit
    body = ""
    for cand in ("entries_scoped_final.md", "entries_scoped.md", "entries_final.md"):
        if (rd / cand).is_file():
            body = (rd / cand).read_text(encoding="utf-8")
            break
    if not body:
        return None
    cited_ex, hollow = cited_exhibits(body)
    pm = read_json(slug_dir / "out" / unit / "page_map.json", None)
    if pm is not None:
        files = {f["file"] for e in pm if e["exhibit"] in cited_ex for f in e["files"]}
    else:
        files = {n for n, num in read_json(rd / "exhibit_map.json", {}).items() if num in cited_ex}
    return files, hollow


def rule_rows(slug_dir: Path, unit: str, cfg: Any) -> list[dict[str, str]]:
    """The unit files explained by rule: the composer read each and wrote
    `entries: 0` for it, or every entry it drew from the file was removed by a
    ``filter`` rule (``omitted_by_rule``), and nothing else accounts for it.
    One reader for the gate (which records them) and the Records Reviewed and
    Limitations section (which names them to the firm), so the two can never
    disagree. A cited file is never listed."""
    unit_files = read_json(slug_dir / "units" / f"{unit}.json", [])
    rd = slug_dir / "runs" / unit
    counts = entry_counts(rd, unit_files)
    omitted = omitted_by_rule(rd)
    silent = silent_reads(rd, unit_files)
    repeats = set_aside_files(rd)
    left_out = _left_out_files(rd)
    said = {**composer_dispositions(rd, unit_files), **coverage_decide.reasons(slug_dir, unit, by_rule=False)}
    rules, billing = exclusions(cfg), _billing_names(slug_dir)
    # A file the document cites is never "no entry is drawn from it", whatever
    # its FILES-SEEN count says (a composer miscount, or a citation assemble
    # resolved onto it). With no assembled body nothing is cited yet.
    cited = (cited_files(slug_dir, unit) or (set(), set()))[0]
    out = []
    for f in unit_files:
        name = file_key(f)
        if name in cited or _settled(name, f, billing, rules, said) or str(f.get("id") or "") in left_out:
            continue  # a left-out file is counted in Limitations' one sentence, never named
        why = repeats.get(str(f.get("id") or ""))
        why = why or (NO_ENCOUNTER if counts.get(name) == 0 or name in silent else omitted.get(name))
        if why:
            out.append({"id": str(f.get("id") or ""), "name": name, "reason": why})
    return out


def _record_rules(sr: StageRun, rows: list[dict[str, str]]) -> None:
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for r in rows:
        coverage_decide.record(
            sr.slug_dir,
            {
                "unit": sr.unit.unit,
                "id": r["id"],
                "name": r["name"],
                "reason": r["reason"],
                "by": RULE_BY,
                "source": r.get("source") or "coverage_gate: the composer's FILES-SEEN line reads entries: 0",
                "at": at,
            },
        )


def cited_exhibits(body: str) -> tuple[set[int], set[int]]:
    """(cited, hollow): exhibits with prose in front of a citation, and
    exhibits referenced only by a bare citation line."""
    cited: set[int] = set()
    hollow: set[int] = set()
    for m in re.finditer(r"\(Exhibit (\d+)", body):
        n = int(m.group(1))
        before = body[: m.start()].split("\n")[-1].strip()
        if not before:
            prev = [ln for ln in body[: m.start()].split("\n") if ln.strip()]
            before = prev[-1].strip() if prev else ""
            if before.endswith(")") and CITE_ALONE.fullmatch(before):
                before = ""
        (cited if before else hollow).add(n)
    return cited, hollow - cited


def rehearse(sr: StageRun) -> list[str]:
    """The $0 half, for `jobs rehearse`: for every file in this unit, what
    the gate would say if NOTHING cited it (composition may not have run yet).
    A "needs a citation" line is a file that has neither a disposition, a
    billing-set membership, nor an exclusion class -- the exact hold this gate
    raises when the composer does not cite it. On the tree that died at merge
    this is the answer the run would otherwise have paid four stages to reach.
    """
    d = sr.slug_dir
    uf = d / "units" / f"{sr.unit.unit}.json"
    if not uf.is_file():
        return ["no units file yet (build_units has not run)"]
    unit_files = read_json(uf, [])
    in_unit = {file_key(f): f for f in unit_files}
    rules = exclusions(sr.cfg)
    spec = read_json(d / "billing_docs.json", []) or []
    billing_names = {b["name"] for b in (spec.get("docs") if isinstance(spec, dict) else spec) or []}
    said = composer_dispositions(d / "runs" / sr.unit.unit, unit_files)
    counts = entry_counts(d / "runs" / sr.unit.unit, unit_files)
    omitted = omitted_by_rule(d / "runs" / sr.unit.unit)
    explained = 0
    needs: list[str] = []
    for name in sorted(in_unit):
        if in_unit[name].get("compose_skip"):
            reason: str | None = f"compose skipped: {in_unit[name]['compose_skip']}"
        elif billing_stem(name) in billing_names or name in billing_names:
            reason = "in the authored billing-chart set"
        else:
            reason = classify_name(name, rules) or said.get(name) or omitted.get(name)
            reason = reason or (NO_ENCOUNTER if counts.get(name) == 0 else None)
        if reason:
            explained += 1
        else:
            needs.append(f"  needs a citation: {name[:70]}")
    head = f"{len(in_unit)} unit file(s); with nothing cited: {explained} explained, {len(needs)} would need a citation"
    return [head, *needs[:25]]


def run(sr: StageRun) -> int:
    d = sr.slug_dir
    unit = sr.unit.unit
    rd = d / "runs" / unit
    unit_files = read_json(d / "units" / f"{unit}.json", [])
    in_unit = {file_key(f): f for f in unit_files}
    exclude_names = [re.compile(str(p)) for p in (sr.cfg.get("units", "exclude_name_patterns") or [])]
    rules = exclusions(sr.cfg)

    pulled: dict[str, dict[str, Any]] = {}
    dupes: set[str] = set()
    raw_by_id: dict[str, dict[str, Any]] = {}
    for r in (x for x in read_jsonl(d / "raw_manifest.jsonl") if x.get("ok")):
        raw_by_id[str(r.get("id"))] = r
        (dupes.add(file_key(r)) if r.get("duplicate_of") else pulled.__setitem__(file_key(r), r))
    owners: dict[str, set[str]] = {}
    udir = d / "units"
    for p in sorted(udir.glob("*.json")) if udir.is_dir() else []:
        if p.name.startswith("_"):
            continue
        for f in read_json(p, []):
            owners.setdefault(file_key(f), set()).add(p.stem)
    orphans: dict[str, str] = {}
    for o in (read_json(d / "orphans.json", {}) or {}).get("orphans") or []:
        name, reason = o.get("name"), (o.get("reason") or "").strip()
        if not name or not reason:
            sr.log(f"orphans.json: entry without a name and a reason: {o}")
            return 1
        orphans[name] = reason
    dropped = [
        k
        for k, r in pulled.items()
        if k not in owners
        and k not in dupes
        and k not in orphans
        and (r.get("ext") or "").lower() in EXT_OK
        and not any(rx.search(r.get("name") or "") for rx in exclude_names)
    ]
    if dropped:
        sr.log(
            f"COVERAGE GATE FAIL: {len(dropped)} pulled file(s) never reached the composition set (not duplicates, "
            f"not excluded):"
        )
        for k in sorted(dropped):
            sr.log(f"   x {k[:78]}")
        return 1
    units_seen = {u for us in owners.values() for u in us}
    if len(units_seen) > 1:
        shared = [k for k, us in owners.items() if len(us) > 1]
        elsewhere = sum(1 for k in pulled if k not in in_unit and k in owners)
        sr.log(
            f"  matter has {len(units_seen)} units; {elsewhere} pulled file(s) belong to other units, {len(shared)} in more than one"
        )
    for name in sorted(orphans):
        sr.log(f"    ~ {name[:62]:62s} {orphans[name][:48]}")

    billing_names = _billing_names(d)
    said = {**composer_dispositions(rd, unit_files), **coverage_decide.reasons(d, unit)}
    cited = cited_files(d, unit)
    if cited is None:
        sr.log("COVERAGE GATE: no assembled body found")
        return 1
    cited_files_, hollow = cited
    if hollow:
        sr.log(f"  HOLLOW citations (exhibit referenced with no prose): {sorted(hollow)}")
    return _account(sr, unit_files, cited_files_, raw_by_id, (rules, billing_names, said))


def _account(
    sr: StageRun, unit_files: list[dict[str, Any]], cited_files: set[str], raw_by_id: dict[str, dict], known: tuple
) -> int:
    """Every uncited unit file: explained (by its account, size, or the
    entries: 0 rule, which is recorded) or lost. The exit code."""
    rules, billing_names, said = known
    in_unit = {file_key(f): f for f in unit_files}
    counts = entry_counts(sr.slug_dir / "runs" / sr.unit.unit, unit_files)
    omitted = omitted_by_rule(sr.slug_dir / "runs" / sr.unit.unit)
    silent = silent_reads(sr.slug_dir / "runs" / sr.unit.unit, unit_files)
    repeats = set_aside_files(sr.slug_dir / "runs" / sr.unit.unit)
    left_out = _left_out_files(sr.slug_dir / "runs" / sr.unit.unit)
    unexplained: list[str] = []
    explained: list[tuple[str, str]] = []
    by_rule: list[dict[str, str]] = []
    for name in sorted(set(in_unit) - cited_files):
        f = in_unit[name]
        reason = _settled(name, f, billing_names, rules, said) or _tiny_image(raw_by_id, f)
        if reason is None and str(f.get("id") or "") in left_out:
            reason = _left_out_reason()
        elif reason is None and str(f.get("id") or "") in repeats:
            # Every page a repeat print visit_cut set aside: the writer never saw it.
            reason = repeats[str(f.get("id") or "")]
            by_rule.append({"id": str(f.get("id") or ""), "name": name, "reason": reason, "source": REPEAT_SOURCE})
        elif reason is None and counts.get(name) == 0:
            # The composer read it and drew no entry: the record's own account.
            reason = NO_ENCOUNTER
            by_rule.append({"id": str(f.get("id") or ""), "name": name, "reason": reason})
        elif reason is None and name in silent:
            reason = NO_ENCOUNTER
            source = SILENT_SOURCE.format(piece=silent[name])
            by_rule.append({"id": str(f.get("id") or ""), "name": name, "reason": reason, "source": source})
        elif reason is None and name in omitted:
            # Every entry drawn from it left with a block a filter rule removed.
            reason = omitted[name]
            by_rule.append(
                {
                    "id": str(f.get("id") or ""),
                    "name": name,
                    "reason": reason,
                    "source": "coverage_gate: every citation of the file left with a block the filter stage "
                    "removed by rule (omitted_coclient.json / omitted_preincident.json)",
                }
            )
        (explained.append((name, reason)) if reason else unexplained.append(name))
    if by_rule:
        _record_rules(sr, by_rule)
        sr.log(f"  explained by rule, recorded in {coverage_decide.FILE}: {len(by_rule)}")
    sr.log(
        f"{sr.unit.unit}: {len(in_unit)} file(s); cited {len(cited_files & set(in_unit))}; excluded with reason "
        f"{len(explained)}; UNEXPLAINED {len(unexplained)}"
    )
    for name, reason in explained:
        sr.log(f"    ~ {name[:62]:62s} {reason[:48]}")
    if unexplained:
        return _lost(sr, unexplained, counts, in_unit)
    sr.log("COVERAGE GATE PASS: every source file is cited or explained")
    return 0


def _lost(sr: StageRun, unexplained: list[str], counts: dict[str, int], in_unit: dict[str, dict]) -> int:
    """Every file left is LOSS: entries above zero that the document does not
    cite and no rule removed, or a file the composer never accounted for.
    Never a disclosure; an integrity stop."""
    for name in unexplained[:25]:
        n = counts.get(name)
        seen = "no FILES-SEEN line" if n is None else f"entries: {n}"
        sr.log(f"  - {name[:56]:56s} {f'{seen}, uncited':>26} {in_unit[name].get('chars') or 0:>8} chars")
    rd = sr.slug_dir / "runs" / sr.unit.unit
    (rd / "coverage_unexplained.json").write_text(json.dumps(unexplained, indent=1), encoding="utf-8")
    sr.log(
        f"COVERAGE GATE HOLD (integrity): {len(unexplained)} file(s) the composer drew entries from, or never "
        f"accounted for, are not cited and no rule removed them"
    )
    return 1
