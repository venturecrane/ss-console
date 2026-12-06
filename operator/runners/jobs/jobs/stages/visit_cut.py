"""`visit_cut`: every visit cut out of the unit's pages before the writer runs.

Runs before ``map``. In the visit-first form (``form.json`` ``visits:
visit_first``, ``medchron/visits/record``) it cuts the unit's composed files
into visits (``medchron/visits/cut``), sets repeat prints aside inside each
visit, and writes ``runs/<unit>/visits.json`` and the writer's packets
(``visit-packets/NNN.txt``), which ``map`` sends as its requests
(``stages/compose_visits``). In any other form it does nothing and ``map``
cuts its windows as before.

The cut is code's, but for the labeller (``medchron/visits/index``): every
record page of each file (billing and non-record pages left out) is read on
the mechanical tier in requests of about 20 consecutive pages, each answer
saved under ``runs/<unit>/visit_answers/``. A page's date keys it only by the
acceptance rules in code (``medchron/visits/labels``); a page no line and no
accepted date keys stays residual. The accepted labels are recorded in
``visits.json`` (``page_labels``) so ``map``'s re-cut rebuilds the same cut
without asking again.

Each visit's relation to the accident in the request is decided by code
(``medchron/visits/relation``) and written to ``runs/<unit>/relation.json``,
with the listed runs of residual pages (``medchron/visits/listing``). A
HISTORY visit is not sent to the writer (``SHORT_HISTORY``): its entry is
code's, joins the others at ``assemble`` and is printed under Other Medical
History (``medchron/visits/layout``).

Exit 4 (REFUSED, nothing spent): the cut breaks the partition invariant, a
line of a file in no place or in two (``cut.PartitionError``).
Exit 75 (FAILED, resumable): a labelling request was refused or cut off after
its attempts; every saved answer is kept and the next run reuses it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..medchron.visits import index as IX, layout as LY, listing as LS, record as R, relation as RL, words as W
from ..medchron.visits.cut import PartitionError, cut
from ..medchron.visits.packets import build, packet_chars
from . import compose_visits as CV, visit_recut as RV
from .base import StageRun, read_json

#: Exit codes (``medchron/dag``): the partition invariant failed (REFUSED, $0);
#: a labelling request failed after its attempts (FAILED, resumable).
EXIT_PARTITION, EXIT_INFRA = 4, 75
#: HISTORY visits are left out of the writer's packets: their short entries
#: are written by code and printed under Other Medical History.
SHORT_HISTORY = True


def claim(sr: StageRun) -> RL.Claim:
    """The request's claim and the firm's chronology settings (``relation.Claim``)."""
    gap = sr.cfg.get("chronology", "treatment_gap_days", 45) if sr.cfg is not None else 45
    pre = sr.cfg.get("chronology", "pre_incident_history", "") if sr.cfg is not None else ""
    job = getattr(sr, "job", None)  # a run with no job claims nothing: every visit is treatment
    injuries, incident = getattr(job, "injuries", "") or "", getattr(job, "incident_date", "") or ""
    others = tuple(str(d) for d in getattr(job, "other_incident_dates", None) or ())
    return RL.Claim(str(injuries), str(incident), int(gap or 45), str(pre or ""), others)


def unit_files(sr: StageRun) -> list[dict]:
    return [f for f in read_json(sr.slug_dir / "units" / f"{sr.unit.unit}.json", []) if f.get("compose", True)]


def check_labelling(sr: StageRun, d: Path) -> None:
    """The job's cap and the month's budget asked about the labelling this cut
    will pay for (``visits.label_price``: each request with no saved answer),
    before the first labelling request (``StageRun.before_paid``). A projection
    that cannot be computed is said and the cut goes on: the per-request check
    still stops it at the cap, and a partition refusal is the cut's own."""
    before = getattr(sr, "before_paid", None)  # a stand-in stage run carries no budget hook
    if before is None:
        return
    from ..medchron.visits import label_price as LP

    try:
        due = LP.due(unit_files(sr), sr.cfg, d, None, dob=getattr(sr.unit, "dob", None), price=False)
    except PartitionError:
        return
    except Exception as exc:  # noqa: BLE001 - an unprojected cut is checked per request, never fatal
        sr.log(f"visit_cut {sr.unit.unit}: the labelling projection could not be computed ({type(exc).__name__})")
        return
    sr.log(
        f"visit_cut {sr.unit.unit}: {due.pages} record pages in {due.requests} labelling requests with no saved answer"
    )
    before("visit_cut", due.priced(sr.cfg))


def run(sr: StageRun) -> int:
    unit = sr.unit.unit
    if not R.is_visit_first(sr.slug_dir, unit):
        sr.log(f"visit_cut {unit}: the unit writes each window as before; nothing to cut")
        return 0
    d = sr.slug_dir / "runs" / unit
    d.mkdir(parents=True, exist_ok=True)
    labeller = IX.Indexer(sr, d, getattr(sr.unit, "dob", None))
    check_labelling(sr, d)  # a LimitHold here reaches the driver as a hold, before any request
    try:
        c = cut(unit_files(sr), sr.cfg, labels=labeller)
    except PartitionError as exc:
        sr.log(f"VISIT_CUT REFUSED {unit}: the partition invariant failed: {exc}")
        return EXIT_PARTITION
    except IX.FAILED as exc:
        sr.log(f"VISIT_CUT FAILED {unit}: {exc}; the answers saved so far are kept for the next run")
        return EXIT_INFRA
    write(sr, d, c, labeller)
    return 0


def write(sr: StageRun, d: Path, c: Any, labeller: Any) -> dict[str, Any]:
    """The cut's relation, packets and record into run dir `d`, as the stage
    writes them (``visits.sample`` writes its scratch copy the same way)."""
    unit = sr.unit.unit
    max_tokens = int(sr.cfg.get("levers", "compose_max_tokens", 128000))
    cl = claim(sr)
    rel = RL.decide(c, cl)
    listed = LS.listing(c, sr.cfg)
    other = LS.no_care_pages(listed)
    runs = [{"kind": r.kind, "file_id": r.file_id, "file": r.file, "pages": r.pages} for r in listed]
    lo = LY.left_out(c, listed)
    RL.write(d, c, cl, rel, {"listed": runs, "no_care_pages": {"count": len(other), "pages": other}, "left_out": lo})
    words = W.ceilings(c, sr.cfg)
    packets = build(c, max_tokens, RL.history(rel) if SHORT_HISTORY else (), LY.left_out_pages({"left_out": lo}), words)
    rec = R.write(d, c, packets, packet_chars(max_tokens), {"page_labels": labeller.recorded, W.KEY: words})
    for stale in (RV.RECORD, RV.PREV, CV.HOLDS):  # a new cut gets its own one re-cut pass and its own holds
        (d / stale).unlink(missing_ok=True)
    n = rec["counts"]
    dated = sum(1 for v in labeller.recorded.values() if v.get("date"))
    sr.log(
        f"visit_cut {unit}: {n['visits']} visits, {n['packets']} packets, {n['residual_windows']} residual windows; "
        f"{n['set_aside_pages']} pages set aside as repeat prints, {n['residual_pages']} residual pages; "
        f"{labeller.requests} labelling requests for {labeller.pages} pages ({dated} pages keyed by an accepted date; "
        f"{n['undated_runs']} undated runs left residual)"
    )
    sr.log(
        f"visit_cut {unit}: relation by rule {RL.counts(rel)}; {len(other)} pages listed as without care content; "
        f"left out of the windows: {lo['admin']} administrative and {lo['billing']} billing pages"
    )
    if n["multi_packet_visits"]:
        sr.log(f"  visits needing more than one packet: {n['multi_packet_visits']}")
    return rec
