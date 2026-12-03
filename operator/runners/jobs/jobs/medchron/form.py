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

VISITS (2026-12-02). The same record carries ``visits: once | each_writeup``,
how a visit written up by several windows reads (``chronology.visits``,
``stages/visit_once``). Decided at the first ``visit_once`` start
(``visits_form``):

* a value already recorded is kept;
* a REDO (``job.redo_of``) is `once`: the redo exists to state each visit once;
* a unit whose ``group`` is already done (a job resumed across the release
  that added the stage) is `each_writeup`, and the stage changes nothing;
* otherwise the firm's setting (``config.visits``), absent `each_writeup`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import ADMIN_PAGES_FORMS, ADMIN_INCLUDE, VISITS_EACH, VISITS_FORMS, VISITS_ONCE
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
    """The visits form recorded for `unit`, or None when none is."""
    v = _record(slug_dir, unit).get("visits")
    return str(v) if v in VISITS_FORMS else None


def _group_done(slug_dir: Path, unit: str) -> bool:
    p = state_path(Path(slug_dir).parent, Path(slug_dir).name, unit)
    try:
        rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except (OSError, ValueError):
        return False
    stage = ((rec.get("stages") or {}) if isinstance(rec, dict) else {}).get("group") or {}
    return isinstance(stage, dict) and stage.get("status") == "done"


def visits_decide(slug_dir: Path, unit: str, cfg: Any, job: Any) -> tuple[str, str]:
    """(visits form, why) for a unit with none recorded."""
    if getattr(job, "redo_of", None):
        return VISITS_ONCE, "a redo states each visit once"
    if _group_done(slug_dir, unit):
        return VISITS_EACH, "group was done before the visits form was recorded"
    form = getattr(cfg, "visits", None) or VISITS_EACH
    return (form if form in VISITS_FORMS else VISITS_EACH), "the firm's setting at the first visit_once start"


def visits_form(sr: Any) -> str:
    """This stage run's unit's visits form: the recorded one, else decided
    (``visits_decide``) and recorded beside the admin-pages form."""
    slug_dir, unit = Path(sr.slug_dir), sr.unit.unit
    if (kept := visits_read(slug_dir, unit)) is not None:
        return kept
    job = getattr(sr, "job", None)
    form, why = visits_decide(slug_dir, unit, sr.cfg, job)
    redo_of = getattr(job, "redo_of", None)
    if redo_of:
        _mark_redo(slug_dir, unit, str(redo_of))
    return visits_set(slug_dir, unit, form, why)


def _mark_redo(slug_dir: Path, unit: str, redo_of: str) -> None:
    """Record that `unit` belongs to a redo (``redo_marked``)."""
    rec = _record(slug_dir, unit)
    rec["redo_of"] = redo_of
    _write(slug_dir, unit, rec)


def redo_marked(slug_dir: Path, unit: str) -> bool:
    """`unit` belongs to a redo: ``visit_once release`` refuses it."""
    return bool(_record(Path(slug_dir), unit).get("redo_of"))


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
