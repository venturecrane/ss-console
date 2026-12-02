"""Whether a hand-filed discovery response answers what its served set asks
(``deliver_by_smd`` and ``served_deliver.plan_set`` call ``check_answers``).

WHY (2026-12-02). A hand-filed response went out one response short of what
the served set asked. When the job froze a served plan, each draft in the
record names the served set it answers (``unit``) and the local copy filed
(``path``, whose sha256 must be the read-back one), and the numbers the set
asks must be the numbers the document answers (``asked.problems``); otherwise
nothing is written and the refusal lists the numbers only. Body and table text
are both read. A seat that cannot load the check refuses every filing (it
ships in the same release). A draft marked ``"none"`` says why
(``NONE_REASONS``) and is recorded with that reason. Every served set of a
whole job is filed or named in ``not_filed`` with a reason. What was not
checked is stored in the record (``answers_checked`` false and reason codes)
and printed as one ANSWERS line on every run. A form interrogatory set whose
checked boxes are not on record is refused unless SMD gives
``--unchecked-reason``, which the record keeps.
"""

from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path
from typing import Any

from ..hand_delivery import Refused
from . import served


#: A record ``unit`` for a draft that answers no served set (an index of exhibits).
NO_SET = "none"
#: Why a draft answers no served set (the record's ``none_reason``); ``other``
#: also carries ``none_note``, a sentence for SMD that is printed and never stored.
NONE_REASONS = ("index", "cover_letter", "other")
#: A form interrogatory set: its asked numbers are the boxes checked on the form.
FORM_SET = "form_interrogatories"
#: Why SMD filed nothing for a request (``not_filed`` on a set, the
#: ``--no-hand-filing`` act on a job): a closed list, stored as given.
NO_FILING_REASONS = ("withdrawn", "answered_by_email", "redone_by_operator")
#: Why a filing's answers were not checked, as stored in the record (codes only).
NO_PLAN, ASKED_UNKNOWN, NONE_OTHER = "no_served_plan", "asked_numbers_unknown", "answers_no_set_other"


def _asked() -> Any:
    """The asked-against-answered check (``asked.py``). It ships in the same
    release as this tool, so a seat without it refuses every filing."""
    try:
        return importlib.import_module("jobs.drafting.asked")
    except ImportError as exc:
        raise Refused(
            "the served-set answer check (jobs.drafting.asked) cannot be loaded on this seat; nothing was written"
        ) from exc


def _served_review(job_dir: Path) -> dict[str, dict[str, Any]]:
    """What ``served_review`` counts against, from the job's frozen served plan;
    empty when the job froze none (no plan, nothing to count against)."""
    data = Path(job_dir) / "data"
    try:
        plan = json.loads((data / "state.json").read_text(encoding="utf-8")).get("units") or []
    except (OSError, ValueError, AttributeError):
        return {}
    if not served.has_plan(plan) or not (data / served.PLAN).is_file():
        return {}
    return served.review_map(served.frozen(data, Path(job_dir)), plan)


def _docx_text(path: Path) -> str:
    """Every paragraph of the document, body and table cells alike, in order read."""
    import docx

    doc = docx.Document(str(path))
    cells = [p.text for t in doc.tables for row in t.rows for c in row.cells for p in c.paragraphs]
    return "\n".join([*(p.text for p in doc.paragraphs), *cells])


def _verdict(codes: list[str], lines: list[str], unchecked_reason: str | None) -> dict[str, Any]:
    """What the record stores (``answers_checked``, the reason codes, SMD's
    reason for filing unchecked) and the lines SMD reads (``why``, printed only)."""
    out: dict[str, Any] = {"answers_checked": not codes, "unchecked": sorted(set(codes)), "why": lines}
    if codes and unchecked_reason:
        out["unchecked_reason"] = unchecked_reason
    return out


def _no_set(name: str, f: dict[str, Any], codes: list[str], lines: list[str], no_set: dict[str, str]) -> None:
    """A draft that answers no served set must say why, from ``NONE_REASONS``;
    it is then recorded with that reason (``no_set`` in the record)."""
    why = str(f.get("none_reason") or "")
    if why not in NONE_REASONS:
        raise Refused(f"record.files {name}: unit {NO_SET!r} needs none_reason, one of {list(NONE_REASONS)}")
    no_set[name] = why
    if why == "other":
        note = str(f.get("none_note") or "").strip()
        if not note:
            raise Refused(f"record.files {name}: none_reason 'other' needs none_note saying what the draft is")
        codes.append(NONE_OTHER)
        lines.append(f"{name}: not checked, it answers no served set ({note[:200]})")
        return
    lines.append(f"{name}: answers no served set ({why})")


def _not_filed(rec: dict[str, Any], review: dict[str, Any], named: set[str]) -> dict[str, str]:
    """Every served set of the job is answered by a draft in the record, or
    named in ``not_filed`` with a reason from ``NO_FILING_REASONS``; a set left
    out of both is refused, so a filing can never drop a set silently."""
    skipped: dict[str, str] = {}
    for item in rec.get("not_filed") or []:
        unit = str(item.get("unit") or "") if isinstance(item, dict) else ""
        why = str(item.get("reason") or "") if isinstance(item, dict) else ""
        if unit not in review or why not in NO_FILING_REASONS:
            raise Refused(
                f"record.not_filed: each entry names a served set ({sorted(review)}) and a reason, one of "
                f"{list(NO_FILING_REASONS)}; nothing was written"
            )
        if unit in named:
            raise Refused(f"record.not_filed names served set {unit}, which a draft in the record answers")
        skipped[unit] = why
    left = sorted(set(review) - named - set(skipped))
    if left:
        raise Refused(
            f"served set(s) {left} have no draft in the record; file each one, or name it in not_filed with a "
            f"reason ({list(NO_FILING_REASONS)}); nothing was written"
        )
    return skipped


def _filed_text(name: str, f: dict[str, Any]) -> str:
    path = Path(str(f.get("path") or "")) if f.get("path") else None
    if path is None or not path.is_file():
        raise Refused(f"record.files {name}: path must be the local copy filed, to check its answers")
    if hashlib.sha256(path.read_bytes()).hexdigest() != f.get("sha256"):
        raise Refused(f"record.files {name}: the file at path is not the one filed (sha256 differs)")
    return _docx_text(path)


def check_answers(
    job_dir: Path, rec: dict[str, Any], *, unchecked_reason: str | None = None, whole_job: bool = True
) -> dict[str, Any]:
    """Refuse a record whose drafted response answers other numbers than its
    served set asks; Refused names the file and the numbers only. Returns the
    verdict the record stores (``_verdict``), so an unchecked filing is never
    silent. A form interrogatory set whose checked boxes are not on record is
    refused unless SMD gives ``unchecked_reason``, which the record keeps.
    For a whole job (not one owed set, ``whole_job=False``) every served set
    is filed or named not filed (``_not_filed``)."""
    mod = _asked()
    review = _served_review(job_dir)
    if not review:
        return _verdict(
            [NO_PLAN], ["no draft was checked: the job froze no served plan to count against"], unchecked_reason
        )
    drafts = [f for f in rec.get("files") or [] if isinstance(f, dict) and str(f.get("role") or "draft") == "draft"]
    codes: list[str] = []
    lines: list[str] = []
    no_set: dict[str, str] = {}
    for f in drafts:
        name, unit = str(f.get("name") or f.get("file_id")), str(f.get("unit") or "")
        if unit == NO_SET:
            _no_set(name, f, codes, lines, no_set)
            continue
        if unit not in review:
            raise Refused(
                f"record.files {name}: unit must name the served set it answers, one of {sorted(review)} "
                f"(or {NO_SET!r} for a draft that answers none); nothing was written"
            )
        text = _filed_text(name, f)
        if mod.gaps(text, review[unit]) is None:
            if review[unit].get("set_type") == FORM_SET and not unchecked_reason:
                raise Refused(
                    f"record.files {name}: served set {unit} is a form interrogatory set with no checked boxes on "
                    "record, so its answers cannot be checked. Check them by hand, then rerun with "
                    "--unchecked-reason '<what you checked>'; nothing was written"
                )
            codes.append(ASKED_UNKNOWN)
            lines.append(f"{name}: not checked, the numbers served set {unit} asks are not known")
            continue
        bad: list[str] = mod.problems(text, review[unit])  # numbers only, never client text (asked.py)
        if bad:
            raise Refused(f"record.files {name} (served set {unit}): {'; '.join(bad)[:300]}; nothing was written")
    verdict = _verdict(codes, lines, unchecked_reason)
    if no_set:
        verdict["no_set"] = no_set
    if whole_job:
        skipped = _not_filed(rec, review, {str(f.get("unit") or "") for f in drafts})
        if skipped:
            verdict["not_filed"] = skipped
            verdict["why"] = [*lines, *(f"served set {u}: not filed ({w})" for u, w in sorted(skipped.items()))]
    return verdict


def answers_line(verdict: dict[str, Any]) -> str:
    """The one line SMD reads on every run, dry or live."""
    if verdict.get("answers_checked"):
        return "ANSWERS: checked against the served sets" + "".join(f"; {w}" for w in verdict.get("why") or [])
    return (
        "ANSWERS NOT CHECKED ("
        + ", ".join(verdict.get("unchecked") or [])
        + "): "
        + "; ".join(verdict.get("why") or [])
    )


class _Answers:
    """The plan's answers verdict, kept so its one line prints after the plan's
    JSON on every run, dry or live (``hand_delivery.run_cli`` prints the JSON)."""

    def __init__(self) -> None:
        self.verdict: dict[str, Any] | None = None

    def keep(self, p: dict[str, Any]) -> dict[str, Any]:
        self.verdict = p["answers"] if isinstance(p.get("answers"), dict) else None
        return p

    def say(self, code: int) -> int:
        if self.verdict is not None:
            print(answers_line(self.verdict))
        return code
