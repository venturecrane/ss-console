"""A redo rebuilds from the delivered job's saved work; it reads nothing again.

WHY (2026-12-02). A redo of a delivered chronology in the current form (each
visit written once) changes only what happens from the merge on: the records,
their text and pictures, the map of every chunk and the assembled entries are
the delivered job's, already paid for. So the redo starts from them.

ONLY WHAT COMES BEFORE THE MERGE IS SEEDED (``SEED_ALLOW``). An earlier
version copied the delivered job's whole directory less a deny-list, and the
old job's later files rode into the redo: the old body (without its Prior
Medical History), its exhibit merges in the limitations, its page drops on new
exhibit numbers, its audit release. Now the redo's own directory holds only
the inputs the stages before the merge produced, which the redo does not run
again, and nothing any stage from the merge on writes.

THE DELIVERED JOB'S LATER WORK IS A READ-ONLY SIDE COPY (``PRIOR``), beside the
redo's directory, never in it. ``redo_reuse`` reads it to reuse a paid answer
whose question is unchanged; no stage reads it as its own.

1. ``stage`` (root, ``redo_form`` before the submit) copies the delivered job's
   ``data/<slug>/`` into ``redo-seed/<token>/``: ``seed/`` (the allow-list) and
   ``prior/`` (its ``runs/``, ``out/`` and top-level records, every file
   read-only). The token is unique to this ``redo_form`` run and rides the
   redo's envelope (``redo_staging``), so a second run never touches it.
2. ``seed`` (the daemon, root, writing the redo's ``job.yaml``) copies ``seed/``
   into the redo's ``data/<slug>/`` and ``prior/`` to ``data/redo-prior/``
   once, reopens every stage from ``merge`` on, and writes ``redo-seed.json``.
3. A redo not seeded is refused by its first stage, ``list_matter``
   (``listing.UNSEEDED_EXIT``), before it reads anything, so it can never fall
   back to a paid fresh run.
"""

from __future__ import annotations

import fnmatch
import json
import os
import shutil
import stat
from pathlib import Path
from typing import Any

from .redo_reuse import PRIOR_DIR

SEED_DIR = "redo-seed"
MARKER = "redo-seed.json"
PRIOR = PRIOR_DIR
FROM_STAGE = "merge"

#: Everything a redo's own directory starts from: what the stages before the
#: merge wrote, and nothing the merge or any later stage writes. A top-level
#: name is a file, or a directory copied whole; ``runs/*/<name>`` is per unit.
SEED_ALLOW: tuple[str, ...] = (
    # list_matter, decide_selection, download
    "manifest.json",
    "folders.json",
    "include.json",
    "named_excluded.json",
    "raw",
    "raw_manifest.jsonl",
    # index_msg, decide_fold, fold_msg
    "msg_raw",
    "msg_manifest.jsonl",
    "msg_attachments.json",
    "msg_fold.json",
    "msg_pdfs",
    # extract, extract_after_fold, content_dupes, vision
    "extracted.jsonl",
    "text",
    "text_duplicates.json",
    "vision_skip.json",
    "scan_queue.json",
    "ocr_results.jsonl",
    "partial",
    "batch",
    # decide_billing_docs, billing_extract
    "billing_docs.json",
    "billing_extract.jsonl",
    "billing_gaps.json",
    "billing_gaps-*.json",
    # decide_units, build_units, identity, decide_orphans
    "units.json",
    "units",
    "identity_holds.json",
    "orphans.json",
    "orphan_holds.json",
    # per unit: the run's stage marks and form, identity, map, repair, assemble
    "runs/*/state.json",
    "runs/*/form.json",
    "runs/*/identity_*.json",
    "runs/*/chunk-*",
    "runs/*/map-*",
    "runs/*/repair-*.json",
    "runs/*/unread_pages.json",
    "runs/*/exhibit_map.json",
    "runs/*/entries.md",
    "runs/*/clusters.md",
    "runs/*/billing_dates.md",
    "runs/*/conflicts.md",
    "runs/*/files_seen.md",
)


class SeedMissing(RuntimeError):
    """A redo whose saved work was not seeded: nothing may run."""


def allowed(rel: Path) -> bool:
    """``rel`` (relative to a job's ``data/<slug>/``) is seeded."""
    parts = rel.parts
    if not parts:
        return False
    if parts[0] == "runs":
        return len(parts) == 3 and any(
            p.startswith("runs/*/") and fnmatch.fnmatchcase(parts[2], p[len("runs/*/") :]) for p in SEED_ALLOW
        )
    return any("/" not in p and fnmatch.fnmatchcase(parts[0], p) for p in SEED_ALLOW)


def _prior_wanted(rel: Path) -> bool:
    """The side copy: the old job's runs, exhibits and top-level records."""
    parts = rel.parts
    return bool(parts) and (parts[0] in ("runs", "out") or (len(parts) == 1 and rel.suffix in (".json", ".jsonl")))


def staging(run_dir: Path, token: str) -> Path:
    if not token or "/" in token or token in (".", ".."):
        raise SeedMissing(f"no staging named for this redo ({token!r}); nothing was read")
    return Path(run_dir) / SEED_DIR / token


def _copy(source: Path, dest: Path, keep: Any, read_only: bool = False) -> int:
    n = 0
    for p in sorted(source.rglob("*")):
        rel = p.relative_to(source)
        if p.is_dir() or not keep(rel):
            continue
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest / rel)
        if read_only:
            os.chmod(dest / rel, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        n += 1
    return n


def stage(source: Path, dest: Path, units: list[str]) -> dict[str, Any]:
    """Copy ``source`` (a delivered job's ``data/<slug>/``) into ``dest``:
    ``seed/`` (``SEED_ALLOW``) and ``prior/`` (read-only). Raises SeedMissing
    when the source does not hold every unit's assembled work, or ``dest``
    is already in use."""
    source = Path(source)
    missing = [u for u in units if not (source / "runs" / u / "clusters.md").is_file()]
    if not source.is_dir() or not units or missing:
        raise SeedMissing(f"the delivered job's saved work is not at {source} (no assembled entries for {missing})")
    if dest.exists():
        raise SeedMissing(f"{dest} is already staged; nothing was copied")
    seeded = _copy(source, dest / "seed", lambda rel: allowed(rel) and _unit_of(rel) in (None, *units))
    kept = _copy(source, dest / "prior", _prior_wanted, read_only=True)
    return {"files": seeded, "prior_files": kept, "units": list(units)}


def _unit_of(rel: Path) -> str | None:
    return rel.parts[1] if rel.parts and rel.parts[0] == "runs" and len(rel.parts) > 1 else None


def seed(staged: Path, slug_dir: Path, units: list[str], reopen: list[str]) -> bool:
    """Copy the staged work into the redo's ``slug_dir`` and its side copy
    beside it once, and reopen ``reopen`` (every stage from ``merge`` on) in
    each unit's state. True when seeded now, False when it already was (a
    resume keeps its own state)."""
    from .state import RunState, state_path

    if (slug_dir / MARKER).is_file():
        return False
    if not (Path(staged) / "seed").is_dir():
        raise SeedMissing(f"no staged work at {staged}; nothing was read")
    shutil.copytree(Path(staged) / "seed", slug_dir, dirs_exist_ok=True)
    prior = slug_dir.parent / PRIOR
    if prior.exists():
        _writable(prior)
        shutil.rmtree(prior)
    if (Path(staged) / "prior").is_dir():
        shutil.copytree(Path(staged) / "prior", prior)
    for u in units:
        st = RunState.load_or_new(state_path(slug_dir.parent, slug_dir.name, u), slug=slug_dir.name, unit=u)
        st.outcome = st.outcome_reason = st.expected_finish = None
        for rec in st.stages.values():
            rec.dollars_after = None  # the old job's spend is not this job's
        st.invalidate(list(reopen))
    (slug_dir / MARKER).write_text(json.dumps({"from": FROM_STAGE, "units": list(units)}), encoding="utf-8")
    _writable(Path(staged))
    shutil.rmtree(staged, ignore_errors=True)
    return True


def _writable(root: Path) -> None:
    """Let a read-only side copy be removed (its files, not its directories, are read-only)."""
    for p in root.rglob("*"):
        if p.is_file():
            os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)


__all__ = [
    "FROM_STAGE",
    "MARKER",
    "PRIOR",
    "SEED_ALLOW",
    "SEED_DIR",
    "SeedMissing",
    "allowed",
    "seed",
    "stage",
    "staging",
]
