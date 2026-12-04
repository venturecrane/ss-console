"""`python -m jobs.medchron.visits measure <run dir> [--firm firm.yaml] [--max-tokens N]`

Cuts the unit's visits in memory, $0 and writing nothing, and prints what the
visit-first writer would be sent: visits, pages per visit, set-aside pages
with their covers, residual pages, index requests needed, packets, and the
visits needing more than one packet with their page counts. <run dir> is
``<slug dir>/runs/<unit>``; the unit's files are ``<slug dir>/units/<unit>.json``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .cut import PartitionError, cut
from .packets import build, packet_chars
from .record import counts, set_aside_pages

DEFAULT_MAX_TOKENS = 128000


def measure(run_dir: Path, firm: Path | None, max_tokens: int | None) -> list[str]:
    from .. import config as config_mod

    run_dir = Path(run_dir)
    unit = run_dir.name
    files = json.loads((run_dir.parent.parent / "units" / f"{unit}.json").read_text(encoding="utf-8"))
    files = [f for f in files if f.get("compose", True)]
    cfg = config_mod.load(str(firm)) if firm else None
    mt = max_tokens or (int(cfg.get("levers", "compose_max_tokens", DEFAULT_MAX_TOKENS)) if cfg else DEFAULT_MAX_TOKENS)
    try:
        c = cut(files, cfg)
    except PartitionError as exc:
        return [f"REFUSED: partition invariant: {exc}"]
    packets = build(c, mt)
    n = counts(c, packets)
    out = [
        f"unit {unit}: {len(files)} files, packet {packet_chars(mt):,} chars (max_tokens {mt})",
        f"visits: {n['visits']}",
        f"pages per visit: median {n['pages_per_visit_median']}, max {n['pages_per_visit_max']}",
        f"set-aside pages: {n['set_aside_pages']}",
    ]
    for (doc, page), cover in sorted(set_aside_pages(c).items())[:40]:
        name = next((f["name"] for f in files if str(f["id"]) == doc), doc)
        out.append(f"  {name} p.{page} covered by {cover['file']} pp.{cover['page']}-{cover['last']}")
    out += [
        f"residual pages: {n['residual_pages']}",
        f"index requests needed: {n['index_requests_needed']}",
        f"packets: {n['packets']} (plus {n['residual_windows']} residual windows)",
        f"multi-packet visits: {len(n['multi_packet_visits'])}",
    ]
    for v in c.visits.values():
        if v.vid in n["multi_packet_visits"]:
            pages = len({(s.file_index, p) for s in v.prints.kept for p in s.pages})
            out.append(f"  {v.vid} {v.date} {v.facility}: {n['multi_packet_visits'][v.vid]} packets, {pages} pages")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.medchron.visits")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure")
    m.add_argument("run_dir", type=Path)
    m.add_argument("--firm", type=Path)
    m.add_argument("--max-tokens", type=int)
    a = ap.parse_args(argv)
    lines = measure(a.run_dir, a.firm, a.max_tokens)
    print("\n".join(lines))
    return 2 if lines and lines[0].startswith("REFUSED") else 0


if __name__ == "__main__":
    sys.exit(main())
