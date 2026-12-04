"""A redo pays only for what changed: the delivered job's paid answers, reused by content.

WHY (2026-12-02). A redo rebuilds a delivered chronology from ``visit_cut`` on
(``redo_seed``). Every paid stage after the writer asks a question the
delivered job may already have answered. An answer is reused only when the
QUESTION is the same, never because a file sat in the same place: copying the
old job's later files into the redo once shipped the old body, its exhibit
merges and its drops into the new chronology.

The old job's work is a read-only side copy beside the redo's own
(``<data_root>/redo-prior/``, made by ``redo_seed``; no stage writes into it
and no stage reads it as its own). Each reuse is keyed by the content of the
question:

* ``filter``: a pre-incident entry's keep/omit verdict by its visit (date and
  provider key, ``cluster_of``), with the model, the system prompt's content
  and the claimed injuries the delivered job recorded (``FILTER_QUESTION``),
  only when those verdicts rebuild what it kept and left out, and never for a
  visit the redo wrote anew (``recomposed``: in the visit-first form, every one).
* ``classify_scanned``: a scanned page's label by the page itself (its text
  signature, or its picture when it has too little text; ``exhibit_merge.Sigs``),
  only from a delivered run whose controls passed and that asked with the same
  model and system prompt content.
* the entry audit: an answer by its request hash, and only when every page
  picture it was asked about is the same page in both jobs (the hash names a
  picture by exhibit and page, never by its bytes).

The condense is never reused: its old input is not kept apart from what the
exhibit merge rewrote, so an old short form cannot be tied to its question.

A miss is simply paid. Nothing here spends anything.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

#: The delivered job's side copy, beside the redo's slug dir (``redo_seed``).
PRIOR_DIR = "redo-prior"


def prior_root(sr: Any) -> Path | None:
    """The delivered job's side copy for a redo, else None."""
    if not getattr(sr.job, "redo_of", None):
        return None
    p = Path(sr.slug_dir).parent / PRIOR_DIR
    return p if p.is_dir() else None


def key(**parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


# -- filter -----------------------------------------------------------------------

#: The question the filter's verdicts answered (``scope._verdicts`` writes it
#: beside ``preincident_triage.txt``): the model, the system prompt's content
#: hash and the claimed injuries. A delivered job without it lends no verdict.
FILTER_QUESTION = "filter-question.json"


def prompt_sha(system: str) -> str:
    """The content hash of a system prompt, as filled for the job."""
    return hashlib.sha256(system.encode("utf-8")).hexdigest()


def cluster_of(text: str) -> tuple[str, str]:
    """An entry's visit, as ``assemble`` groups write-ups into one: its date
    (ISO) and its provider key (``assemble.norm_provider`` of the provider
    before the first ``|`` on the line under the date)."""
    from ..stages.assemble import norm_provider

    lines = text.strip().splitlines()
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})", lines[0].strip()) if lines else None
    iso = f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else (lines[0].strip() if lines else "")
    head = lines[1] if len(lines) > 1 else ""
    return iso, norm_provider(head.split("|")[0].strip() if "|" in head else "")


def filter_key(text: str, model: str, injuries: str, prompt: str) -> str:
    """The filter's question for one entry: its visit (``cluster_of``), the
    model, the prompt's content and the injuries. Not the entry's words: a
    redo re-runs the writer and the merge, which may reword a visit
    (``recomposed`` decides which visits are asked again)."""
    iso, provider = cluster_of(text)
    return key(stage="filter", date=iso, provider=provider, model=model, injuries=injuries, prompt=prompt)


def recomposed(run: Path) -> set[str]:
    """The entries this run wrote anew, by their stripped text: each is a new
    visit and the filter asks about it again. In the visit-first form
    (``visits.json``, ``visit_cut``) every entry the merge left is one
    (``entries.md`` and ``merged.md``, the files ``filter`` reads): the writer
    wrote each visit once from every print, so no delivered verdict answered
    its question. Empty otherwise."""
    from ..stages import scope
    from .visits import record as R

    if R.read(run) is None:
        return set()
    out: set[str] = set()
    for name in ("entries.md", "merged.md"):
        try:
            text = (run / name).read_text(encoding="utf-8")
        except OSError:
            continue
        out |= {e["text"].strip() for e in scope.split_entries(text)}
    return out


def _scoped_as_delivered(run: Path, pre: list[dict[str, str]], post: list[dict[str, str]], said: dict) -> bool:
    """The verdicts, laid on the entries as rebuilt here, give exactly what the
    delivered job kept (``entries_scoped.md``) and left out
    (``omitted_preincident.json``). Anything else means the numbering here is
    not the numbering the verdicts were given in."""
    keep = [e for i, e in enumerate(pre, 1) if i not in said or said[i][0] == "MATERIAL"]
    omit = [(e["iso"], said[i][1]) for i, e in enumerate(pre, 1) if i in said and said[i][0] != "MATERIAL"]
    try:
        scoped = (run / "entries_scoped.md").read_text(encoding="utf-8")
        omitted = json.loads((run / "omitted_preincident.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(omitted, list) or not all(isinstance(r, dict) for r in omitted):
        return False
    kept = "\n\n".join(e["text"] for e in sorted(keep + post, key=lambda x: x["iso"]))
    return kept == scoped and omit == [(r.get("date"), r.get("reason")) for r in omitted]


def filter_verdicts(sr: Any, prior: Path | None = None) -> dict[str, tuple[str, str]]:
    """Filter key -> (MATERIAL|OMIT, reason) the delivered job decided, read
    from its own assembly and triage exactly as ``scope.run`` numbered them,
    each keyed by the question it answered (``FILTER_QUESTION``). Nothing is
    lent unless those verdicts rebuild the delivered job's own kept and
    omitted entries. ``prior``: the delivered job's work (default: the redo's
    side copy)."""
    from ..stages import scope

    prior = prior or prior_root(sr)
    if prior is None:
        return {}
    run = prior / "runs" / sr.unit.unit
    try:
        q = json.loads((run / FILTER_QUESTION).read_text(encoding="utf-8"))
        triage = (run / "preincident_triage.txt").read_text(encoding="utf-8")
        text = (run / "entries.md").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return {}
    if not isinstance(q, dict) or not all(isinstance(q.get(k), str) for k in ("model", "prompt", "injuries")):
        return {}
    merged = (run / "merged.md").read_text(encoding="utf-8") if (run / "merged.md").is_file() else ""
    with tempfile.TemporaryDirectory(prefix="redo-filter-") as tmp:
        entries = scope.drop_coclient(sr, Path(tmp), scope.split_entries((text + "\n\n" + merged).strip()))
    pre = [e for e in entries if e["iso"] < sr.job.incident_date]
    post = [e for e in entries if e["iso"] >= sr.job.incident_date]
    said: dict[int, tuple[str, str]] = {}
    for line in triage.splitlines():
        m = scope.VERDICT.match(line)
        if m:
            said[int(m.group(1))] = (m.group(2), m.group(3).strip())
    if not _scoped_as_delivered(run, pre, post, said):
        return {}
    out: dict[str, tuple[str, str]] = {}
    seen: dict[str, int] = {}
    for i, e in enumerate(pre, 1):
        k = filter_key(e["text"], q["model"], q["injuries"], q["prompt"])
        seen[k] = seen.get(k, 0) + 1
        if i in said:
            out[k] = said[i]
    # Two delivered entries of one visit: which verdict is whose cannot be told.
    return {k: v for k, v in out.items() if seen[k] == 1}


# -- page signatures ----------------------------------------------------------------


@lru_cache(maxsize=512)
def _sigs(path: str, mtime: float) -> tuple[str, ...] | None:
    """Every page's signature in one exhibit (``exhibit_merge.Sigs``: its text,
    or its picture when it has too little), or None when unreadable."""
    from ..stages.exhibit_merge import Sigs

    try:
        full = Sigs(Path(path)).full()
    except Exception:  # noqa: BLE001 - an unreadable exhibit matches nothing
        return None
    return tuple(full) if full is not None else None


def sig_at(path: Path | None, page: int) -> str | None:
    if path is None or not path.is_file():
        return None
    sigs = _sigs(str(path), path.stat().st_mtime)
    return sigs[page - 1] if sigs is not None and 0 < page <= len(sigs) else None


def exhibits(outdir: Path, *, pre_strip: bool = False) -> dict[int, Path]:
    """Exhibit number -> PDF (``classify.resolve_exhibit_files``); with
    ``pre_strip`` each exhibit's ``.orig`` where the strip left one."""
    from ..stages.classify import resolve_exhibit_files

    try:
        files = resolve_exhibit_files(outdir)
    except (OSError, ValueError):
        return {}
    if pre_strip:
        files = {e: (Path(str(p) + ".orig") if Path(str(p) + ".orig").is_file() else p) for e, p in files.items()}
    return files


# -- classify_scanned ---------------------------------------------------------------


def labels_by_page(sr: Any, sfx: str, model: str, prompt: str) -> dict[str, str]:
    """Page signature -> the label the delivered job gave that page, from a
    run whose controls passed and that asked with this ``model`` and this
    system prompt (``prompt``: its content hash, recorded in the labels file).
    A signature labelled two ways is left out."""
    prior = prior_root(sr)
    if prior is None:
        return {}
    try:
        got = json.loads((prior / f"scanned_labels{sfx}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(got, dict) or got.get("controls_ok") is not True:
        return {}
    if got.get("model") != model or got.get("prompt") != prompt:
        return {}
    files = exhibits(prior / "out" / sr.unit.unit, pre_strip=True)
    out: dict[str, str] = {}
    clash: set[str] = set()
    for k, lab in (got.get("labels") or {}).items():
        m = re.match(r"^Ex(\d+)p(\d+)$", str(k))
        if not m:
            continue
        s = sig_at(files.get(int(m.group(1))), int(m.group(2)))
        if s is None:
            continue
        if out.get(s, lab) != lab:
            clash.add(s)
        out[s] = str(lab)
    return {s: lab for s, lab in out.items() if s not in clash}


# -- the entry audit ----------------------------------------------------------------


class PriorAnswers:
    """The delivered job's saved entry-read answers by request hash, each
    reused only when every page picture it names is the same page in both
    jobs' exhibits."""

    def __init__(self, sr: Any) -> None:
        self.prior = prior_root(sr)
        self.unit = sr.unit.unit
        self.new_out = Path(sr.slug_dir) / "out" / sr.unit.unit
        self.by_hash: dict[str, Path] = {}
        if self.prior is None:
            return
        d = self.prior / "runs" / self.unit / "entry_read"
        for f in sorted(d.glob("*.json")) if d.is_dir() else []:
            if f.name.endswith(".request.json"):
                continue
            try:
                h = json.loads(f.read_text(encoding="utf-8")).get("hash")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(h, str):
                self.by_hash[h] = f
        self._old: dict[int, Path] | None = None
        self._new: dict[int, Path] | None = None

    def __bool__(self) -> bool:
        return bool(self.by_hash)

    def get(self, h: str, pictures: list[tuple[int, int]]) -> dict[str, Any] | None:
        f = self.by_hash.get(h)
        if f is None or self.prior is None:
            return None
        if pictures:
            if self._old is None:
                self._old = exhibits(self.prior / "out" / self.unit)
                self._new = exhibits(self.new_out)
            for ex, p in pictures:
                a = sig_at(self._old.get(ex), p)
                if a is None or a != sig_at((self._new or {}).get(ex), p):
                    return None
        try:
            got = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return got if isinstance(got, dict) else None


__all__ = [
    "FILTER_QUESTION",
    "cluster_of",
    "recomposed",
    "PRIOR_DIR",
    "PriorAnswers",
    "exhibits",
    "filter_key",
    "filter_verdicts",
    "key",
    "labels_by_page",
    "prior_root",
    "prompt_sha",
    "sig_at",
]
