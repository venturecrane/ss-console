"""`python -m jobs.medchron.visits sample <job dir> --run <run dir> --vids v001,v002 --cap <usd> [--firm firm.yaml]`
writes and checks the named visits as the job would, into a scratch dir, and
never delivers (``sample``: paid, under the cap).

`python -m jobs.medchron.visits measure <run dir> [--firm firm.yaml] [--max-tokens N] [--labels code|entries|saved] [--dob MM/DD/YYYY] [--off NAME,NAME]`

Cuts the unit's visits in memory, $0 and writing nothing, and prints what the
visit-first writer would be sent: visits, pages per visit, set-aside pages
with their covers, residual pages, undated runs, packets, and the visits
needing more than one packet with their page counts. <run dir> is
``<slug dir>/runs/<unit>``; the unit's files are ``<slug dir>/units/<unit>.json``.

``--labels`` cuts with a stand-in reader in the labeller's place, through the
real acceptance code (``stand_in``: ``code``, ``entries``; ``saved``: the
model answers already saved under ``visit_answers/``), and prints the pages
each labelled and keyed, the record pages' characters, and the labeller's
projected dollars at the mechanical tier's rate (``labeller_usd``).

``--off`` turns visit switches off for this run (``switches``), on top of the
firm's ``chronology.visits_off``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import labels as L, switches as SW
from .cut import PartitionError, cut
from .packets import build, packet_chars
from .record import counts, set_aside_pages

DEFAULT_MAX_TOKENS = 128000


def labeller_usd(lab: L.Labeller, cfg: Any) -> str:
    """The labeller's projected dollars for `lab`'s requests, or why not (``label_price``)."""
    from ... import budget, llm
    from . import index as IX, label_price as LP

    try:
        from .sample import card_path

        model = llm.model_for(cfg, IX.TIER)
        tokens_in, out = LP.tokens(lab.requests, lab.pages, lab.chars)
        usd = LP.usd(lab.requests, lab.pages, lab.chars, cfg, budget.Pricing.load(card_path()))
    except Exception as exc:  # noqa: BLE001 - a missing figure is said, never fatal
        return f"not measured ({str(exc)[:80]})"
    return (
        f"${usd:.2f} projected by code ({model}, {lab.requests} requests, {tokens_in:,} tokens in, "
        f"{out:,} out at {L.answer_tokens()} a page, every page priced as the densest answer, labels.ANSWER)"
    )


def reader(kind: str | None, run_dir: Path, cfg: Any, dob: str | None) -> L.Labeller | None:
    from . import index as IX, stand_in as SI

    if kind == "code":
        return SI.Code(dob)
    if kind == "entries":
        return SI.Entries(run_dir, dob)
    if kind == "saved":
        from ... import llm

        return IX.Saved(run_dir, llm.model_for(cfg, IX.TIER) if cfg else "", dob)
    return None


def label_lines(lab: L.Labeller, files: list[dict[str, Any]], cfg: Any, c: Any) -> list[str]:
    keyed = sum(1 for r in lab.recorded.values() if r.get("date"))
    two = sum(1 for r in lab.recorded.values() if len(r.get("dates") or ()) > 1)
    out = [
        f"labels: {lab.pages} record pages in {lab.requests} requests; {len(lab.recorded)} labelled, "
        f"{keyed} keyed by one accepted date, {two} with two or more accepted dates",
        f"record page characters: {lab.chars:,} total, {lab.chars // max(lab.pages, 1):,} per page",
        f"labeller: {labeller_usd(lab, cfg) if cfg else 'not measured (no firm config)'}",
    ]
    return out


def relation_lines(c: Any, cfg: Any, job_dir: Path) -> list[str]:
    """``--relation``: each visit's relation by rule, where every page goes, the projected words."""
    from .. import job as job_mod
    from . import ledger as LG, listing as LS, relation as RL

    job = job_mod.load(job_dir)
    gap = cfg.get("chronology", "treatment_gap_days", 45) if cfg is not None else 45
    pre = cfg.get("chronology", "pre_incident_history", "") if cfg is not None else ""
    claim = RL.Claim(job.injuries or "", job.incident_date or "", int(gap or 45), str(pre or ""),
                     tuple(job.other_incident_dates))  # fmt: skip
    return LG.lines(c, RL.decide(c, claim), LS.listing(c, cfg))


def measure(
    run_dir: Path,
    firm: Path | None,
    max_tokens: int | None,
    labels: str | None = None,
    dob: str | None = None,
    relation: Path | None = None,
    off: list[str] | None = None,
) -> list[str]:
    from .. import config as config_mod

    run_dir = Path(run_dir)
    unit = run_dir.name
    files = json.loads((run_dir.parent.parent / "units" / f"{unit}.json").read_text(encoding="utf-8"))
    files = [f for f in files if f.get("compose", True)]
    cfg = config_mod.load(str(firm)) if firm else None
    mt = max_tokens or (int(cfg.get("levers", "compose_max_tokens", DEFAULT_MAX_TOKENS)) if cfg else DEFAULT_MAX_TOKENS)
    lab = reader(labels, run_dir, cfg, dob or _dob(run_dir, unit))
    try:
        c = cut(files, cfg, labels=lab, switches=SW.from_cfg(cfg, off or ()))
    except PartitionError as exc:
        return [f"REFUSED: partition invariant: {exc}"]
    packets = build(c, mt)
    n = counts(c, packets)
    out = [
        f"unit {unit}: {len(files)} files, packet {packet_chars(mt):,} chars (max_tokens {mt})",
        f"switches off: {', '.join(x for x in SW.NAMES if x not in c.switches.on()) or 'none'}",
        f"visits: {n['visits']}",
        f"pages per visit: median {n['pages_per_visit_median']}, max {n['pages_per_visit_max']}",
        f"set-aside pages: {n['set_aside_pages']}",
    ]
    for (doc, page), cover in sorted(set_aside_pages(c).items())[:40]:
        name = next((f["name"] for f in files if str(f["id"]) == doc), doc)
        out.append(f"  {name} p.{page} covered by {cover['file']} pp.{cover['page']}-{cover['last']}")
    out += [
        f"residual pages: {n['residual_pages']}",
        f"undated runs left residual: {n['undated_runs']}",
        f"packets: {n['packets']} (plus {n['residual_windows']} residual windows)",
        f"multi-packet visits: {len(n['multi_packet_visits'])}",
    ]
    for v in c.visits.values():
        if v.vid in n["multi_packet_visits"]:
            pages = len({(s.file_index, p) for s in v.prints.kept for p in s.pages})
            out.append(f"  {v.vid} {v.date} {v.facility}: {n['multi_packet_visits'][v.vid]} packets, {pages} pages")
    if lab is not None:
        out += label_lines(lab, files, cfg, c)
    if relation is not None:
        out += relation_lines(c, cfg, relation)
    return out


def _sample(a: argparse.Namespace) -> int:
    from .. import config as config_mod
    from . import sample as S

    vids = [v.strip() for v in a.vids.split(",") if v.strip()]
    if not vids or a.cap <= 0:
        print("REFUSED: name at least one visit and a cap above zero")
        return 2
    cfg = config_mod.load(str(a.firm) if a.firm else None)
    rc, lines = S.run(a.job_dir, a.run, vids, a.cap, cfg, resume=a.resume,
                      log=lambda m: print(f"  . {m}", file=sys.stderr))  # fmt: skip
    print("\n".join(lines))
    return rc


def _dob(run_dir: Path, unit: str) -> str | None:
    """The unit's date of birth from ``units.json`` beside its run dirs, if recorded."""
    try:
        got = json.loads((run_dir.parent.parent / "units.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    row = got.get(unit) if isinstance(got, dict) else None
    return str(row.get("dob") or "") or None if isinstance(row, dict) else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.medchron.visits")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure")
    m.add_argument("run_dir", type=Path)
    m.add_argument("--firm", type=Path)
    m.add_argument("--max-tokens", type=int)
    m.add_argument("--labels", choices=("code", "entries", "saved"))
    m.add_argument("--dob")
    m.add_argument("--relation", type=Path, metavar="JOB_DIR", help="the job's directory (job.yaml): the claim")
    m.add_argument("--off", default="", metavar="NAME,NAME", help=f"switches to turn off: {', '.join(SW.NAMES)}")
    sm = sub.add_parser("sample", help="write and check a few visits as the job would, into a scratch dir; paid")
    sm.add_argument("job_dir", type=Path, help="the job's directory (job.yaml)")
    sm.add_argument("--run", type=Path, required=True, help="the unit's run dir, <slug dir>/runs/<unit>")
    sm.add_argument("--vids", required=True, help="the visits to write, v001,v002,...")
    sm.add_argument("--cap", type=float, required=True, help="dollars; no call is made that would pass it")
    sm.add_argument("--firm", type=Path, help="the firm's firm.yaml (default: the seat's)")
    sm.add_argument("--resume", type=Path, metavar="SCRATCH_DIR",
                    help="carry on in an earlier sample's scratch dir (its visits written stay; its spend counts)")  # fmt: skip
    a = ap.parse_args(argv)
    if a.cmd == "sample":
        return _sample(a)
    try:
        SW.ALL_ON.off(a.off.split(","))
    except ValueError as exc:
        ap.error(str(exc))
    lines = measure(a.run_dir, a.firm, a.max_tokens, a.labels, a.dob, a.relation, off=a.off.split(","))
    print("\n".join(lines))
    return 2 if lines and lines[0].startswith("REFUSED") else 0


if __name__ == "__main__":
    sys.exit(main())
