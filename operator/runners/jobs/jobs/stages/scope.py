"""`filter`: scope pre-incident treatment to what bears on the claim. Paid
(judgment tier), one call.

Post-incident entries are kept in full, always. Pre-incident entries are
classified keep/omit by one model call working ONLY from each entry's own
diagnoses and headings, and the decision is recorded per entry so the firm
can audit it. Omitted entries are NOT deleted silently: the document gains a
note stating how many pre-incident encounters were reviewed and not itemized,
with their date span, and the full unfiltered assembly stays on disk.

Under `chronology.pre_incident_history: itemize_all` the firm wants every
pre-incident encounter itemized: no call is made, every entry is kept, the
omitted list is empty, and any note from an earlier run is removed.

In the visit-first form (``runs/<unit>/relation.json``) code has decided
each visit's place already (``medchron/visits/relation``): every entry is
kept, nothing is triaged and no model call is made, as under itemize_all;
build_doc prints the visits relation.json calls history in their own
section after the accident's treatment.

Refuses (exit 1) to scope a document whose merged clusters are missing: a
merge once failed, merged.md never appeared, and this step happily produced
a 155-entry document with all 34 clusters absent and nothing saying so.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .. import llm
from ..medchron import prompts
from .base import StageRun
from ..text_rules import DATE_HEAD as DATE, ENTRY_START as ENTRY

CITED = re.compile(r"\(Exhibit (\d+)\b")
#: Per-exhibit citation counts in the full assembly, read by the coverage gate.
FULL_CITES = "full_cites.json"
VERDICT = re.compile(r"\s*(\d+)\s*\|\s*(MATERIAL|OMIT)\s*\|\s*(.*)")
GRAB_HEADINGS = ("Medical Diagnoses", "Patient Complaints & Limitations", "HPI & Prior Medical History")
NOTE = (
    "[NTD: {n} additional pre-incident encounters dated {span} were reviewed and are not itemized in this "
    "chronology. They record routine or unrelated care with no bearing on the claimed injuries. They remain in "
    "the exhibits and can be itemized on request.]"
)


def is_coclient(header: str, client_name: str, surname: str) -> str | None:
    """The OTHER patient a provider header names, or None.

    A provider header is `<providers> (<patient>) | <heading>`. The test is
    deliberately narrow: the parenthetical must contain this unit's SURNAME
    (co-plaintiffs on a motor-vehicle matter are related and share it) and must
    not contain the client's own given name. Clinical parentheticals carry no
    surname and survive - a dialysis modality, a CMS-1500 form, a second
    radiology interpretation - which matters, because dropping those would
    empty the dialysis and billing entries out of every joint matter.
    """
    given = (client_name or "").split()[0].lower()
    if not given or "|" not in header:
        return None
    for m in re.finditer(r"\(([^)]{3,60})\)", header.split("|", 1)[0]):
        inside = m.group(1)
        if surname.lower() in inside.lower() and given not in inside.lower():
            return inside.strip()
    return None


def strip_coclient(entry_text: str, client_name: str, surname: str) -> tuple[str, list[str]]:
    """(entry without the co-plaintiff's blocks, names removed); see
    ``strip_coclient_blocks``, which also returns each removed block's text."""
    text, blocks = strip_coclient_blocks(entry_text, client_name, surname)
    return text, [who for who, _ in blocks]


def strip_coclient_blocks(entry_text: str, client_name: str, surname: str) -> tuple[str, list[tuple[str, str]]]:
    """(entry without the co-plaintiff's blocks, names removed).

    An entry is a date line followed by one or more `provider (patient) |
    heading` blocks. The composer does NOT always give a co-plaintiff's block
    its own date line - live 2026-09-23, two of her blocks sat INSIDE another
    entry, after the previous block's prose - so testing only the entry's
    second line left them in the delivered document. Every provider header is
    tested, wherever it sits.

    Returns ("", blocks) when nothing but the date line survives, so the caller
    drops the entry whole. Each removed block is ``(patient, block text)``: the
    text carries the block's citations, which the coverage gate reads to
    explain a file whose only entries were another person's (2026-10-24).
    """
    lines = entry_text.splitlines()
    if not lines:
        return entry_text, []
    out, dropping, kept_block = [lines[0]], False, False
    removed: list[tuple[str, list[str]]] = []
    for ln in lines[1:]:
        who = is_coclient(ln, client_name, surname) if ("|" in ln and "(" in ln) else None
        if who:
            dropping = True
            removed.append((who, [ln]))
            continue
        if "|" in ln and _looks_like_header(ln):
            # Any new block header ends the co-client's block. The map prompt
            # does not require a patient label, so an UNLABELLED header is the
            # client's own block and keeping resumes; requiring "(" here once
            # deleted every unlabelled client block after a co-client's (N10-12
            # review 2026-10-06, N11).
            dropping = False
        if dropping:
            removed[-1][1].append(ln)
            continue
        out.append(ln)
        if ln.strip():
            kept_block = True
    blocks = [(who, "\n".join(body)) for who, body in removed]
    if not kept_block:
        return "", blocks
    return "\n".join(out).rstrip() + "\n", blocks


def _looks_like_header(line: str) -> bool:
    """A provider header: text, then ` | `, then a heading - not prose that
    happens to contain a pipe."""
    left, _, right = line.partition("|")
    return bool(left.strip()) and bool(right.strip()) and len(left) < 160


def drop_coclient(sr: StageRun, d: Path, entries: list[dict[str, str]]) -> list[dict[str, str]]:
    """Entries carrying only this unit's client.

    A chronology is ONE patient's, so material the composer attributed to a
    different patient leaves before anything else is decided about it - before
    the pre/post-incident split, before the materiality call. An entry whose
    co-plaintiff block is one of several keeps its other blocks; an entry that
    is nothing but the co-plaintiff's goes entirely. What left is recorded in
    `omitted_coclient.json` so the firm can audit the removal, each row with
    the citations its block carried (``cites``), so the coverage gate can
    explain a file whose only entries were another person's instead of holding
    on it (2026-10-24: a joint matter's shared intake form).

    Joint jobs only. On a single-client job there is no co-plaintiff, and the
    surname test would remove the client's own care under a parenthetical like
    ``(Smith Chiropractic)`` or a short given name (``(Lupe Pamplona)`` for
    Guadalupe), which coverage would then tell the firm was another patient's.
    """
    if not sr.job.joint:
        # A list left by an earlier run would explain files at the coverage gate.
        (d / "omitted_coclient.json").unlink(missing_ok=True)
        return entries
    kept: list[dict[str, str]] = []
    log: list[dict[str, Any]] = []
    whole = 0
    exmap = exhibit_names(d)
    for e in entries:
        text, removed = strip_coclient_blocks(e["text"], sr.unit.client_name, sr.unit.surname)
        for who, block in removed:
            log.append(
                {
                    "date": e["iso"],
                    "patient": who,
                    "head": e["text"].splitlines()[0][:40],
                    "cites": block_cites(block, exmap),
                }
            )
        if not removed:
            kept.append(e)
            continue
        if text.strip():
            kept.append({**e, "text": text})
        else:
            whole += 1
    if not log:
        # A list left by an earlier run would explain files at the coverage gate.
        (d / "omitted_coclient.json").unlink(missing_ok=True)
        return entries
    names = sorted({x["patient"] for x in log})
    sr.log(f"  co-client blocks removed: {len(log)} ({whole} whole entries) ({', '.join(names)[:70]})")
    (d / "omitted_coclient.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    return kept


def exhibit_names(d: Path) -> dict[int, str]:
    """Per-file exhibit number -> file key, from assemble's ``exhibit_map.json``
    (the numbers every citation carries until ``exhibits`` remaps them)."""
    p = d / "exhibit_map.json"
    body = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    return {int(num): str(name) for name, num in body.items()}


def block_cites(text: str, exmap: dict[int, str]) -> list[dict[str, Any]]:
    """Each exhibit a removed block cites, with its file and how many times:
    the record of what left with the block, read by the coverage gate."""
    counts: dict[int, int] = {}
    for m in CITED.finditer(text):
        counts[int(m.group(1))] = counts.get(int(m.group(1)), 0) + 1
    return [{"exhibit": n, "file": exmap.get(n), "n": c} for n, c in sorted(counts.items())]


def _write_omitted(d: Path, omit_pre: list[tuple[dict[str, str], str]]) -> None:
    """``omitted_preincident.json``: each pre-incident entry the triage left
    out, with its reason, heading and the citations it carried (``cites``)."""
    exmap = exhibit_names(d)
    rows = [
        {
            "date": e["iso"],
            "reason": why,
            "head": e["text"].splitlines()[1] if len(e["text"].splitlines()) > 1 else "",
            "cites": block_cites(e["text"], exmap),
        }
        for e, why in omit_pre
    ]
    (d / "omitted_preincident.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")


def split_entries(text: str) -> list[dict[str, str]]:
    entries = []
    for e in ENTRY.split(text):
        e = e.strip()
        m = DATE.match(e)
        if m:
            entries.append({"iso": f"{m.group(3)}-{m.group(1)}-{m.group(2)}", "text": e})
    entries.sort(key=lambda x: x["iso"])
    return entries


def brief(i: int, e: dict[str, str]) -> str:
    """One numbered line per pre-incident entry: its header and up to two
    diagnosis/complaint lines, nothing else reaches the model."""
    lines = e["text"].splitlines()
    head = lines[1] if len(lines) > 1 else ""
    dx: list[str] = []
    grab = False
    for ln in lines:
        s = ln.strip()
        if s in GRAB_HEADINGS:
            grab = True
            continue
        if grab:
            if s and not ln.startswith(" ") and s.istitle() and len(s) < 60 and "(" not in s:
                grab = False
                continue
            if s:
                dx.append(s[:400])
                if len(dx) >= 2:
                    grab = False
    return f"{i}. {e['iso']} | {head[:90]}\n   {' '.join(dx)[:600]}"


def _itemize_all(
    sr: StageRun, d: Path, pre: list[dict[str, str]], post: list[dict[str, str]], why: str = "itemize_all"
) -> int:
    """`chronology.pre_incident_history: itemize_all`: the firm wants every
    pre-incident encounter in the chronology, so nothing is triaged and no
    model call is made. Every entry is kept, the omitted list is empty, and a
    disclosure note or triage reply left by an earlier run is DELETED: build_doc
    renders the note whenever the file exists, so a stale "[NTD: ... not
    itemized]" would otherwise contradict a document that itemizes everything."""
    for stale in ("preincident_note.txt", "preincident_triage.txt"):
        if (d / stale).is_file():
            (d / stale).unlink()
            sr.log(f"  stale {stale} from an earlier run removed")
    kept = sorted(pre + post, key=lambda x: x["iso"])
    (d / "entries_scoped.md").write_text("\n\n".join(e["text"] for e in kept), encoding="utf-8")
    (d / "omitted_preincident.json").write_text(json.dumps([], indent=1), encoding="utf-8")
    sr.log(f"  pre-incident: {why}, {len(pre)} kept, none triaged (no model call)")
    sr.log(f"  scoped document: {len(kept)} entries")
    return 0


def _verdicts(sr: StageRun, d: Path, pre: list[dict[str, str]]) -> dict[int, tuple[str, str]]:
    """Each pre-incident entry's (MATERIAL|OMIT, reason) by its number. One
    paid call over the entries not already decided: a redo reuses the
    delivered job's verdict for a visit (date and provider key) asked with the
    same model, prompt and injuries that the redo did not write anew
    (``medchron/redo_reuse``). The triage file records every verdict, in
    this run's numbering."""
    from ..medchron import redo_reuse

    model, injuries = llm.model_for(sr.cfg, "judgment"), str(sr.job.injuries)
    system = prompts.load("filter-system", sr.cfg)
    asked = redo_reuse.prompt_sha(system)
    prior = redo_reuse.filter_verdicts(sr)  # {} unless a redo
    new = redo_reuse.recomposed(d) if prior else set()  # visits written anew: asked again
    keys = [redo_reuse.filter_key(e["text"], model, injuries, asked) for e in pre]
    verdict: dict[int, tuple[str, str]] = {}
    ask: list[int] = []
    for i, e in enumerate(pre, 1):
        k = keys[i - 1]
        got = None if e["text"].strip() in new or keys.count(k) > 1 else prior.get(k)
        if got is None:
            ask.append(i)
        else:
            verdict[i] = got
    if prior:
        sr.log(f"  redo: {len(verdict)} pre-incident verdict(s) reused, {len(ask)} asked")
    if ask:
        payload = f"CLAIM INJURIES: {sr.job.injuries}\n\nPRE-INCIDENT ENCOUNTERS:\n\n" + "\n\n".join(
            brief(n, pre[i - 1]) for n, i in enumerate(ask, 1)
        )
        r = sr.doorway.call(
            "filter",
            model=model,
            system=system,
            max_tokens=16000,
            messages=[{"role": "user", "content": payload}],
            effort="high",
            stream=True,
            custom_id="filter",
        )
        for line in r.text.splitlines():
            m = VERDICT.match(line)
            if m and 0 < int(m.group(1)) <= len(ask):
                verdict[ask[int(m.group(1)) - 1]] = (m.group(2), m.group(3).strip())
    (d / "preincident_triage.txt").write_text(
        "\n".join(f"{i} | {v} | {why}" for i, (v, why) in sorted(verdict.items())), encoding="utf-8"
    )
    question = {"model": model, "prompt": asked, "injuries": injuries}
    (d / redo_reuse.FILTER_QUESTION).write_text(json.dumps(question, indent=1), encoding="utf-8")
    return verdict


def run(sr: StageRun) -> int:
    d = sr.slug_dir / "runs" / sr.unit.unit
    incident = sr.job.incident_date
    text = (d / "entries.md").read_text(encoding="utf-8")
    clusters, merged_p = d / "clusters.md", d / "merged.md"
    n_clusters = (
        len(re.findall(r"(?m)^##### CLUSTER ", clusters.read_text(encoding="utf-8"))) if clusters.is_file() else 0
    )
    if n_clusters and (not merged_p.is_file() or merged_p.stat().st_size < 50):
        sr.log(f"REFUSING TO SCOPE: {n_clusters} merged cluster(s) expected but merged.md is missing or empty")
        return 1
    merged = merged_p.read_text(encoding="utf-8") if merged_p.is_file() else ""
    full = (text + "\n\n" + merged).strip()
    if not (d / "entries_full.md").is_file():
        (d / "entries_full.md").write_text(full, encoding="utf-8")
    # Every citation in this run's full assembly, per exhibit: what the coverage
    # gate weighs the removed blocks' citations against. Rewritten every run.
    (d / FULL_CITES).write_text(
        json.dumps({str(c["exhibit"]): c["n"] for c in block_cites(full, {})}, indent=1), encoding="utf-8"
    )
    entries = drop_coclient(sr, d, split_entries(full))
    pre = [e for e in entries if e["iso"] < incident]
    post = [e for e in entries if e["iso"] >= incident]
    sr.log(f"{sr.unit.unit}: {len(pre)} pre-incident, {len(post)} post-incident")
    if sr.cfg.itemize_all_pre_incident:
        return _itemize_all(sr, d, pre, post)
    from ..medchron.visits import layout

    if layout.relation(d) is not None:  # visit first: relation.json placed every visit, by code
        return _itemize_all(sr, d, pre, post, "placed by relation.json")
    verdict = _verdicts(sr, d, pre) if pre else {}
    keep_pre, omit_pre = [], []
    for i, e in enumerate(pre, 1):
        v = verdict.get(i)
        (keep_pre.append(e) if v is None or v[0] == "MATERIAL" else omit_pre.append((e, v[1])))  # unclassified KEEPS
    sr.log(f"  pre-incident: {len(keep_pre)} material, {len(omit_pre)} omitted")
    unclassified = [i for i in range(1, len(pre) + 1) if i not in verdict]
    if unclassified:
        sr.log(f"  {len(unclassified)} unclassified, kept by default")
    kept = sorted(keep_pre + post, key=lambda x: x["iso"])
    (d / "entries_scoped.md").write_text("\n\n".join(e["text"] for e in kept), encoding="utf-8")
    _write_omitted(d, omit_pre)
    if omit_pre:
        span = f"{omit_pre[0][0]['iso']} to {omit_pre[-1][0]['iso']}"
        (d / "preincident_note.txt").write_text(NOTE.format(n=len(omit_pre), span=span), encoding="utf-8")
        sr.log(f"  disclosure note written ({span})")
    sr.log(f"  scoped document: {len(kept)} entries")
    return 0
