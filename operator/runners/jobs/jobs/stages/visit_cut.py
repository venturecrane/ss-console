"""`visit_cut`: every visit cut out of the unit's pages before the writer runs.

Runs before ``map``. In the visit-first form (``form.json`` ``visits:
visit_first``, ``medchron/visits/record``) it cuts the unit's composed files
into visits (``medchron/visits/cut``), sets repeat prints aside inside each
visit, and writes ``runs/<unit>/visits.json`` and the writer's packets
(``visit-packets/NNN.txt``), which ``map`` sends as its requests
(``stages/compose_visits``). In any other form it does nothing and ``map``
cuts its windows as before.

The cut is code's and costs nothing, but for one request per section code
cannot date (the pages of a file ahead of its first dated heading): the index
request on the mechanical tier (``medchron/visits/index``), its count set by
code, each answer saved under ``runs/<unit>/visit_answers/``. A returned date
is accepted only when that section prints it on a heading or service line;
otherwise the pages stay residual. The answers are recorded in
``visits.json`` (``index_answers``) so ``map``'s re-cut rebuilds the same
cut without asking again.

Exit 4 (REFUSED, nothing spent): the cut breaks the partition invariant, a
line of a file in no place or in two (``cut.PartitionError``).
Exit 75 (FAILED, resumable): an index request was refused or cut off after
its attempts; every saved answer is kept and the next run reuses it.
"""

from __future__ import annotations

from ..medchron.visits import index as IX, record as R
from ..medchron.visits.cut import PartitionError, cut
from ..medchron.visits.packets import build, packet_chars
from . import compose_visits as CV, visit_recut as RV
from .base import StageRun, read_json

#: Exit codes (``medchron/dag``): the partition invariant failed (REFUSED, $0);
#: an index request failed after its attempts (FAILED, resumable).
EXIT_PARTITION, EXIT_INFRA = 4, 75


def unit_files(sr: StageRun) -> list[dict]:
    return [f for f in read_json(sr.slug_dir / "units" / f"{sr.unit.unit}.json", []) if f.get("compose", True)]


def run(sr: StageRun) -> int:
    unit = sr.unit.unit
    if not R.is_visit_first(sr.slug_dir, unit):
        sr.log(f"visit_cut {unit}: the unit writes each window as before; nothing to cut")
        return 0
    d = sr.slug_dir / "runs" / unit
    d.mkdir(parents=True, exist_ok=True)
    max_tokens = int(sr.cfg.get("levers", "compose_max_tokens", 128000))
    indexer = IX.Indexer(sr, d)
    try:
        c = cut(unit_files(sr), sr.cfg, index=indexer)
    except PartitionError as exc:
        sr.log(f"VISIT_CUT REFUSED {unit}: the partition invariant failed: {exc}")
        return EXIT_PARTITION
    except IX.FAILED as exc:
        sr.log(f"VISIT_CUT FAILED {unit}: {exc}; the answers saved so far are kept for the next run")
        return EXIT_INFRA
    packets = build(c, max_tokens)
    rec = R.write(d, c, packets, packet_chars(max_tokens), {"index_answers": indexer.answers})
    for stale in (RV.RECORD, CV.HOLDS):  # a new cut gets its own one re-cut pass and its own holds
        (d / stale).unlink(missing_ok=True)
    n = rec["counts"]
    dated = sum(1 for v in indexer.answers.values() if v)
    sr.log(
        f"visit_cut {unit}: {n['visits']} visits, {n['packets']} packets, {n['residual_windows']} residual windows; "
        f"{n['set_aside_pages']} pages set aside as repeat prints, {n['residual_pages']} residual pages; "
        f"{indexer.asked} index requests ({dated} returned a date; {n['index_requests_needed']} sections still undated)"
    )
    if n["multi_packet_visits"]:
        sr.log(f"  visits needing more than one packet: {n['multi_packet_visits']}")
    return 0
