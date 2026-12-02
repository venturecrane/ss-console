"""Redo a delivered chronology in the current form: SMD's act, root on the seat.

    python -m jobs.medchron.redo_form <old_job_id> --by <who> --source <why> --cap <usd>
        [--saved-work <old data/<slug>/ copy>] [--envelope <saved envelope.json>]
        [--old-docx <saved delivered .docx>] [--dry-run]

WHY (2026-12-02). We changed the chronology's form (each visit written once).
A delivered chronology could not be rebuilt in it: a RUN on a matter that holds
one is refused, and a delivered job does not resume. This queues a NEW job,
``redo_of`` naming the delivered one (only root can set it), that REBUILDS from
the delivered job's saved work and re-runs only from the merge on
(``redo_seed``): nothing is downloaded or read again, and the entry audit pays
only for entries the merge changed.

WHAT IT DOES, in order:

1. Measures the delivered document's pages (``redo.measure``): the old job's
   own rendered chronology while its job dir is on the volume (wiped 72 hours
   after delivery), or the copy named with ``--old-docx``. The broker checks its
   bytes are a file the delivered job filed.
2. Stages the delivered job's saved work (its own ``data/<slug>/``, or the copy
   named with ``--saved-work``) into the run dir for the daemon to seed the redo
   from (``redo_seed.stage``), less its spend, delivery and review records.
3. Submits through the broker's ``medchron_job_submit`` as root with a ``redo``
   block. The broker rebuilds the envelope from its ledger (matter, requester and
   thread from the delivered row, so the reply lands in the firm's thread; the
   rest from what it kept, or from the old ``envelope.json`` / ``--envelope``).
   It does not charge the firm's page allowance (credited at the redo's
   delivery; the cents count in SMD's spend and ``--cap`` is the job's cap),
   and the redo's delivery supersedes the delivered row.

The redo files to a new dated folder; the old document stays. Its reply is the
fixed redo wording with both page counts (``delivered_matter`` ``redo``).

``--dry-run`` measures, prints the request and what the rebuild would change
and buy, priced at $0 (``estimate``), and stages and submits nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from . import redo, redo_seed
from ..daemon import RUN_DIR_ENV, SOCKET_ENV
from ..hand_delivery import Refused
from ..seat_config import SLUG_VAR

#: The daemon's own values when a root shell does not carry them (``deliver_by_smd``).
ENV_NAMES = (SOCKET_ENV, SLUG_VAR, RUN_DIR_ENV)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def old_document(d: Any, old: str, given: str | None) -> Path:
    """The delivered chronology to measure: ``given``, or the one rendered in
    the old job's own dir. Raises Refused when there is none, or several."""
    if given:
        p = Path(given)
        if not p.is_file():
            raise Refused(f"--old-docx {given}: no such file")
        return p
    found = sorted(Path(d.job_dir(old)).glob("data/*/out/*/*Medical Chronology*.docx"))
    if len(found) != 1:
        raise Refused(
            f"the old job's own chronology is {'not on the volume' if not found else 'not one file'}; "
            "pass the delivered document with --old-docx"
        )
    return found[0]


def old_envelope(d: Any, old: str, given: str | None) -> dict[str, Any]:
    """What root hands the broker for the work it may not have kept: ``given``,
    or the old job's own envelope while its dir is on the volume, or {} (the
    broker then needs its own kept record)."""
    path = Path(given) if given else Path(d.job_dir(old)) / "envelope.json"
    try:
        env = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if given:
            raise Refused(f"--envelope {given}: no such file") from None
        return {}
    except (OSError, ValueError) as exc:
        raise Refused(f"the envelope at {path} could not be read ({type(exc).__name__})") from exc
    if not isinstance(env, dict):
        raise Refused("the envelope must be a JSON object")
    keep = ("matter", "units", "incident", "injuries", "selection")
    return {k: env[k] for k in keep if k in env}


def saved_work(d: Any, old: str, given: str | None) -> Path:
    """The delivered job's ``data/<slug>/``: ``given``, or its own on the volume."""
    return Path(given) if given else Path(d.job_dir(old)) / "data" / str(d.customer_slug)


def units_of(env: dict[str, Any], source: Path) -> list[str]:
    """The units to rebuild: the envelope's, else every assembled unit saved."""
    named = [str(u["unit"]) for u in env.get("units") or [] if isinstance(u, dict) and u.get("unit")]
    if named:
        return named
    return sorted(p.parent.name for p in source.glob("runs/*/clusters.md"))


def estimate(source: Path, units: list[str], cfg: Any) -> dict[str, Any]:
    """What the rebuild changes and buys, read at $0 off the saved work: per
    unit, the visits (clusters), how many the merge settles in code and how
    many go to the model (each a paid call), and the entries that change (a
    code-merged entry not already in the delivered ``merged.md``, and every
    routed one). The entry audit reads only changed entries (its saved answers
    are reused when the request is unchanged), so ``entry_reads_at_most`` is
    an upper bound, not a measurement."""
    from ..stages import merge, merge_falsify as mf

    out: dict[str, Any] = {}
    for u in units:
        run = source / "runs" / u
        try:
            src = (run / "clusters.md").read_text(encoding="utf-8")
        except OSError:
            out[u] = {"error": "no clusters.md saved"}
            continue
        clusters, code, route = merge.merge_all(src, mf.Headings.from_config(cfg))
        old = (run / "merged.md").read_text(encoding="utf-8") if (run / "merged.md").is_file() else ""
        changed = sum(1 for e in code.values() if e.strip() not in old) + len(route)
        answers = len(list((run / "entry_read").glob("*.json"))) if (run / "entry_read").is_dir() else 0
        out[u] = {
            "visits": len(clusters),
            "merged_in_code": len(code),
            "merges_to_buy": len(route),
            "entries_changed": changed,
            "entry_reads_at_most": changed,
            "saved_entry_answers": answers,
        }
    return out


def plan(
    d: Any,
    old: str,
    *,
    by: str,
    source: str,
    cap: float,
    envelope: str | None = None,
    old_docx: str | None = None,
    convert: Any = None,
    work: str | None = None,
) -> dict[str, Any]:
    """The submit request, every check that needs no broker done. Raises Refused."""
    if not by.strip() or not source.strip():
        raise Refused("--by (who asked) and --source (why) are both required")
    if not (isinstance(cap, (int, float)) and cap > 0):
        raise Refused("--cap must be a positive number of dollars")
    doc = old_document(d, old, old_docx)
    try:
        pages = redo.measure(doc, convert=convert)
    except redo.Unmeasured as exc:
        raise Refused(f"the delivered document's pages could not be measured ({exc}); nothing was submitted") from exc
    env = old_envelope(d, old, envelope)
    saved = saved_work(d, old, work)
    units = units_of(env, saved)
    missing = [u for u in units if not (saved / "runs" / u / "clusters.md").is_file()]
    if not units or missing:
        raise Refused(
            f"the delivered job's saved work is not at {saved} (no assembled entries for {missing or 'any unit'}); "
            "pass a saved copy of its data/<slug>/ with --saved-work"
        )
    return {
        "work": {"source": str(saved), "units": units},
        "action": "medchron_job_submit",
        "envelope": {**env, "cap_usd": float(cap)},
        "redo": {
            "of": old,
            "by": by.strip(),
            "why": source.strip(),
            "pages_before": pages,
            "old_sha256": _sha256(doc),
        },
    }


def submit(d: Any, request: dict[str, Any]) -> dict[str, Any]:
    """The broker's answer. Raises Refused when it did not queue the redo."""
    resp = d.broker._request({k: v for k, v in request.items() if k != "work"})
    if not resp.get("accepted"):
        raise Refused(f"the broker did not queue the redo: {resp.get('reason')}")
    return resp


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="jobs.medchron.redo_form", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("old_job_id", help="the delivered job to redo in the current form")
    ap.add_argument("--by", required=True, help="who asked for the redo")
    ap.add_argument("--source", required=True, help="why (the decision or message it rests on)")
    ap.add_argument("--cap", required=True, type=float, help="the redo's spend cap in dollars")
    ap.add_argument("--envelope", help="a saved copy of the old job's envelope.json (once its dir is wiped)")
    ap.add_argument("--old-docx", help="a saved copy of the delivered chronology (once its dir is wiped)")
    ap.add_argument("--saved-work", help="a saved copy of the old job's data/<slug>/ (once its dir is wiped)")
    ap.add_argument("--dry-run", action="store_true", help="measure, price at $0 and print; stage and submit nothing")
    a = ap.parse_args(argv)
    if os.geteuid() != 0:
        print("REFUSED: run as root on the seat (the broker takes a redo from root only)", file=sys.stderr)
        return 2
    from ..hand_delivery import daemon_env

    for k, v in daemon_env([n for n in ENV_NAMES if not os.environ.get(n)]).items():
        os.environ[k] = v
    from . import lane as lane_mod

    d = lane_mod.build()
    try:
        request = plan(
            d,
            a.old_job_id,
            by=a.by,
            source=a.source,
            cap=a.cap,
            envelope=a.envelope,
            old_docx=a.old_docx,
            work=a.saved_work,
        )
        work = request["work"]
        if a.dry_run:
            from . import config as config_mod

            est = estimate(Path(work["source"]), work["units"], config_mod.load(d.firm_config))
            print(json.dumps({"dry_run": True, "request": request, "estimate": est}, indent=1))
            return 0
        staged = redo_seed.staging(d.run_dir, a.old_job_id)
        redo_seed.stage(Path(work["source"]), staged, work["units"])
        print(json.dumps({"request": request}, indent=1))
        try:
            resp = submit(d, request)
        except Refused:
            shutil.rmtree(staged, ignore_errors=True)
            raise
    except redo_seed.SeedMissing as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print(f"queued redo {resp.get('job_id')} of {a.old_job_id}; the daemon claims it on its next tick")
    return 0


__all__ = ["ENV_NAMES", "estimate", "main", "old_document", "old_envelope", "plan", "saved_work", "submit", "units_of"]


if __name__ == "__main__":
    sys.exit(main())
