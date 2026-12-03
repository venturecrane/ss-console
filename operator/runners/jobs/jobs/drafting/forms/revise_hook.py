"""Where a form set's revision joins the revise job (``revise/run.py`` ``ReviseRun._walk``).

A revise job whose data dir holds the prior job's saved form records
(``saved.PRIOR``, copied by the lane), one of them the filed draft the
revision names, takes this path: the filed file downloaded as it sits on the
matter now, the change made IN it (``revise_stage``: only the touched
responses' own lines, every other paragraph the filed XML), the firm's format
check against the filed file, new attorney notes, and the revise job's own
filing as new versions of the filed files, compare-and-stop
(``versions.file_versions``). A staff edit anywhere in the file is kept.

Any other revise job takes the revise job's own path (``record_for`` is None):
a brief, a draft SMD filed by hand (no saved values), and a change that asks
for layout alone, which that path makes in the filed file's elements.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ...demand import deliver
from ..outcome import DraftingFailed, DraftingHold, Verdict
from ..revise import fetch_filed, set_units
from . import answer_render, answer_stage, revise_stage, revise_targets
from .catalog import load
from .lane_hook import _policy
from .saved import PRIOR, answer_from, answer_to, unit_record

RECORD = "form-revision.json"
#: Each written section's verified answers, saved as it finishes (a resume skips it).
SECTIONS = "form-revise-sections.json"
#: The target call's reply and what it was asked about (replayed when it matches).
TARGETS = "form-revise-targets.json"


def _read(p: Any) -> dict[str, Any]:
    try:
        got = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def _done(p: Any) -> dict[str, revise_stage.Saved]:
    """The sections saved so far; one that does not read whole is written again."""
    out: dict[str, revise_stage.Saved] = {}
    for section, entry in _read(p).items():
        try:
            out[section] = revise_stage.Saved(str(entry["stamp"]), tuple(answer_from(a) for a in entry["answers"]))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return out


def record_for(run: Any) -> dict[str, Any] | None:
    """The saved record of the filed draft this revision names, or None."""
    p = run.data / PRIOR
    if not p.is_file() or revise_stage.layout_only(str(run.job.request_text or "")):
        return None
    name = str((run._file_entry("draft") or {}).get("name") or "")
    units = json.loads(p.read_text(encoding="utf-8")).get("units") or []
    hits = [r for r in units if r.get("draft_name") == name and isinstance(r.get("answers"), list)]
    return hits[0] if len(hits) == 1 else None


def _inputs(rec: dict[str, Any]) -> answer_stage.Inputs:
    return answer_stage.Inputs(
        checked=tuple(rec["checked"]),
        responding_party=str(rec.get("responding_party") or ""),
        admissions_served=bool(rec.get("admissions_served")),
        matter_record=(),
        medicals=[],
        rules_block="",
        definition_boxes=tuple(rec.get("definition_boxes") or ()),
    )


def _base(run: Any) -> None:
    """The filed files as they sit on the matter now, with the version each was
    at when read (the filing's compare-and-stop refuses one that moved since)."""
    filed: dict[str, str] = {}
    for role in ("draft", "attorney_notes"):
        path = run._download(role)
        if path is not None:
            fetch_filed.word_only(path, f"the filed {role}")  # a .doc or RTF save is never read as Word
            filed[role] = fetch_filed.matter_sha(path)
    meta = {r: run.seat.file_meta(run.job.file_to_id, (run._file_entry(r) or {})["file_id"]) or {} for r in filed}
    rec = {
        "source": "filed",
        "filed": filed,
        "versions": {r: str(m.get("versionId") or "") for r, m in meta.items()},
        "newer_than_delivery": filed["draft"] != (run._file_entry("draft") or {}).get("sha256"),
    }
    tmp = run._base_dir / ".base.json.tmp"
    tmp.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    tmp.replace(run._base_dir / "base.json")


def _price(run: Any) -> Any:
    """Every call's characters priced as the revise job prices its own (``revise/run``),
    before the first: over the cap is a hold for SMD, not a run that stops halfway."""
    from ..revise.run import FIXED_USD  # revise/run imports this module

    def price(chars: int) -> None:
        rate = float(run.firm.data["budget"]["usd_per_million_chars"])
        projected = FIXED_USD + chars / 1_000_000 * rate
        spent = float(run.budget.refresh())
        if spent + projected > float(run.limits.cap_usd):
            raise revise_stage.Held(
                "over_cap", f"the change is projected at ${projected:.2f}, over the ${run.limits.cap_usd:.2f} cap"
            )
        run._write("revise-estimate.json", {"characters": chars, "projected_usd": round(projected, 4)})

    return price


def _ask(run: Any, model: str, change: str, base: str) -> revise_stage.Ask:
    """The target call: priced before it is made, and its reply saved with what
    it was asked about, so a resumed job and the rehearsal replay it at $0."""

    def ask(system: str, user: str) -> Any:
        stamp = hashlib.sha256(json.dumps([change, base, user]).encode("utf-8")).hexdigest()
        prior = _read(run.data / TARGETS)
        if prior.get("stamp") == stamp:
            return prior.get("reply")
        _price(run)(len(system) + len(user))
        res = run.doorway.call(
            revise_targets.STAGE, model=model, system=system, messages=[{"role": "user", "content": user}],
            max_tokens=2000,
        )  # fmt: skip
        reply = revise_targets.parse(str(getattr(res, "text", "") or ""))
        run._write(TARGETS, {"stamp": stamp, "reply": reply})
        return reply

    return ask


def notes(rec: dict[str, Any], got: revise_stage.Revised, newer: bool) -> list[str]:
    """The attorney notes of a changed form response."""
    shown = tuple(c for c in answer_stage.cites_of(got.answers) if c[2] != revise_stage.FILED)
    return [
        f"# Attorney notes: {rec['label']} (revised)",
        "",
        f"Responses changed: {', '.join(got.changed)}.",
        "Every other response is as it stands in the file.",
        *(["Changed in the file as your office last saved it."] if newer else []),
        *(["", "Kept as your office left it in the file:"] if got.kept else []),
        *[f"- {n}{' (' + k + ')' if k else ''}" for n, k in got.kept],
        *(["", "Per attorney (stated in your request, not checked against the file):"] if got.per_attorney else []),
        *[f"- {n}{' (' + k + ')' if k else ''}" for n, k in got.per_attorney],
        "",
        answer_render.cite_table(rec["label"], shown),
    ]


def _revise(run: Any, rec: dict[str, Any]) -> None:
    change = str(run.job.request_text or "")
    cat = load(rec["form"], rec["form_revision"])
    pol, inp = _policy(run), _inputs(rec)
    source = run._base_dir / "draft.docx"
    model = run.firm.model("compose")

    def write(system: str, user: str, nums: tuple[str, ...], stage: str) -> list[Any]:
        return answer_stage.write_once(run.doorway, model, system, user, nums, cat, stage)

    saved = revise_stage.load_saved(rec)
    sections = run.data / SECTIONS
    base = str(json.loads((run._base_dir / "base.json").read_text(encoding="utf-8"))["filed"]["draft"])

    def keep(section: str, s: revise_stage.Saved) -> None:  # a resumed job pays only for the sections still to write
        entry = {"stamp": s.stamp, "answers": [answer_to(a) for a in s.answers]}
        run._write(SECTIONS, {**_read(sections), section: entry})

    try:
        filed = revise_stage.read_filed(source)
        found = revise_stage.targets(change, filed.responses.keys, cat, _ask(run, model, change, base))
        got = revise_stage.revise(
            filed, saved, change, inp, pol, write, cat, found.keys, _price(run), run.log, _done(sections), keep, base,
            found,
        )  # fmt: skip
        if not got.changed:
            raise DraftingHold("revise_unchanged: no new version was filed, because no response would change")
        try:
            written = revise_stage.place(filed, source, got.changed)
        except revise_stage.PlaceRefused as exc:
            raise revise_stage.Held("region_change", f"the change would move words outside its answers ({exc})")
    except revise_stage.Held as h:
        raise DraftingFailed(str(h)) from None
    trial = run._base_dir / ".changed.docx"  # checked before anything reaches the delivery dir
    written.save(trial)
    found = set_units.new_findings(source, trial, run.cls, run._fmt())
    if found:
        trial.unlink(missing_ok=True)
        raise DraftingFailed(f"format_check: the changed form response brings in: {'; '.join(found)}"[:480])
    out = deliver.out_dir(run.data) / (run._file_entry("draft") or {})["name"]
    out.parent.mkdir(parents=True, exist_ok=True)
    trial.replace(out)
    by = {a.number: a for a in saved} | {a.number: a for a in got.answers}
    new = unit_record(
        label=rec["label"],
        draft_name=rec["draft_name"],
        form=cat.form,
        revision=cat.revision,
        inputs=inp,
        answers=tuple(by[n] for n in sorted(by, key=cat.position)),
        stats={"revision_of": run.revise["prior_job_id"]},
    )
    run._atomic("form-answers.json", json.dumps(new, indent=1))  # the next change's saved values
    newer = bool(json.loads((run._base_dir / "base.json").read_text(encoding="utf-8")).get("newer_than_delivery"))
    run._atomic("notes-final.md", "\n".join(notes(rec, got, newer)).rstrip() + "\n")
    run._write(
        RECORD,
        {
            "calls": got.calls,
            "sections": list(got.sections),
            "changed": list(got.changed),
            "per_attorney": list(got.per_attorney),
            "kept": list(got.kept),
        },
    )


def walk(run: Any, rec: dict[str, Any]) -> Verdict:
    """The revise job's walk for a form set (``ReviseRun._walk`` calls it)."""
    if run._is_done("manifest"):
        return run._file()
    run._stage("destination", run._destination)
    run._stage("revise-base", lambda: _base(run))
    run._close_request()
    run._stage("form-revise", lambda: _revise(run, rec))
    run._stage("manifest", run._manifest)
    return run._file()
