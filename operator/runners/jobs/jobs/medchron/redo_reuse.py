"""A redo pays only for what changed: the delivered job's paid answers, reused by content.

WHY (2026-12-02). A redo rebuilds a delivered chronology from the merge on
(``redo_seed``). Every paid stage after the merge asks a question the
delivered job may already have answered. An answer is reused only when the
QUESTION is the same, never because a file sat in the same place: copying the
old job's later files into the redo once shipped the old body, its exhibit
merges and its drops into the new chronology.

The old job's work is a read-only side copy beside the redo's own
(``<data_root>/redo-prior/``, made by ``redo_seed``; no stage writes into it
and no stage reads it as its own). Each reuse is keyed by the content of the
question:

* ``filter``: a pre-incident entry's keep/omit verdict by the entry's text
  (with the model and the claimed injuries).
* ``condense``: an entry's short form by its text before condensing, the
  prompt id, the form it is written in and the model; kept only when it still
  passes ``condense.accept`` against the new entry.
* ``classify_scanned``: a scanned page's label by the page itself (its text
  signature, or its picture when it has too little text; ``exhibit_merge.Sigs``), only from a delivered
  run whose controls passed.
* the entry audit: an answer by its request hash, and only when every page
  picture it was asked about is the same page in both jobs (the hash names a
  picture by exhibit and page, never by its bytes).

A miss is simply paid. Nothing here spends anything.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

#: The delivered job's side copy, beside the redo's slug dir (``redo_seed``).
PRIOR_DIR = "redo-prior"
LEDGER = "usage-ledger.jsonl"


def prior_root(sr: Any) -> Path | None:
    """The delivered job's side copy for a redo, else None."""
    if not getattr(sr.job, "redo_of", None):
        return None
    p = Path(sr.slug_dir).parent / PRIOR_DIR
    return p if p.is_dir() else None


def key(**parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def old_model(prior: Path, unit: str, stage: str) -> str | None:
    """The one model the delivered job used for ``stage``, from its own usage
    ledger; None when it used none or more than one (nothing is then reused)."""
    models: set[str] = set()
    try:
        lines = (prior / "runs" / unit / LEDGER).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("stage") == stage and row.get("model"):
            models.add(str(row["model"]))
    return models.pop() if len(models) == 1 else None


# -- filter -----------------------------------------------------------------------


def filter_key(text: str, model: str, injuries: str) -> str:
    return key(stage="filter", text=text.strip(), model=model, injuries=injuries)


def filter_verdicts(sr: Any, model: str, prior: Path | None = None) -> dict[str, tuple[str, str]]:
    """Entry key -> (MATERIAL|OMIT, reason) the delivered job decided, read
    from its own assembly and triage exactly as ``scope.run`` numbered them.
    ``prior``: the delivered job's work (default: the redo's side copy)."""
    from ..stages import scope

    prior = prior or prior_root(sr)
    if prior is None or old_model(prior, sr.unit.unit, "filter") != model:
        return {}
    run = prior / "runs" / sr.unit.unit
    try:
        triage = (run / "preincident_triage.txt").read_text(encoding="utf-8")
        text = (run / "entries.md").read_text(encoding="utf-8")
    except OSError:
        return {}
    merged = (run / "merged.md").read_text(encoding="utf-8") if (run / "merged.md").is_file() else ""
    with tempfile.TemporaryDirectory(prefix="redo-filter-") as tmp:
        entries = scope.drop_coclient(sr, Path(tmp), scope.split_entries((text + "\n\n" + merged).strip()))
    pre = [e for e in entries if e["iso"] < sr.job.incident_date]
    said: dict[int, tuple[str, str]] = {}
    for line in triage.splitlines():
        m = scope.VERDICT.match(line)
        if m:
            said[int(m.group(1))] = (m.group(2), m.group(3).strip())
    injuries = str(sr.job.injuries)
    return {filter_key(e["text"], model, injuries): said[i] for i, e in enumerate(pre, 1) if i in said}


# -- condense ---------------------------------------------------------------------

CONDENSE_PROMPT = "condense-system"


def condense_key(text: str, form: str, model: str) -> str:
    return key(stage="condense", text=text.strip(), prompt=CONDENSE_PROMPT, form=form, model=model)


def condensed(sr: Any, form: str, model: str, prior: Path | None = None) -> dict[str, str]:
    """Condense key -> the delivered job's short form, for each entry it
    condensed (an entry it kept long is asked again). ``prior`` as for
    ``filter_verdicts``."""
    from ..stages.condense import split_entries

    prior = prior or prior_root(sr)
    if prior is None or old_model(prior, sr.unit.unit, "condense") != model:
        return {}
    run = prior / "runs" / sr.unit.unit
    try:
        _, after = split_entries((run / "entries_condensed.md").read_text(encoding="utf-8"))
    except OSError:
        return {}
    for name in ("entries_final.md", "entries_scoped_final.md"):
        try:
            _, before = split_entries((run / name).read_text(encoding="utf-8"))
        except OSError:
            continue
        if len(before) == len(after):
            return {condense_key(b, form, model): a for b, a in zip(before, after, strict=True) if a != b}
    return {}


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


def labels_by_page(sr: Any, sfx: str) -> dict[str, str]:
    """Page signature -> the label the delivered job gave that page, from a
    run whose controls passed. A signature labelled two ways is left out."""
    prior = prior_root(sr)
    if prior is None:
        return {}
    try:
        got = json.loads((prior / f"scanned_labels{sfx}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(got, dict) or got.get("controls_ok") is not True:
        return {}
    import re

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
    "CONDENSE_PROMPT",
    "PRIOR_DIR",
    "PriorAnswers",
    "condense_key",
    "condensed",
    "exhibits",
    "filter_key",
    "filter_verdicts",
    "key",
    "labels_by_page",
    "old_model",
    "prior_root",
    "sig_at",
]
