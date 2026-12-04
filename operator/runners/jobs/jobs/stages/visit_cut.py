"""`visit_cut`: every visit cut out of the unit's pages before the writer runs. $0, no model.

Runs before ``map``. In the visit-first form (``form.json`` ``visits:
visit_first``, ``medchron/visits/record``) it cuts the unit's composed files
into visits (``medchron/visits/cut``), sets repeat prints aside inside each
visit, and writes ``runs/<unit>/visits.json`` and the writer's packets
(``visit-packets/NNN.txt``), which ``map`` sends as its requests
(``stages/compose_visits``). In any other form it does nothing and ``map``
cuts its windows as before.

Exit 4 (REFUSED, nothing spent): the cut breaks the partition invariant, a
line of a file in no place or in two (``cut.PartitionError``).
"""

from __future__ import annotations

from ..medchron.visits import record as R
from ..medchron.visits.cut import PartitionError, cut
from ..medchron.visits.packets import build, packet_chars
from .base import StageRun, read_json

#: Exit codes (``medchron/dag``): the partition invariant failed (REFUSED, $0);
#: an index request failed after its retries (FAILED, resumable; no index
#: request is sent yet, so this one is declared, never returned).
EXIT_PARTITION, EXIT_INFRA = 4, 75


def run(sr: StageRun) -> int:
    unit = sr.unit.unit
    if not R.is_visit_first(sr.slug_dir, unit):
        sr.log(f"visit_cut {unit}: the unit writes each window as before; nothing to cut")
        return 0
    d = sr.slug_dir / "runs" / unit
    d.mkdir(parents=True, exist_ok=True)
    files = [f for f in read_json(sr.slug_dir / "units" / f"{unit}.json", []) if f.get("compose", True)]
    max_tokens = int(sr.cfg.get("levers", "compose_max_tokens", 128000))
    try:
        c = cut(files, sr.cfg)
    except PartitionError as exc:
        sr.log(f"VISIT_CUT REFUSED {unit}: the partition invariant failed: {exc}")
        return EXIT_PARTITION
    packets = build(c, max_tokens)
    rec = R.write(d, c, packets, packet_chars(max_tokens))
    n = rec["counts"]
    sr.log(
        f"visit_cut {unit}: {n['visits']} visits, {n['packets']} packets, {n['residual_windows']} residual windows; "
        f"{n['set_aside_pages']} pages set aside as repeat prints, {n['residual_pages']} residual pages, "
        f"{n['index_requests_needed']} undated sections read in residual windows"
    )
    if n["multi_packet_visits"]:
        sr.log(f"  visits needing more than one packet: {n['multi_packet_visits']}")
    return 0
