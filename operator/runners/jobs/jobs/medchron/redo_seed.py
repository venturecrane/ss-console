"""A redo rebuilds from the delivered job's saved work; it reads nothing again.

WHY (2026-12-02). A redo of a delivered chronology in the current form (each
visit written once) changes only what happens from the merge on: the records,
their text and pictures, the map of every chunk and the assembled entries are
the delivered job's, already paid for. So the redo starts from them:

1. ``stage`` (root, ``redo_form`` before the submit) copies the delivered job's
   ``data/<slug>/`` into the run dir's ``redo-seed/<old id>/``, from its own
   job dir while that is on the volume or from a copy root names. It never
   copies what would count the old job's spend or claim its delivery: each
   unit's ``usage-ledger.jsonl`` and ``delivery.json``, ``out/`` (the old
   exhibits, the document and its picture cache), the entry audit's record and
   tripwire release, and every review record. For each unit it keeps, under
   ``runs/<unit>/redo_prior/``, the old pre-condense and condensed entries
   (``condense`` reuses an unchanged entry's short form), the old exhibits'
   page map and one text signature per page (``pages_match``).
2. ``seed`` (the daemon, root, writing the redo's ``job.yaml``) copies the
   staged work into the redo's own ``data/<slug>/`` once, reopens every stage
   from ``merge`` on (none of them may be skipped as done: the merge is the
   change), and writes ``redo-seed.json``. Nothing before the merge runs again:
   no download, no selection, no reading of records the firm added since.
3. A redo not seeded is refused by its first stage, ``list_matter``
   (``listing.UNSEEDED_EXIT``), before it reads anything, so it can never fall
   back to a paid fresh run.
4. ``classify_scanned`` keeps the old labels only when ``pages_match``: every
   rebuilt exhibit holds the same pages, in order, as the delivered one (its
   page map and each page's text signature). Otherwise it classifies again,
   and every saved entry-read answer is set aside (``set_aside_answers``): the
   answers name pictures by exhibit and page, never by their bytes, so an
   answer about a renumbered page could be read as an answer about another.
5. The entry audit reuses a saved answer only when its request hash matches
   (``entry_audit_io``), so only changed entries are read and paid for.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

SEED_DIR = "redo-seed"
MARKER = "redo-seed.json"
PRIOR = "redo_prior"
FROM_STAGE = "merge"
#: A unit's run files never carried into a redo: the old spend, the old
#: delivery, the old audit record and its release.
DENY_RUN = frozenset(
    {"usage-ledger.jsonl", "delivery.json", "entry_read.json", "tripwire-release.json", "redo-pages.json"}
)
#: The old pre-condense entries (the first that exists) and its condensed text.
ENTRIES = ("entries_scoped_final.md", "entries_final.md")
CONDENSED = "entries_condensed.md"
PAGES = "exhibit_pages.json"
PAGE_MAP = "page_map.json"
ANSWERS = "entry_read"


class SeedMissing(RuntimeError):
    """A redo whose saved work was not seeded: nothing may run."""


def _denied(rel: Path) -> bool:
    parts = rel.parts
    if not parts or parts[0] == "out":
        return True
    if "review" in rel.name and ANSWERS not in parts:
        return True
    return len(parts) == 3 and parts[0] == "runs" and parts[2] in DENY_RUN


def page_signatures(outdir: Path) -> dict[str, list[str]]:
    """Exhibit number -> the sha256 of each page's text, in order. {} when
    the exhibits cannot be read (nothing then matches)."""
    from ..matter.pdf import page_texts
    from ..stages.classify import resolve_exhibit_files

    out: dict[str, list[str]] = {}
    try:
        files = resolve_exhibit_files(outdir)
    except (OSError, ValueError):
        return {}
    for ex, path in sorted(files.items()):
        try:
            out[str(ex)] = [hashlib.sha256(str(t).encode()).hexdigest() for t in page_texts(path)]
        except Exception:  # noqa: BLE001 - an unreadable exhibit matches nothing
            return {}
    return out


def _prior(source: Path, unit: str, dest: Path) -> None:
    """``runs/<unit>/redo_prior/``: what the redo compares with and reuses."""
    run, outdir = source / "runs" / unit, source / "out" / unit
    dest.mkdir(parents=True, exist_ok=True)
    for name in (*ENTRIES, CONDENSED):
        if (run / name).is_file():
            shutil.copy2(run / name, dest / name)
    if (outdir / PAGE_MAP).is_file():
        shutil.copy2(outdir / PAGE_MAP, dest / PAGE_MAP)
        (dest / PAGES).write_text(json.dumps(page_signatures(outdir)), encoding="utf-8")


def staging(run_dir: Path, old: str) -> Path:
    return Path(run_dir) / SEED_DIR / old


def stage(source: Path, dest: Path, units: list[str]) -> dict[str, Any]:
    """Copy ``source`` (a delivered job's ``data/<slug>/``) to ``dest``, less
    what a redo never carries, and each unit's ``redo_prior``. Raises
    SeedMissing when the source does not hold every unit's assembled work."""
    source = Path(source)
    missing = [u for u in units if not (source / "runs" / u / "clusters.md").is_file()]
    if not source.is_dir() or not units or missing:
        raise SeedMissing(f"the delivered job's saved work is not at {source} (no assembled entries for {missing})")
    if dest.exists():
        shutil.rmtree(dest)
    copied = 0
    for p in sorted(source.rglob("*")):
        rel = p.relative_to(source)
        if p.is_dir() or _denied(rel):
            continue
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest / rel)
        copied += 1
    for u in units:
        _prior(source, u, dest / "runs" / u / PRIOR)
    return {"files": copied, "units": list(units)}


def seed(staged: Path, slug_dir: Path, units: list[str], reopen: list[str]) -> bool:
    """Copy the staged work into the redo's ``slug_dir`` once and reopen
    ``reopen`` (every stage from ``merge`` on) in each unit's state. True when
    seeded now, False when it already was (a resume keeps its own state)."""
    from .state import RunState, state_path

    if (slug_dir / MARKER).is_file():
        return False
    if not Path(staged).is_dir():
        raise SeedMissing(f"no staged work at {staged}; nothing was read")
    shutil.copytree(staged, slug_dir, dirs_exist_ok=True)
    for u in units:
        st = RunState.load_or_new(state_path(slug_dir.parent, slug_dir.name, u), slug=slug_dir.name, unit=u)
        st.outcome = st.outcome_reason = st.expected_finish = None
        for rec in st.stages.values():
            rec.dollars_after = None  # the old job's spend is not this job's
        st.invalidate(list(reopen))
    (slug_dir / MARKER).write_text(json.dumps({"from": FROM_STAGE, "units": list(units)}), encoding="utf-8")
    shutil.rmtree(staged, ignore_errors=True)
    return True


def pages_match(slug_dir: Path, unit: str) -> bool:
    """Every rebuilt exhibit holds the delivered one's pages, in order: the
    same page map entries (exhibit, title, files) and page text signatures."""
    prior = slug_dir / "runs" / unit / PRIOR
    outdir = slug_dir / "out" / unit
    try:
        old_map = json.loads((prior / PAGE_MAP).read_text(encoding="utf-8"))
        old_pages = json.loads((prior / PAGES).read_text(encoding="utf-8"))
        new_map = json.loads((outdir / PAGE_MAP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    keys = ("exhibit", "title", "files", "total_pages")
    if [{k: e.get(k) for k in keys} for e in old_map] != [{k: e.get(k) for k in keys} for e in new_map]:
        return False
    return bool(old_pages) and page_signatures(outdir) == old_pages


def set_aside_answers(slug_dir: Path, unit: str) -> int:
    """Move every saved entry-read answer out of reach (``redo_prior/``)."""
    run = slug_dir / "runs" / unit
    src = run / ANSWERS
    if not src.is_dir():
        return 0
    n = sum(1 for _ in src.glob("*.json"))
    dest = run / PRIOR / "entry_read_set_aside"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.move(str(src), str(dest))
    return n


def condensed_by_text(slug_dir: Path, unit: str) -> dict[str, str]:
    """sha256 of an old pre-condense entry -> its old condensed text, from
    ``redo_prior``. {} when the two files do not pair entry for entry."""
    from ..stages.condense import split_entries

    prior = slug_dir / "runs" / unit / PRIOR
    src = next((prior / n for n in ENTRIES if (prior / n).is_file()), None)
    if src is None or not (prior / CONDENSED).is_file():
        return {}
    _, before = split_entries(src.read_text(encoding="utf-8"))
    _, after = split_entries((prior / CONDENSED).read_text(encoding="utf-8"))
    if len(before) != len(after):
        return {}
    return {text_key(b): a for b, a in zip(before, after, strict=True)}


def text_key(entry: str) -> str:
    return hashlib.sha256(entry.strip().encode()).hexdigest()


__all__ = [
    "FROM_STAGE",
    "MARKER",
    "PRIOR",
    "SEED_DIR",
    "SeedMissing",
    "condensed_by_text",
    "page_signatures",
    "pages_match",
    "seed",
    "set_aside_answers",
    "stage",
    "staging",
    "text_key",
]
