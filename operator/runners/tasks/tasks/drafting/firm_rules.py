"""The firm's installed layout rules, laid over its layout at task start.

WHY (2026-11-05). An attorney's layout rule ("two blank lines before the court
name") was installed to the seat's spec store and nothing that renders the
firm's documents read it: the layout came from ``drafting-firm.yaml`` alone,
which only an SMD release changes. The seat's spec applier now compiles the
clauses of a rule whose words map to ``layout_keys.LAYOUT_KEYS`` into
``classes/work_product/layout.json`` (``shared/layout_rules.py`` in the
overlay); this module reads that file through ``layout_store``, the reader the
install letter uses, and puts each clause into effect:

* every class: the values laid over ``format.layout.<class>`` before anything
  renders, so the render and ``format_check`` read the same values;
* a class made in the firm's own Word file (``brief_base``): the rendered file
  is edited in place with revise's layout editor (``revise/inplace.py``), and
  the edit is proven against the leaves each key names (``xmlproof``), so the
  base's every other part is as rendered. A key the base owns (``BASE_OWNS``:
  the chart's look) has no in-place applier there, and is recorded unapplied;
* a "more space" clause (``relative``, revise's ``params.relative``): the
  effective value plus one step, capped by the key's range. Resolved once per
  rule and pinned on the volume, because the firm's layout moves under it (an
  SMD release, an adopted base) and it must not grow; the note with the document
  states the value. A later layout already past the pin wins;
* a class on one line pitch (a base, or pleading paper): ``line_spacing`` moves
  paragraphs off the pitch and the format check refuses the whole document, so
  double spacing becomes the pitch keys and anything else is refused here.

BEFORE ANY PAID DRAFT every value is tried: a synthetic brief is laid out with
and without the rules on this task's own base and paper and read by the real
format check (:func:`probe_new_fails`), and a value that adds a finding is
refused, recorded, stated in the note and paged. A task never pays to discover a
rule cannot be laid.

Each rule a task applies, or could not, is one ``RULE_READ`` row in the task's
``rule-reads.jsonl``: the task's own ledger, beside its usage ledger. The rules
are read ONCE per task and frozen in its state, so a resumed task renders and
checks by the rules it started with. An UNUSABLE store is not an answer and is
never frozen: it writes a ``RULE_STORE_UNUSABLE`` row, logs, the daemon pages
(``alert_unusable``), and a resume after the repair reads the rules.
"""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any


from .. import seat_layout
from ..firmbase.base import package
from . import layout_store
from .layout_keys import LAYOUT_KEYS, layout_problems as _layout_problems


ENV_DIR = "TASKS_SPEC_DIR"
#: The spec applier's install dir (``core/caretaker/firm_files_loop.py``).
DEFAULT_DIR = seat_layout.SPECS
LEDGER = "rule-reads.jsonl"
#: Where a resolved "more space" stays on the seat's volume (entrypoint-drafting.sh).
PINS_ENV = "TASKS_DRAFTING_RULE_PINS"
#: The two proof alerts that put a rule fault on SMD's desk (``proof/gate.py``).
UNUSABLE_CODE = "rule_store_unusable"
REFUSED_CODE = "rule_value_refused"
#: The pitch "double spaced" means when the firm authored no pleading paper.
DEFAULT_PITCH_PT = 24.0

_LABELS = {
    "front_attorney_gap_lines": "blank lines before the attorney line",
    "front_court_gap_lines": "blank lines before the court's name",
    "front_caption_gap_lines": "blank lines before the caption",
    "signature_gap_lines": "blank lines above the date in the signature block",
    "table_font_pt": "chart font size in points",
}
_SPACING_KEYS = ("line_spacing", "heading_line_spacing")


def _problems(key: str, value: Any) -> list[str]:
    return _layout_problems({key: value})


def _spec_dir(spec_dir: str | Path | None = None) -> Path:
    return Path(spec_dir or os.environ.get(ENV_DIR) or DEFAULT_DIR)


def _label(key: str) -> str:
    return _LABELS.get(key, key.replace("_", " "))


def _pitch_keys(key: str, pitch: float) -> dict[str, float]:
    if key == "line_spacing":
        return {"line_spacing_pt": pitch}
    return {"heading_line_spacing_pt": pitch, "heading_space_before_pt": 0.0, "heading_space_after_pt": 0.0}


def _absolute(
    rule_id: str, key: str, value: Any, on_base: bool, one_pitch: bool, pitch: float
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``(values to lay, rows)`` for one absolute value on this class."""
    from .brief_base import BASE_OWNS

    row: dict[str, Any] = {"rule_id": rule_id, "key": key, "value": value, "applied": True}
    if key in _SPACING_KEYS and one_pitch:
        if value != 2.0:
            row.update(applied=False, refused=True, reason="this document holds to one line pitch")
            return {}, [row]
        mapped = _pitch_keys(key, pitch)
        return mapped, [{"rule_id": rule_id, "key": k, "value": v, "applied": True} for k, v in mapped.items()]
    if on_base and key in BASE_OWNS:
        row.update(applied=False, reason="the firm's own Word file sets this; no in-place applier")
        return {}, [row]
    return {key: value}, [row]


def _relative(
    rule_id: str,
    cls: str,
    key: str,
    step: int,
    clause: dict[str, Any],
    on_base: bool,
    current: Any,
    pins: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(values to lay, row)`` for one "more" ask: once, from its pinned baseline."""
    from .brief_base import BASE_OWNS

    row: dict[str, Any] = {"rule_id": rule_id, "key": key, "relative": step, "applied": False}
    if clause.get("carried"):
        row["reason"] = "given by hand before relative rules compiled; already in the firm's layout"
        return {}, row
    if on_base and key in BASE_OWNS:
        row["reason"] = "the firm's own Word file sets this; no in-place applier"
        return {}, row
    have = float(current or 0)
    pin_key = f"{rule_id}:{cls}:{key}"
    pin = pins.get(pin_key)
    if isinstance(pin, dict):
        baseline, value = pin.get("baseline"), pin.get("value")
    else:
        hi = LAYOUT_KEYS[key][2]
        baseline, value = current or 0, min(have + step, float(hi))
        if LAYOUT_KEYS[key][0] is int:
            baseline, value = int(have), int(value)
    row.update(baseline=baseline, value=value)
    if float(value or 0) <= have:
        why = "at the limit of what this setting allows" if not pin else "the firm's layout already goes past it"
        row["reason"] = why
        return {}, row
    if _layout_problems({key: value}):
        row.update(refused=True, reason="the resolved value is out of range")
        return {}, row
    pins.setdefault(pin_key, {"baseline": baseline, "value": value, "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    row["applied"] = True
    return {key: value}, row


def _notes(rows: list[dict[str, Any]]) -> list[str]:
    """What the note with the document says about the rules: the value a "more"
    ask resolved to, and any rule that could not be laid."""
    out = []
    for r in rows:
        if r.get("relative") and r["applied"]:
            out.append(
                f"Your layout rule {r['rule_id']} asked for more {_label(r['key'])}: "
                f"we used {r['value']:g}, up from {r['baseline']:g}. If you want more, say so."
            )
        elif r.get("refused"):
            out.append(
                f"Your layout rule {r['rule_id']}: we could not apply the {_label(r['key'])} to this "
                "document, because the firm's format check would refuse it. SMD has been told."
            )
    return out


def for_class(
    rules: list[dict[str, Any]],
    cls: str,
    on_base: bool,
    *,
    paper: str = "plain",
    pitch: float | None = None,
    effective: dict[str, Any] | None = None,
    pins: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    """``(layout, rows, notes)``: the values this class takes, later rules winning,
    one row per (rule, key) saying whether it was applied, and what the note says.
    ``effective``: the firm's layout for this class, which a relative ask steps
    from. ``pins``: the resolved relative asks, updated in place."""
    layout: dict[str, Any] = {}
    rows: list[dict[str, Any]] = []
    one_pitch = on_base or paper == "pleading"
    effective, pins = dict(effective or {}), pins if pins is not None else {}
    for r in rules:
        if r["doc_classes"] and cls not in r["doc_classes"]:
            continue
        for clause in r["compiled"]:
            for key, value in clause["layout"].items():
                got, made = _absolute(r["rule_id"], key, value, on_base, one_pitch, pitch or DEFAULT_PITCH_PT)
                layout.update(got)
                rows += made
            for key, step in clause["relative"].items():
                current = layout.get(key, effective.get(key))
                got, row = _relative(r["rule_id"], cls, key, step, clause, on_base, current, pins)
                layout.update(got)
                rows.append(row)
    return layout, rows, _notes(rows)


# ---- the probe: a value the check would refuse never reaches a paid draft ---------------
#: A fictional brief, whole enough for a base's slots and the renderer. Its words
#: are never delivered: the probe's file lives and dies in a temp dir.
PROBE_MD = (
    "Alpha Example, Esq.\nExample Firm, LLP\nOne Example Road\nExampleville, California\n"
    "Telephone: (000) 000-0000\n\n"
    "Attorneys for Plaintiff\nGAMMA EXAMPLE\n\n"
    "**SUPERIOR COURT OF THE STATE OF CALIFORNIA**\n\n**COUNTY OF EXAMPLE**\n\n"
    "| | |\n| --- | --- |\n"
    "| GAMMA EXAMPLE, | Case No. CV-0001 |\n"
    "| Plaintiff, | |\n"
    "| v. | **PLAINTIFF'S MEDIATION BRIEF** |\n"
    "| DELTA EXAMPLE, | Mediator: Epsilon Example |\n"
    "| Defendant. | Mediation Date: 1/2/27 |\n"
    "| | Time: 9:00 am |\n"
    "| | Trial Date: 3/4/27 |\n\n"
    "# I. INTRODUCTION\n\nA first paragraph of the example.\n\nA second paragraph of the example.\n\n"
    "| Category | Billed | Howell Amount |\n| --- | --- | --- |\n| Past | $4.00 | $3.00 |\n"
    "| TOTAL | $4.00 | $3.00 |\n\n"
    "| Provider | Dates | Billed | Howell | Status |\n| --- | --- | --- | --- | --- |\n"
    "| Clinic | 1/1/26 | $4.00 | $3.00 | Paid |\n| TOTAL | | $4.00 | $3.00 | |\n\n"
    "# II. CONCLUSION\n\nThe end of the example.\n\n"
    "Dated: __________\n\n**EXAMPLE FIRM, LLP**\n\nBy: ______________________________\n"
    "Alpha Example, Esq.\nAttorneys for Plaintiff\nGAMMA EXAMPLE\n"
)


def _probe_fails(
    where: Path, name: str, cls: str, fmt: dict[str, Any], paper: str, held: Any, layout: dict[str, Any]
) -> list[str]:
    from . import base_lay, format_check

    tried = copy.deepcopy(fmt)
    tried.setdefault("layout", {}).setdefault(cls, {}).update(layout)
    path, _report, _laid, checked = base_lay.lay_out(PROBE_MD, where / name, cls, tried, paper, held, layout)
    return list(format_check.check(path, cls, checked, "", None, paper).fails)


def _shape(finding: str) -> str:
    return re.sub(r"\d+", "#", finding)


def probe_new_fails(
    where: Path, cls: str, fmt: dict[str, Any], paper: str, held: Any, layout: dict[str, Any]
) -> list[str]:
    """The format-check findings ``layout`` adds on this task's own base and paper.
    Compared with the same brief unruled, so a class's content checks, which a
    fictional brief cannot satisfy, say nothing about the rule. Raises when the
    brief cannot be laid out at all: the caller treats that as unproven."""
    with tempfile.TemporaryDirectory(dir=where) as tmp:
        plain = {_shape(f) for f in _probe_fails(Path(tmp), "plain.docx", cls, fmt, paper, held, {})}
        ruled = _probe_fails(Path(tmp), "ruled.docx", cls, fmt, paper, held, layout)
    return [f for f in ruled if _shape(f) not in plain]


def _pitch(fmt: dict[str, Any]) -> float:
    from . import pleading

    spec = pleading.spec_for(fmt)
    return float(spec.pitch_pt) if spec is not None else DEFAULT_PITCH_PT


# ---- the daemon's half: the child cannot page, so root reads and pages ------------------
def alert_unusable(d: Any, task_id: str) -> None:
    """Before the child runs: a present-but-unusable store goes on SMD's desk."""
    from ..proof import watch

    store = layout_store.read(_spec_dir(), _problems)
    if store.status == layout_store.UNUSABLE:
        watch.alert(d, task_id, UNUSABLE_CODE, store.reason)


def alert_refused(d: Any, task_id: str) -> None:
    """After the child runs: a value the task refused, by rule and key, ids only."""
    from ..proof import watch

    try:
        lines = (d.task_dir(task_id) / "data" / LEDGER).read_text("utf-8").splitlines()
    except (OSError, ValueError):
        return
    refused = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("refused"):
            refused.append(f"{row.get('rule_id')}:{row.get('key')}")
    if refused:
        watch.alert(d, task_id, REFUSED_CODE, ",".join(refused))


def onto_base(path: Path, layout: dict[str, Any]) -> list[str]:
    """Edit the base-rendered file at ``path`` to ``layout`` in place; the
    problems if the edit touched more than its keys name (nothing is written
    then), else ``[]``."""
    if not layout:
        return []
    from .revise import inplace, xmlproof

    rendered = path.read_bytes()
    ed = inplace.open_filed(path)
    before = inplace.snapshot(ed)
    inplace.edit_layout(ed, layout)
    # Every part but the document as rendered, byte for byte: python-docx's own
    # save rewrites the package's parts, which the proof would rightly refuse.
    out = package(rendered, ed.doc.element)
    problems = xmlproof.prove_body(ed, before, rendered, out)
    problems += [f"{name} changed, and no rule names it" for name in xmlproof.parts_differ(rendered, out)]
    if not problems:
        part = path.with_name(f".{path.name}.rules.tmp")
        part.write_bytes(out)
        part.replace(path)
    return problems
