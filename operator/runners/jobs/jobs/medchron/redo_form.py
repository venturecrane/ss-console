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
2. Refuses when a redo of the same job is already queued, running or held
   (``in_flight``), before touching anything; the broker refuses it again.
3. Stages the delivered job's saved work (its own ``data/<slug>/``, or the copy
   named with ``--saved-work``) under a token unique to this run
   (``redo_seed.stage``): only what the stages before the merge wrote, plus a
   read-only side copy of the rest for ``redo_reuse``. The token rides the
   redo's envelope (``redo_staging``), so no other run ever touches it.
4. Submits through the broker's ``medchron_job_submit`` as root with a ``redo``
   block. The broker rebuilds the envelope from its ledger (matter, requester and
   thread from the delivered row, so the reply lands in the firm's thread; the
   rest from what it kept, or from the old ``envelope.json`` / ``--envelope``).
   It never charges the firm's page allowance (a redo's pages are not debited;
   the cents count in SMD's spend and ``--cap`` is the job's cap), and the
   redo's delivery supersedes the delivered row.

The redo files to a new dated folder; the old document stays. Its reply is the
fixed redo wording with both page counts (``delivered_matter`` ``redo``).

``--dry-run`` measures, prints the request and what the rebuild would change
and buy, counted with the same content keys the run reuses answers by
(``estimate``), and stages and submits nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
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


def estimate(source: Path, units: list[str], cfg: Any, env: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the rebuild changes and buys, read at $0 off the saved work. Per
    unit: the visits (clusters), how many the merge settles in code and how
    many go to the model (each a paid call). With the envelope (``env``),
    over the entries known before any paid merge (the assembled ones and the
    code-merged ones), the pre-incident verdicts and short forms reused and
    paid, counted with the keys the run uses (``redo_reuse``); every
    model-merged entry is new and is paid. The entry audit reads each changed
    entry (``entry_reads_at_most``, an upper bound: its key is the exact
    request, built only at the run)."""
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
        row: dict[str, Any] = {
            "visits": len(clusters),
            "merged_in_code": len(code),
            "merges_to_buy": len(route),
            "entries_changed": changed,
            "entry_reads_at_most": changed,
        }
        if env:
            known = (run / "entries.md").read_text(encoding="utf-8") + "\n\n" + "\n\n".join(code.values())
            row.update(_reuse(source, u, cfg, env, known))
        out[u] = row
    return out


def _reuse(source: Path, unit: str, cfg: Any, env: dict[str, Any], known: str) -> dict[str, int]:
    """Reused and paid counts for the filter and condense over ``known``, keyed
    exactly as the run keys them, with ``source`` as the delivered work."""
    from types import SimpleNamespace

    from . import form as form_mod, redo_reuse
    from .. import llm
    from ..stages import condense, scope

    incident = str((env.get("incident") or {}).get("date") or "")
    named = next((x for x in env.get("units") or [] if isinstance(x, dict) and x.get("unit") == unit), {})
    joint = len(env.get("units") or []) > 1
    job = SimpleNamespace(incident_date=incident, injuries=env.get("injuries") or "", redo_of="estimate", joint=joint)
    sr = SimpleNamespace(
        job=job, unit=SimpleNamespace(unit=unit, **{k: named.get(k, "") for k in ("client_name", "surname")}),
        cfg=cfg, slug_dir=source, log=lambda *_: None,
    )  # fmt: skip
    entries = scope.split_entries(known.strip())
    judge, mech = llm.model_for(cfg, "judgment"), llm.model_for(cfg, "mechanical")
    verdicts = redo_reuse.filter_verdicts(sr, judge, prior=source)
    pre = [e for e in entries if e["iso"] < incident]
    hit = sum(1 for e in pre if redo_reuse.filter_key(e["text"], judge, str(job.injuries)) in verdicts)
    form = form_mod.read(source, unit)
    shorts = redo_reuse.condensed(sr, form, mech, prior=source)
    _, texts = condense.split_entries(known.strip())
    routine = [
        t
        for t in texts
        if condense.is_routine(t) and len(t.split()) > condense.MIN_WORDS and condense.iso_of(t) >= incident
    ]
    kept = sum(
        1
        for t in routine
        if (got := shorts.get(redo_reuse.condense_key(t, form, mech))) is not None and condense.accept(t, got) is None
    )
    return {
        "preincident_verdicts_reused": hit,
        "preincident_verdicts_paid": len(pre) - hit,
        "short_forms_reused": kept,
        "short_forms_paid": len(routine) - kept,
    }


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
    staging: str | None = None,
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
            # Unique to this run: the staged work's name (``redo_seed.staging``).
            "staging": staging or f"{old}-{secrets.token_hex(4)}",
        },
    }


def in_flight(d: Any, old: str) -> str | None:
    """A redo of ``old`` that has not failed, from the broker's recent jobs,
    or None (the broker's own refusal, ``in_flight``, is the authority)."""
    rows = d.broker._request({"action": "medchron_job_status"}).get("jobs") or []
    live = [r for r in rows if isinstance(r, dict) and r.get("redo_of") == old and r.get("state") != "failed"]
    return str(live[0].get("id")) if live else None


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

            cfg = config_mod.load(d.firm_config)
            est = estimate(Path(work["source"]), work["units"], cfg, old_envelope(d, a.old_job_id, a.envelope))
            print(json.dumps({"dry_run": True, "request": request, "estimate": est}, indent=1))
            return 0
        running = in_flight(d, a.old_job_id)
        if running is not None:
            raise Refused(f"job {running} already redoes job {a.old_job_id}; nothing was staged or queued")
        staged = redo_seed.staging(d.run_dir, request["redo"]["staging"])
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


__all__ = [
    "ENV_NAMES",
    "estimate",
    "in_flight",
    "main",
    "old_document",
    "old_envelope",
    "plan",
    "saved_work",
    "submit",
    "units_of",
]


if __name__ == "__main__":
    sys.exit(main())
