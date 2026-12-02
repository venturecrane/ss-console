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

import json
from typing import Any

from ...demand import deliver
from ..outcome import DraftingFailed, DraftingHold, Verdict
from ..revise import fetch_filed, set_units
from . import answer_render, answer_stage, revise_stage
from .catalog import load
from .lane_hook import _policy
from .saved import PRIOR, unit_record

RECORD = "form-revision.json"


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
    try:
        filed = revise_stage.read_filed(source)
        keys = revise_stage.targets(change, filed.responses.keys, cat)
        got = revise_stage.revise(filed, saved, change, inp, pol, write, cat, keys, _price(run), run.log)
        if not got.changed:
            raise DraftingHold("revise_unchanged: no new version was filed, because no response would change")
        out = deliver.out_dir(run.data) / (run._file_entry("draft") or {})["name"]
        revise_stage.place(filed, source, got.changed).save(out)
    except revise_stage.Held as h:
        raise DraftingFailed(str(h)) from None
    except revise_stage.PlaceRefused as exc:
        raise DraftingFailed(f"revise_layout_lost: {exc}; nothing was filed"[:480]) from None
    found = set_units.new_findings(source, out, run.cls, run._fmt())
    if found:
        raise DraftingFailed(f"format_check: the changed form response brings in: {'; '.join(found)}"[:480])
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
