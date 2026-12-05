"""A redo rebuilds from the delivered job's saved work; it reads nothing again.

WHY (2026-12-02; from ``visit_cut`` since 2026-12-03, plan chron-visit-first).
A redo of a delivered chronology in the current form (each visit cut out of
the pages and written once) changes what happens from ``visit_cut`` on: the
records, their text and pictures, their transcripts and the units are the
delivered job's, already paid for. So the redo starts from them. The writer
runs again, one request per visit: the delivered job's window maps
(``chunk-*``, ``map-*``) and everything assembled from them are never seeded
(``NEVER_SEEDED``).

ONLY WHAT COMES BEFORE ``visit_cut`` IS SEEDED (``SEED_ALLOW``). An earlier
version copied the delivered job's whole directory less a deny-list, and the
old job's later files rode into the redo: the old body (without its Prior
Medical History), its exhibit merges in the limitations, its page drops on new
exhibit numbers, its audit release. Now the redo's own directory holds only
the inputs the stages before ``visit_cut`` produced, which the redo does not
run again, and nothing any stage from ``visit_cut`` on writes.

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
   once, reopens every stage from ``visit_cut`` on, and writes ``redo-seed.json``.
   The seed points every path the data files hold into the delivered job's
   folder (or any job's) at the same file in the redo's own (``repoint``,
   2026-12-05: a redo from a saved copy crashed at ``visit_cut`` on page text
   named by the wiped folder). Staging refuses saved work that does not hold
   every file its data files name (``missing``), so the seed never points at
   a file that is not there.
3. A redo not seeded is refused by its first stage, ``list_matter``
   (``listing.UNSEEDED_EXIT``), before it reads anything, so it can never fall
   back to a paid fresh run.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import stat
from pathlib import Path
from typing import Any

from .redo_reuse import PRIOR_DIR

SEED_DIR = "redo-seed"
MARKER = "redo-seed.json"
PRIOR = PRIOR_DIR
FROM_STAGE = "visit_cut"

#: Everything a redo's own directory starts from: what the stages before
#: ``visit_cut`` wrote (page text in ``text``, transcripts in
#: ``extracted.jsonl`` and ``ocr_results.jsonl``), and nothing ``visit_cut``
#: or any later stage writes. A top-level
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
    # per unit: the run's stage marks and form, identity
    "runs/*/state.json",
    "runs/*/form.json",
    "runs/*/identity_*.json",
    # The visit stages' saved paid answers (visit_cut's page labels,
    # visit_check's repairs), each keyed by sha256 of its system prompt, model
    # and request text (``saved_answers``): a redo asking the same request
    # reads it and pays nothing; a changed request misses it and is asked.
    "runs/*/visit_answers",
)
#: The unit folders of ``SEED_ALLOW`` whose files are seeded (one level, no deeper).
SEED_DIRS: tuple[str, ...] = ("visit_answers",)
#: The delivered job's writer output and its own visit records (its saved
#: paid answers excepted, which ``SEED_ALLOW`` names by key). Never
#: seeded, whatever ``SEED_ALLOW`` says: the redo cuts and writes every visit
#: again (``visit_cut``, ``map``), and its render reads only its own
#: ``visits.json`` (``redo.not_once``). The window maps are why: seeded, a
#: resumed map would skip every window already written.
NEVER_SEEDED: tuple[str, ...] = (
    "runs/*/chunk-*",
    "runs/*/map-*",
    "runs/*/visits.json",
    "runs/*/visit-packets",
    "runs/*/visit_holds.json",
    # visit_recut's record is its once-per-unit cap: seeded, the redo's map
    # would never re-cut. Its retired maps match map-* and chunk-* above.
    "runs/*/visit_recut.json",
    "runs/*/visit_check.json",
    "runs/*/visit_check",
    "runs/*/merged_union.md",
    "runs/*/visit_once.json",
    "runs/*/visit_once",
)
#: The keys of ``form.json`` that record the visits form, dropped from the
#: seeded copy: the redo decides its own (``form.visits_decide``: a redo is
#: `visit_first`), never the delivered job's `each_writeup`.
VISITS_KEYS = ("visits", "visits_why", "redo_of")


#: Every decision a person or SMD authored on a delivered job (2026-12-02:
#: a later version keeps everything the delivered one already had). Carrying
#: them into a rebuilt document is not built, so a redo of a job that holds
#: any of them, non-empty, is refused before anything is queued or paid
#: (``redo_refused:decision_present:<file>``, ``present``). The middle column
#: says how each is keyed, for the day carrying is built: ``copy`` by a raw
#: file, document, provider or date the redo shares; ``map`` by the delivered
#: job's exhibit numbers. ``CARRIED`` are copied as they are instead.
DECISIONS: tuple[tuple[str, str, str], ...] = (
    ("drops.json", "map", "SMD's page drops (exhibit and page) and citation edits (by text)"),
    ("drops-*.json", "map", "a joint matter's per-client drops.json"),
    ("identity_release.json", "copy", "documents released or withheld, by document id"),
    ("coverage_decisions.json", "copy", "SMD's account of a file the coverage gate held, by unit and file"),
    ("runs/*/billed_dates_explained.json", "copy", "why a billed date is not in the chronology, by date"),
    ("provider_match.json", "copy", "provider name matches for the billing chart, by name"),
    ("lien_report.json", "copy", "the lien and balance figures, by provider"),
    ("file_observations.json", "copy", "observations about the matter file, by unit"),
)
#: Decisions a redo keeps by copying them as they are into its own directory
#: (2026-12-02). ``identity_release.json`` names documents by their raw
#: document id, or the sha12 of a folded attachment (``foreign_identity``),
#: never by an exhibit number, so the redo withholds the same documents and
#: its Limitations names them as the delivered chronology did.
CARRIED: frozenset[str] = frozenset({"identity_release.json"})
#: Decision files a redo deliberately does not keep, each bound to what the
#: redo replaces (``tests/test_medchron_redo_decisions.py`` holds every file a
#: root decision command writes to this list or to ``DECISIONS``).
NOT_CARRIED: tuple[tuple[str, str], ...] = (
    (
        "runs/*/entry_read/tripwire-release.json",
        "a release of the old document's entry-read tripwire; the redo's document is new",
    ),
    ("runs/*/review.json", "the old document's pre-delivery review and SMD's release of it; the redo is reviewed anew"),
    ("out/*/audit-retired-controls.json", "the old audit's controls, by claim; the redo's audit draws its own"),
    ("allowance-approval.json", "an approved overage of the old job's page allowance; a redo is never charged to it"),
    (
        "runs/*/final-chronology.md",
        "the document itself; a redo writes its own (an update's corrections are refused: never an update)",
    ),
    ("runs/*/entries_scoped_final.md", "a later stage's body; a redo writes its own"),
    (
        "out/*/audit-results.jsonl",
        "the old audit's verdicts; the entry audit reuses answers only by question (redo_reuse)",
    ),
    ("out/*/update-review-settled.json", "an update's settled findings; a redo is never of an update"),
    ("runs/*/update/review_repair.json", "an update's review record; a redo is never of an update"),
    ("runs/*/update/superseded.json", "an update's companion-file record; a redo is never of an update"),
)


def decision(rel: Path) -> tuple[str, str] | None:
    """(pattern, how) of the DECISIONS row ``rel`` is, else None."""
    for pat, how, _why in DECISIONS:
        if fnmatch.fnmatchcase(rel.as_posix(), pat) and rel.as_posix().count("/") == pat.count("/"):
            return pat, how
    return None


def _empty(p: Path) -> bool:
    """``p`` records nothing: zero bytes, or JSON that is null, {} or []."""
    text = p.read_text(encoding="utf-8").strip()
    if not text:
        return True
    try:
        return json.loads(text) in (None, {}, [])
    except ValueError:
        return False


def present(source: Path) -> str | None:
    """The first decision file in ``source`` that records something (or
    cannot be read), as ``redo_refused:decision_present:<file>: ...``, else
    None. A redo does not carry decisions, so it never drops one silently."""
    for p in sorted(Path(source).rglob("*.json")):
        rel = p.relative_to(source)
        if decision(rel) is None or rel.as_posix() in CARRIED:
            continue
        try:
            if _empty(p):
                continue
        except OSError:
            pass
        return (
            f"redo_refused:decision_present:{rel.as_posix()}: the delivered job holds a decision a person "
            "recorded on it, and a redo cannot keep it yet; nothing was queued"
        )
    return None


class SeedMissing(RuntimeError):
    """A redo whose saved work was not seeded: nothing may run."""


def allowed(rel: Path) -> bool:
    """``rel`` (relative to a job's ``data/<slug>/``) is seeded."""
    parts = rel.parts
    if not parts:
        return False
    if _never_seeded(rel):
        return False
    if decision(rel) is not None:
        return rel.as_posix() in CARRIED  # any other one refuses the redo (``present``)
    if parts[0] == "runs":
        # A unit's own files, and the files directly in a folder ``SEED_DIRS`` names.
        if not (len(parts) == 3 or (len(parts) == 4 and parts[2] in SEED_DIRS)):
            return False
        return any(p.startswith("runs/*/") and fnmatch.fnmatchcase(parts[2], p[len("runs/*/") :]) for p in SEED_ALLOW)
    return any("/" not in p and fnmatch.fnmatchcase(parts[0], p) for p in SEED_ALLOW)


def _never_seeded(rel: Path) -> bool:
    """``rel`` is the delivered job's writer output or visit record, or under one (``NEVER_SEEDED``)."""
    p = rel.as_posix().split("/")
    return len(p) >= 3 and p[0] == "runs" and any(fnmatch.fnmatchcase(f"runs/*/{p[2]}", n) for n in NEVER_SEEDED)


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
    why = present(source) or missing_refusal(source)
    if why is not None:
        raise SeedMissing(why)
    seeded = _copy(source, dest / "seed", lambda rel: allowed(rel) and _unit_of(rel) in (None, *units))
    kept = _copy(source, dest / "prior", _prior_wanted, read_only=True)
    return {"files": seeded, "prior_files": kept, "units": list(units)}


def foreign(value: Any, slug: str) -> str | None:
    """The path under ``data/<slug>/`` that ``value`` names, when it is an
    absolute path into a job's data folder (2026-12-05: the delivered job's
    data files name its page text, raw files and attachments by absolute paths
    into its own folder, which the 72-hour wipe removes), else None."""
    if not isinstance(value, str) or not value.startswith("/"):
        return None
    m = re.match(rf"^/.*?/data/{re.escape(slug)}/(.+)$", value)
    return m.group(1) if m else None


def _strings(o: Any, fn: Any) -> Any:
    """``o`` with every string ``s`` replaced by ``fn(s)``."""
    if isinstance(o, dict):
        return {k: _strings(v, fn) for k, v in o.items()}
    if isinstance(o, list):
        return [_strings(v, fn) for v in o]
    return fn(o) if isinstance(o, str) else o


def _records(p: Path) -> list[Any]:
    """The JSON value of a ``.json`` file, or each line's of a ``.jsonl`` one (unreadable lines left out)."""
    text = p.read_text(encoding="utf-8", errors="replace")
    if p.suffix == ".json":
        try:
            return [json.loads(text)]
        except ValueError:
            return []
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _data_files(root: Path) -> list[Path]:
    """The seeded JSON and JSONL files under ``root`` (a delivered job's data folder or a staged seed)."""
    return [
        p for p in sorted(Path(root).rglob("*"))
        if p.is_file() and p.suffix in (".json", ".jsonl") and allowed(p.relative_to(root))
    ]  # fmt: skip


def missing(source: Path) -> list[str]:
    """The files the saved work's data files name (``foreign``) that it does not hold, sorted."""
    source, gone = Path(source), set()

    def note(s: str) -> str:
        rel = foreign(s, source.name)
        if rel is not None and not (source / rel).exists():
            gone.add(rel)
        return s

    for p in _data_files(source):
        for rec in _records(p):
            _strings(rec, note)
    return sorted(gone)


def missing_refusal(source: Path) -> str | None:
    """Why the saved work cannot be seeded (``missing``), or None."""
    gone = missing(source)
    if not gone:
        return None
    return (
        f"the saved work is missing {len(gone)} file{'s' if len(gone) != 1 else ''} ({', '.join(gone[:3])}) "
        "that its data files name; nothing was staged or queued"
    )


def repoint(slug_dir: Path) -> int:
    """Point every path its data files hold into another job's ``data/<slug>/``
    (``foreign``) at the same file under ``slug_dir``, rewriting only the files
    that change. The number of files rewritten."""
    slug_dir, n = Path(slug_dir), 0
    own = f"{slug_dir}/"

    def move(s: str) -> str:
        rel = foreign(s, slug_dir.name)
        return s if rel is None or s.startswith(own) else str(slug_dir / rel)

    for p in _data_files(slug_dir):
        recs = _records(p)
        new = [_strings(r, move) for r in recs]
        if new == recs:
            continue
        if p.suffix == ".json":
            p.write_text(json.dumps(new[0], indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in new), encoding="utf-8")
        n += 1
    return n


def local(source: Path, value: str) -> Path:
    """The file ``value`` names, read from ``source`` (a saved copy of a job's data folder) when it names one under
    some job's ``data/<slug>/`` (``foreign``), as the seed will point it."""
    rel = foreign(value, Path(source).name)
    return Path(source) / rel if rel is not None else Path(value)


def _unit_of(rel: Path) -> str | None:
    return rel.parts[1] if rel.parts and rel.parts[0] == "runs" and len(rel.parts) > 1 else None


def seed(staged: Path, slug_dir: Path, units: list[str], reopen: list[str]) -> bool:
    """Copy the staged work into the redo's ``slug_dir`` and its side copy
    beside it once, and reopen ``reopen`` (every stage from ``visit_cut`` on) in
    each unit's state. True when seeded now, False when it already was (a
    resume keeps its own state)."""
    from .state import RunState, state_path

    if (slug_dir / MARKER).is_file():
        return False
    if not (Path(staged) / "seed").is_dir():
        raise SeedMissing(f"no staged work at {staged}; nothing was read")
    shutil.copytree(Path(staged) / "seed", slug_dir, dirs_exist_ok=True)
    repoint(slug_dir)  # the delivered job's paths name its own folder, which a wipe removes
    prior = slug_dir.parent / PRIOR
    if prior.exists():
        _writable(prior)
        shutil.rmtree(prior)
    if (Path(staged) / "prior").is_dir():
        shutil.copytree(Path(staged) / "prior", prior)
    for u in units:
        _drop_visits_form(slug_dir / "runs" / u / "form.json")
        st = RunState.load_or_new(state_path(slug_dir.parent, slug_dir.name, u), slug=slug_dir.name, unit=u)
        st.outcome = st.outcome_reason = st.expected_finish = None
        for rec in st.stages.values():
            rec.dollars_after = None  # the old job's spend is not this job's
        st.invalidate(list(reopen))
    (slug_dir / MARKER).write_text(json.dumps({"from": FROM_STAGE, "units": list(units)}), encoding="utf-8")
    _writable(Path(staged))
    shutil.rmtree(staged, ignore_errors=True)
    return True


def _drop_visits_form(p: Path) -> None:
    """The seeded ``form.json`` less ``VISITS_KEYS``; the admin-pages form,
    which a redo keeps, stays as recorded."""
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(rec, dict) and any(k in rec for k in VISITS_KEYS):
        p.write_text(json.dumps({k: v for k, v in rec.items() if k not in VISITS_KEYS}, indent=1) + "\n", "utf-8")


def discard(staged: Path) -> None:
    """Remove a staged copy, read-only side copy and all (every exit that did
    not seed it: ``redo_form.main``, the lane's ending, retention)."""
    if Path(staged).exists():
        _writable(Path(staged))
        shutil.rmtree(staged, ignore_errors=True)


def _writable(root: Path) -> None:
    """Let a read-only side copy be removed (its files, not its directories, are read-only)."""
    for p in root.rglob("*"):
        if p.is_file():
            os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)


__all__ = [
    "CARRIED",
    "DECISIONS",
    "FROM_STAGE",
    "NOT_CARRIED",
    "MARKER",
    "NEVER_SEEDED",
    "PRIOR",
    "SEED_ALLOW",
    "SEED_DIR",
    "SeedMissing",
    "allowed",
    "discard",
    "foreign",
    "local",
    "missing",
    "missing_refusal",
    "repoint",
    "decision",
    "present",
    "seed",
    "stage",
    "staging",
    "VISITS_KEYS",
]
