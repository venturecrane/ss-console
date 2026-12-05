"""The administrative-pages form one unit's chronology is written in, recorded once
per job (``runs/<unit>/form.json``) and read by every stage that carries the
depth rule, so a job resumed across a release, or across a change of the
firm's setting, finishes in the form it began in.

WHY (2026-12-02). ``chronology.admin_pages`` decides whether an entry
states what administrative pages record (``prompts/admin-pages-left-out.md``). Read from the
firm config at each stage, a job whose maps were written in one form would
have its repair, condense and entry read run in the other once the setting
changed mid-job, and the reviewers would add back what the writer left out.

Decided at the first map start (``begin``):

* a form already recorded is kept;
* an UPDATE takes the form of the chronology it goes into, from the delivered
  ledger row (``job.delivered_forms``, stamped by the broker), absent meaning
  `include`: delivered entries stay byte-identical and new ones match them;
* a unit whose map had begun before this record existed is `include` (every
  map before 2026-12-02 was written to the include rule);
* otherwise the firm's setting (``config.admin_pages``).

``read`` is the recorded form, absent meaning `include` (a job that never
reached a map start under this code wrote nothing in the other form).

VISITS (2026-12-03, plan chron-visit-first). The same record carries
``visits: visit_first | each_writeup``: whether the writer reads each visit
cut out of the pages (``visit_cut``) or each window of pages as it comes
(``chronology.visits``). Decided at the first ``visit_cut`` start
(``visits_form``):

* a value already recorded is kept; the retired recompose's `once`
  (``visit_once``, removed 2026-12-03) is never kept: its map was written a
  window at a time, so the unit finishes `each_writeup`, and a redo that
  recorded it is refused (``redo_resubmit``) to be submitted again;
* a REDO (``job.redo_of``) is `visit_first`: the redo exists to state each
  visit once, and it is seeded from before ``visit_cut`` (``redo_seed``);
* an UPDATE is `each_writeup`: delivered entries stay byte-identical (the
  update lane runs neither visit stage);
* a unit whose ``map`` is already done (a job resumed across the release that
  added the form) is `each_writeup`, and the visit stages change nothing;
* otherwise the firm's setting (``config.visits_setting``), absent
  `each_writeup`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import (
    ADMIN_PAGES_FORMS,
    ADMIN_INCLUDE,
    VISITS_EACH,
    VISITS_FIRST,
    VISITS_FORMS,
    VISITS_ONCE,
    VISIT_WRITERS,
    WRITER_FACTS,
    WRITER_PROSE,
    visits_setting,
)
from .state import state_path

FORM = "form.json"


def path(slug_dir: Path, unit: str) -> Path:
    return Path(slug_dir) / "runs" / unit / FORM


def read(slug_dir: Path, unit: str) -> str:
    """The form recorded for `unit`, or `include` when none is (or it is unreadable)."""
    p = path(slug_dir, unit)
    try:
        rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except (OSError, ValueError):
        rec = {}
    form = rec.get("admin_pages") if isinstance(rec, dict) else None
    return str(form) if form in ADMIN_PAGES_FORMS else ADMIN_INCLUDE


def _began(run_dir: Path) -> bool:
    """A map was written before a form was recorded (so in the include form).
    Only a map counts: chunk files are the window's input, written by every
    path (a replay copies a saved run's in first) before any map exists, and
    say nothing about the form (CI on PR 4314: the pooled replay recorded
    `include` where the serial run recorded the firm's setting)."""
    return run_dir.is_dir() and any(p.name.startswith("map-") and ".md" in p.name for p in run_dir.iterdir())


def decide(slug_dir: Path, unit: str, cfg: Any, job: Any) -> tuple[str, str]:
    """(form, why) for a unit with no recorded form."""
    run_dir = Path(slug_dir) / "runs" / unit
    if (run_dir / "update" / "update_plan.json").is_file() or getattr(job, "update", None) is not None:
        forms = getattr(job, "delivered_forms", None) or {}
        form = forms.get(unit, ADMIN_INCLUDE)
        return (form if form in ADMIN_PAGES_FORMS else ADMIN_INCLUDE), "the delivered chronology's form"
    if _began(run_dir):
        return ADMIN_INCLUDE, "the map began before the form was recorded"
    return cfg.admin_pages, "the firm's setting at the first map start"


def begin(slug_dir: Path, unit: str, cfg: Any, job: Any) -> str:
    """The unit's form: the recorded one, else decided (``decide``) and recorded."""
    p = path(slug_dir, unit)
    if p.is_file():
        return read(slug_dir, unit)
    form, why = decide(slug_dir, unit, cfg, job)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"admin_pages": form, "why": why}, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)
    return form


def of(sr: Any) -> str:
    """The form recorded for this stage run's unit (``read``)."""
    return read(sr.slug_dir, sr.unit.unit)


def _record(slug_dir: Path, unit: str) -> dict[str, Any]:
    p = path(slug_dir, unit)
    try:
        rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except (OSError, ValueError):
        rec = {}
    return rec if isinstance(rec, dict) else {}


def visits_read(slug_dir: Path, unit: str) -> str | None:
    """The visits form recorded for `unit`, or None when none is (the
    retired `once` is not a form: ``visits_form`` replaces it)."""
    v = _record(slug_dir, unit).get("visits")
    return str(v) if v in VISITS_FORMS else None


def _map_done(slug_dir: Path, unit: str) -> bool:
    p = state_path(Path(slug_dir).parent, Path(slug_dir).name, unit)
    try:
        rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except (OSError, ValueError):
        return False
    stage = ((rec.get("stages") or {}) if isinstance(rec, dict) else {}).get("map") or {}
    return isinstance(stage, dict) and stage.get("status") == "done"


def visits_decide(slug_dir: Path, unit: str, cfg: Any, job: Any) -> tuple[str, str]:
    """(visits form, why) for a unit with none recorded."""
    if getattr(job, "redo_of", None):
        return VISITS_FIRST, "a redo states each visit once"
    if getattr(job, "update", None) is not None:
        return VISITS_EACH, "an update keeps the delivered chronology's windows"
    if _map_done(slug_dir, unit):
        return VISITS_EACH, "map was done before the visits form was recorded"
    return visits_setting(getattr(cfg, "visits", None)), "the firm's setting at the first visit_cut start"


def redo_resubmit(slug_dir: Path, unit: str, job: Any) -> str | None:
    """Why this redo's unit cannot go on in this release, else None: it
    recorded the retired `once`, or its map was seeded done (a redo staged
    before 2026-12-03 began at the merge, its windows already written). It is
    refused at ``visit_cut``, $0, and submitted again."""
    if not getattr(job, "redo_of", None) or visits_read(slug_dir, unit) is not None:
        return None
    if _record(Path(slug_dir), unit).get("visits") == VISITS_ONCE:
        return "the redo began in the retired visit_once form"
    if _map_done(slug_dir, unit):
        return "the redo was seeded with its windows already written (staged before visit_cut existed)"
    return None


def visits_form(sr: Any) -> str:
    """This stage run's unit's visits form: the recorded one, else decided
    (``visits_decide``) and recorded beside the admin-pages form. A recorded
    `once` is replaced by `each_writeup` (``redo_resubmit`` stops a redo first)."""
    slug_dir, unit = Path(sr.slug_dir), sr.unit.unit
    if (kept := visits_read(slug_dir, unit)) is not None:
        return kept
    if _record(slug_dir, unit).get("visits") == VISITS_ONCE:
        return visits_set(slug_dir, unit, VISITS_EACH, "recorded `once` before visit_cut existed; map was per window")
    form, why = visits_decide(slug_dir, unit, sr.cfg, getattr(sr, "job", None))
    return visits_set(slug_dir, unit, form, why)


def visits_set(slug_dir: Path, unit: str, form: str, why: str) -> str:
    """Record `form` (with `why`) as the unit's visits form, replacing any recorded one."""
    if form not in VISITS_FORMS:
        raise ValueError(f"unknown visits form {form!r}")
    rec = _record(Path(slug_dir), unit)
    rec.update({"visits": form, "visits_why": why})
    _write(Path(slug_dir), unit, rec)
    return form


def _write(slug_dir: Path, unit: str, rec: dict[str, Any]) -> None:
    p = path(Path(slug_dir), unit)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)


def visit_writer(sr: Any) -> str:
    """The unit's visit-first writer (``chronology.visit_writer``): the recorded
    one, else decided and recorded at its first map. A unit whose visit packets
    already have maps began with the prose writer and keeps it."""
    slug_dir, unit = Path(sr.slug_dir), sr.unit.unit
    rec = _record(slug_dir, unit)
    if rec.get("visit_writer") in VISIT_WRITERS:
        return str(rec["visit_writer"])
    run_dir = slug_dir / "runs" / unit
    began = any(run_dir.glob("map-*.md")) and not (run_dir / "visit_facts").is_dir()
    rec["visit_writer"] = WRITER_PROSE if began else str(getattr(sr.cfg, "visit_writer", WRITER_FACTS))
    _write(slug_dir, unit, rec)
    return str(rec["visit_writer"])
