"""Redo a delivered chronology in the current form: SMD's act, root on the seat.

    python -m jobs.medchron.redo_form <old_job_id> --by <who> --source <why> --cap <usd>
        [--saved-work <old data/<slug>/ copy>] [--envelope <saved envelope.json>] [--dry-run]

WHY (2026-12-02). We changed the chronology's form (each visit written once).
A delivered chronology could not be rebuilt in it: a RUN on a matter that holds
one is refused, and a delivered job does not resume. This queues a NEW job,
``redo_of`` naming the delivered one (only root can set it), that REBUILDS from
the delivered job's saved work and re-runs from ``visit_cut`` on
(``redo_seed``): nothing is downloaded or read again; every visit is cut out
of the pages and written once again (plan chron-visit-first).

WHAT IT DOES, in order:

1. Fetches the delivered chronology from the matter by the file id its
   delivery record names (``drafting/revise/fetch_filed``) and proves its bytes
   are the ones filed then. A copy changed in the matter after filing (the
   attorney opened and saved it) is a NOTE, never a refusal: the redo files a
   new document beside it and never touches it (``EDITED_NOTE``; when the audit
   log shows SMD's own root re-file made it, the note says so,
   ``redo_refile``). A record with
   no file id or hash, or a file that cannot be read, is
   ``redo_refused:base_unproven``. Then measures its pages
   (``redo.measure``). Checks the saved work is the delivered job's own
   (``check_saved_work``: matter, clients; a copy also by the files it holds), else
   ``redo_unseeded:``; a chronology SMD filed by hand is redone only from
   saved work holding every source it cites (``redo_refused:hand_delivered``).
2. Refuses when a redo of the same job is already queued, running or held
   (``in_flight``), before touching anything. A failed redo that SMD has not
   marked handled is refused by the broker (``broker_check``), which keeps
   every mark: ``--handled`` names a failed redo SMD has dealt with. Then asks the broker
   to run every submit check without queueing (``broker_check``): among them,
   that the delivered job's request email is still in this seat's Inbox, so
   the redo can be answered in its thread. A redo that could file with no
   reply possible is refused before anything is staged.
3. Stages the delivered job's saved work (its own ``data/<slug>/``, or the copy
   named with ``--saved-work``) under a token unique to this run
   (``redo_seed.stage``): only what the stages before ``visit_cut`` wrote, plus a
   read-only side copy of the rest for ``redo_reuse``. The token rides the
   redo's envelope (``redo_staging``), so no other run ever touches it. A
   delivered job that holds any recorded decision is refused, never carried
   (``redo_seed.DECISIONS``). Whatever ends the command before the broker
   queues the redo removes the staged copy.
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
(``estimate``), and stages and submits nothing. Both a dry run and a real one
print or check the projection (``redo_plan``: the visits cut from the saved
pages, the writer and ``visit_check`` priced per packet, and what every stage
from the merge on cost the delivered job): a projected total over the limit
the job runs under (``--cap``, the firm's per-job cap, or what the month's
budget leaves by the broker's allowance), or pages that would not cut (the
partition refused, or no visit), refuses the redo before anything is staged.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import redo, redo_refile, redo_seed
from ..daemon import RUN_DIR_ENV, SOCKET_ENV
from ..hand_delivery import Refused
from ..seat_config import SLUG_VAR

#: The daemon's own values when a root shell does not carry them (``deliver_by_smd``).
ENV_NAMES = (SOCKET_ENV, SLUG_VAR, RUN_DIR_ENV)


#: Printed (stderr) when the matter's copy is not the bytes filed at delivery.
#: WHY (2026-12-03): the attorney opened and saved the delivered chronology in
#: the matter, and the redo was refused for it. A redo files a NEW document to
#: a new folder and never touches the old one, so an edit made in place loses
#: nothing; it is said, and the redo goes on.
EDITED_NOTE = (
    "note: the delivered chronology was changed in the matter after filing; it stays as it is, "
    "and the redo files a new document beside it"
)


def filed_base(d: Any, old: str, dest_dir: Path, seat_factory: Any = None) -> tuple[Path, dict[str, Any]]:
    """The delivered chronology as it sits in the matter now, fetched by the file
    id its delivery record names. Returns (the fetched file, the broker's base
    record). Raises Refused ``redo_refused:base_unproven`` when the record names
    no file id or hash, or the file cannot be read. Bytes that differ from the
    ones filed (edited in place after delivery) print ``EDITED_NOTE`` and go on:
    the redo never touches that document."""
    from ..drafting.outcome import DraftingFailed
    from ..drafting.revise import fetch_filed

    job = d.broker._request({"action": "medchron_job_status", "job_id": old, "redo_base": True}).get("job") or {}
    base = job.get("redo_base") or {}
    if job.get("state") != "delivered" or not base:
        raise Refused(f"redo_refused:not_delivered: job {old} is not a delivered chronology; nothing was submitted")
    if not (base.get("file_id") and base.get("sha256") and base.get("matter_id")):
        raise Refused(
            "redo_refused:base_unproven: the delivery record names no file id or hash for the chronology it filed, "
            "so the document in the matter cannot be proven to be it; nothing was submitted"
        )
    name = str(base.get("name") or "the delivered chronology")
    dest = dest_dir / "filed-base.docx"
    try:
        seat = seat_factory() if seat_factory else _open_seat(d)
        fetch_filed.fetch(seat, str(base["matter_id"]), str(base["file_id"]), dest, name)
    except (DraftingFailed, OSError, RuntimeError, ValueError) as exc:
        raise Refused(
            f"redo_refused:base_unproven: {name} could not be read from the matter ({type(exc).__name__}); "
            "nothing was submitted"
        ) from exc
    now = fetch_filed.matter_sha(dest)
    if now != base["sha256"]:
        own = redo_refile.smd_refiled(str(base["matter_id"]), str(base["file_id"]), now)
        print(f"{EDITED_NOTE}. {redo_refile.REFILE_SENTENCE}" if own else EDITED_NOTE, file=sys.stderr)
    return dest, base


def _open_seat(d: Any) -> Any:
    from ..seat import open_seat

    return open_seat(str(d.customer_slug))


#: The share of the files the delivered job recorded reading that a
#: ``--saved-work`` copy must hold to be its own (``check_saved_work``).
FILES_SHARED = 0.5


def check_saved_work(
    saved: Path, units: list[str], base: dict[str, Any], env: dict[str, Any], *, own: bool = False
) -> None:
    """The saved work is the delivered job's own: its envelope's matter is the
    row's and every unit's surname is one of the row's clients. A copy named
    with ``--saved-work`` (``own`` False) must also hold most of the files the
    delivered job recorded reading (``FILES_SHARED``). Raises Refused
    (``redo_unseeded:``) before anything is staged.

    WHY (2026-12-03): the files a job PULLED are more than the ones it recorded
    reading. The ledger keeps covered + uncovered only; files the lane pulled
    and set aside are in neither, and a pull can name ids the coverage does not
    (a real delivered job: 343 pulled, 280 recorded, 76 set aside, 13 recorded
    but not in the manifest). Requiring every pulled file to be recorded
    refused that job's own saved work. The job's own directory is its own by
    construction, so only matter and clients are checked there; a copy is
    matched by overlap with what the delivered job recorded, which another
    job's work does not have."""

    def no(why: str) -> Refused:
        return Refused(
            f"redo_unseeded: the saved work at {saved} is not the delivered job's own ({why}); nothing was staged"
        )

    matter = str((env.get("matter") or {}).get("id") or "")
    if matter and matter != str(base.get("matter_id")):
        raise no("its envelope names another matter")
    keys = base.get("client_keys")
    spec = _read_json(saved / "units.json")
    if not isinstance(keys, list) or not isinstance(spec, dict):
        raise no("the clients cannot be compared")
    for u in units:
        surname = str((spec.get(u) or {}).get("surname") or "").strip().lower()
        if not surname or not any(surname in str(k) for k in keys):
            raise no(f"unit {u} is not one of the delivered job's clients")
    known = base.get("document_ids")
    try:
        lines = (saved / "raw_manifest.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        raise no("it has no record of the files it pulled") from None
    rows = [r for r in (_loads(x) for x in lines if x.strip()) if isinstance(r, dict)]
    ids = {str(r.get("id")) for r in rows}
    if base.get("hand_delivered"):
        hand_matches(rows, base.get("cited_sources"))
    if own:
        return
    recorded = set(map(str, known)) if isinstance(known, list) else set()
    if not ids or not recorded or len(ids & recorded) < FILES_SHARED * len(recorded):
        raise no("it does not hold the files the delivered job recorded reading")


def hand_matches(rows: list[dict[str, Any]], cited: Any) -> None:
    """A chronology SMD filed by hand is redone only from saved work that holds
    every source it cited, byte for byte (the row's ``cited_sources``): the
    saved work may be a different run than the one filed. Raises Refused
    (``redo_refused:hand_delivered``)."""
    want = {str(f): str(h) for files in (cited or {}).values() if isinstance(files, dict) for f, h in files.items()}
    have = {str(r.get("id")): str(r.get("sha256") or "") for r in rows if r.get("ok") is not False}
    if not isinstance(cited, dict) or not want or any(have.get(f) != h for f, h in want.items()):
        raise Refused(
            "redo_refused:hand_delivered: SMD filed this chronology by hand, and the saved work does not hold every "
            "source it cites as filed; nothing was staged"
        )


def _loads(line: str) -> Any:
    try:
        return json.loads(line)
    except ValueError:
        return None


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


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
    code-merged ones), the pre-incident verdicts reused and paid, counted
    with the keys the run uses (``redo_reuse``); every model-merged entry is
    new and is paid, and so is every short form. The entry audit reads each
    changed entry (``entry_reads_at_most``, an upper bound: its key is the
    exact request, built only at the run)."""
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
    """Reused and paid counts for the pre-incident filter over ``known``, keyed
    exactly as the run keys them, with ``source`` as the delivered work. The
    condense is always paid (``redo_reuse``)."""
    from types import SimpleNamespace

    from . import prompts, redo_reuse
    from .. import llm
    from ..stages import scope

    incident = str((env.get("incident") or {}).get("date") or "")
    named = next((x for x in env.get("units") or [] if isinstance(x, dict) and x.get("unit") == unit), {})
    joint = len(env.get("units") or []) > 1
    job = SimpleNamespace(incident_date=incident, injuries=env.get("injuries") or "", redo_of="estimate", joint=joint)
    sr = SimpleNamespace(
        job=job, unit=SimpleNamespace(unit=unit, **{k: named.get(k, "") for k in ("client_name", "surname")}),
        cfg=cfg, slug_dir=source, log=lambda *_: None,
    )  # fmt: skip
    entries = scope.split_entries(known.strip())
    judge = llm.model_for(cfg, "judgment")
    asked = redo_reuse.prompt_sha(prompts.load("filter-system", cfg))
    verdicts = redo_reuse.filter_verdicts(sr, prior=source)
    pre = [e for e in entries if e["iso"] < incident]
    keys = [redo_reuse.filter_key(e["text"], judge, str(job.injuries), asked) for e in pre]
    hit = sum(1 for k in keys if k in verdicts and keys.count(k) == 1)
    return {"preincident_verdicts_reused": hit, "preincident_verdicts_paid": len(pre) - hit}


def incident_dates(given: list[str]) -> list[str]:
    """``--incident-date`` values, each a real YYYY-MM-DD date. Raises Refused."""
    import datetime as _dt

    out = []
    for g in given:
        try:
            out.append(_dt.date.fromisoformat(g.strip()).isoformat())
        except ValueError:
            raise Refused(f"--incident-date {g!r} is not a YYYY-MM-DD date; nothing was staged or queued") from None
    return sorted(set(out))


def plan(
    d: Any,
    old: str,
    *,
    by: str,
    source: str,
    cap: float,
    envelope: str | None = None,
    convert: Any = None,
    work: str | None = None,
    staging: str | None = None,
    seat_factory: Any = None,
) -> dict[str, Any]:
    """The submit request, every check done before anything is staged. Raises Refused."""
    if not by.strip() or not source.strip():
        raise Refused("--by (who asked) and --source (why) are both required")
    if not (isinstance(cap, (int, float)) and cap > 0):
        raise Refused("--cap must be a positive number of dollars")
    with tempfile.TemporaryDirectory(prefix="redo-base-") as tmp:
        doc, base = filed_base(d, old, Path(tmp), seat_factory)
        try:
            pages = redo.measure(doc, convert=convert)
        except redo.Unmeasured as exc:
            raise Refused(
                f"the delivered document's pages could not be measured ({exc}); nothing was submitted"
            ) from exc
    env = old_envelope(d, old, envelope)
    saved = saved_work(d, old, work)
    units = units_of(env, saved)
    missing = [u for u in units if not (saved / "runs" / u / "clusters.md").is_file()]
    if not units or missing:
        raise Refused(
            f"the delivered job's saved work is not at {saved} (no assembled entries for {missing or 'any unit'}); "
            "pass a saved copy of its data/<slug>/ with --saved-work"
        )
    own = saved.resolve() == saved_work(d, old, None).resolve()
    check_saved_work(saved, units, base, env, own=own)
    gone = redo_seed.missing_refusal(saved)  # the dry run too: every file its data files name is there
    if gone is not None:
        raise Refused(gone)
    return {
        "work": {"source": str(saved), "units": units},
        "action": "medchron_job_submit",
        "envelope": {**env, "cap_usd": float(cap)},
        "redo": {
            "of": old,
            "by": by.strip(),
            "why": source.strip(),
            "pages_before": pages,
            "old_sha256": base["sha256"],
            # Unique to this run: the staged work's name (``redo_seed.staging``).
            "staging": staging or f"{old}-{secrets.token_hex(4)}",
        },
    }


def in_flight(d: Any, old: str) -> str | None:
    """A redo of ``old`` from the broker's recent jobs that is queued, running,
    held or delivered, or None. A FAILED redo is never judged here: whether it
    still blocks depends on the handled marks only the broker keeps (every
    earlier ``--handled``), so ``broker_check`` decides it."""
    rows = d.broker._request({"action": "medchron_job_status"}).get("jobs") or []
    live = [r for r in rows if isinstance(r, dict) and r.get("redo_of") == old and r.get("state") != "failed"]
    return str(live[0].get("id")) if live else None


def broker_check(d: Any, request: dict[str, Any]) -> None:
    """Every submit check the broker makes, without queueing (``redo.check_only``):
    among them that the delivered job's request email resolves in this seat's
    Inbox. Raises Refused with the broker's reason."""
    ask = {k: v for k, v in request.items() if k != "work"}
    resp = d.broker._request({**ask, "redo": {**request["redo"], "check_only": True}})
    if not resp.get("checked"):
        raise Refused(f"the broker would not queue the redo: {resp.get('reason')}; nothing was staged or queued")


def month_cents(d: Any) -> int:
    """SMD's spend this month by the broker's allowance (``cents_used``)."""
    got = d.broker.allowance().get("cents_used")
    if not isinstance(got, int) or isinstance(got, bool) or got < 0:
        raise Refused("the broker's allowance did not say this month's spend; nothing was staged or queued")
    return got


def submit(d: Any, request: dict[str, Any]) -> dict[str, Any]:
    """The broker's answer. Raises Refused when it did not queue the redo."""
    resp = d.broker._request({k: v for k, v in request.items() if k != "work"})
    if not resp.get("accepted"):
        raise Refused(f"the broker did not queue the redo: {resp.get('reason')}")
    return resp


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="jobs.medchron.redo_form", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("old_job_id", help="the delivered job to redo in the current form")
    ap.add_argument("--by", required=True, help="who asked for the redo")
    ap.add_argument("--source", required=True, help="why (the decision or message it rests on)")
    ap.add_argument("--cap", required=True, type=float, help="the redo's spend cap in dollars")
    ap.add_argument("--envelope", help="a saved copy of the old job's envelope.json (once its dir is wiped)")
    ap.add_argument("--saved-work", help="a saved copy of the old job's data/<slug>/ (once its dir is wiped)")
    ap.add_argument("--dry-run", action="store_true", help="measure, price at $0 and print; stage and submit nothing")
    ap.add_argument(
        "--handled",
        action="append",
        default=[],
        metavar="JOB_ID",
        help="a failed redo of this job that SMD has dealt with; the broker records the mark (repeatable)",
    )
    ap.add_argument(
        "--incident-date",
        action="append",
        default=[],
        metavar="YYYY-MM-DD",
        help="another incident the claim names; joins the delivered job's incident dates (repeatable)",
    )
    ap.add_argument(
        "--hold-before-file",
        action="store_true",
        help="render and review the redo, then hold it for SMD before it files (jobs.medchron.redo_release)",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    a = _parser().parse_args(argv)
    if os.geteuid() != 0:
        print("REFUSED: run as root on the seat (the broker takes a redo from root only)", file=sys.stderr)
        return 2
    from ..hand_delivery import daemon_env

    for k, v in daemon_env([n for n in ENV_NAMES if not os.environ.get(n)]).items():
        os.environ[k] = v
    from . import lane as lane_mod

    d = lane_mod.build()
    staged: Path | None = None
    queued = False
    try:
        request = plan(
            d,
            a.old_job_id,
            by=a.by,
            source=a.source,
            cap=a.cap,
            envelope=a.envelope,
            work=a.saved_work,
        )
        work = request["work"]
        if a.handled:
            request["redo"]["handled"] = list(a.handled)
        if a.incident_date:
            request["redo"]["incident_dates"] = incident_dates(a.incident_date)
        if a.hold_before_file:
            request["redo"]["hold_before_file"] = True
        from . import config as config_mod, redo_plan

        cfg = config_mod.load(d.firm_config)
        cents = month_cents(d)
        projection = redo_plan.project(Path(work["source"]), work["units"], cfg, a.cap, a.old_job_id, cents)
        if a.dry_run:
            est = estimate(Path(work["source"]), work["units"], cfg, old_envelope(d, a.old_job_id, a.envelope))
            out = {"dry_run": True, "request": request, "estimate": est, "projection": projection}
            print(json.dumps(out, indent=1))
            redo_plan.check(projection)
            broker_check(d, request)
            return 0
        redo_plan.check(projection)  # over the limit, or the pages would not cut into visits
        running = in_flight(d, a.old_job_id)
        if running is not None:
            raise Refused(f"job {running} already redoes job {a.old_job_id}; nothing was staged or queued")
        broker_check(d, request)  # the request email resolves, and every other submit check
        staged = redo_seed.staging(d.run_dir, request["redo"]["staging"])
        if staged.exists():
            raise Refused(f"{staged} is already staged; nothing was copied")
        redo_seed.stage(Path(work["source"]), staged, work["units"])
        print(json.dumps({"request": request}, indent=1))
        resp = submit(d, request)
        queued = True
    except redo_seed.SeedMissing as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    finally:
        # Whatever ended this before the broker queued it (a refusal, a broker
        # error, a crash, a stop) leaves no staged copy of the firm's records.
        if staged is not None and not queued:
            redo_seed.discard(staged)
    print(f"queued redo {resp.get('job_id')} of {a.old_job_id}; the daemon claims it on its next tick")
    return 0


__all__ = [
    "hand_matches",
    "ENV_NAMES",
    "broker_check",
    "month_cents",
    "estimate",
    "in_flight",
    "check_saved_work",
    "filed_base",
    "main",
    "old_envelope",
    "plan",
    "saved_work",
    "submit",
    "units_of",
]


if __name__ == "__main__":
    sys.exit(main())
