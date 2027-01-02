#!/usr/bin/env python3
"""Learning from misses: every request that did not end delivered clean is a
miss; its signature is its cause; one fix report per signature; closed by code
once the fix holds.

WHY (2026-12-02). Of 75 real discovery requests, 73 were finished by hand and
none was delivered clean. Each cause was found by a person reading the ledger,
and causes called fixed came back. The signature and its closed sub-code
vocabulary: ``bin/lib/miss_signature.py`` and
``operator/contracts/miss-signatures.yaml``. A signature whose code the
registry does not list is a NEW CAUSE, in its own report. A model is called
only by ``--history --classify on`` in the client's ops workspace
(``bin/lib/miss_classify.py``: it may only pick a registered sub or say
``new``, priced before any call, under a hard cap); the hourly run never calls
one.

Three modes:

``miss-collect.py`` (hourly, from ``operator/ops-machine/bin/ops-triage`` on
smd-ops). Reads each seat that has a client workspace
(``operator/ops-machine/workspaces.json``) through the runtime-read seam, takes
every miss it has not counted, and updates ``~/state/fixes/`` and the workspace
queue (``bin/lib/miss_channel.py``). Codes and ids only.

``miss-collect.py --history --ledger <audit.db> --census <rows.jsonl>
--key <key.jsonl> [--field role=key] [--files <matter-files.jsonl>]
[--hand-action <code>...] [--attribute] [--classify off|on|recorded --answers <file>
--cap-usd <n> --model <id>]`` (in the client's ops workspace). The proof over
saved history (``bin/lib/miss_history.py``), $0 unless ``--classify on``. No
seat access. Prints counts, signatures and census ids only.

``miss-collect.py --replay-argv <case dir>`` (in the workspace, from
``ops-case-replay``). Prints the registered replay's argv as JSON for the case's
``miss.json``; exit 4 when no replay covers its stage.

EXIT: 0 done (history: every bar and self-check passed); 1 a bar failed
(history) or a seat could not be read; 2 bad arguments or input; 3 a
self-check failed (the check could not fail, so its counts mean nothing);
4 no replay covers the case.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bin.lib import miss_attribute as ma
from bin.lib import miss_channel as ch
from bin.lib import miss_classify as mc
from bin.lib import miss_derive as md
from bin.lib import miss_history as mh
from bin.lib import miss_signature as ms
from document_deliverables.coordinator import limit
from bin.lib.seat_names import known_row
from bin.lib import miss_subs as mx
from bin.lib import work_health_revoked

EXIT_OK, EXIT_BAR, EXIT_ARGS, EXIT_SELFCHECK, EXIT_NO_REPLAY = 0, 1, 2, 3, 4
REPO = Path(__file__).resolve().parents[2]
WORKSPACES = REPO / "operator" / "ops-machine" / "workspaces.json"
#: The codes the 2026-12-02 history run found split; ``DERIVED`` says what code told apart.
SPLIT_CODES = ("stopped_by_smd", "audit_unrepaired", "lane_unproven")


def _fields(pairs: list[str]) -> dict[str, str]:
    out = dict(mh.FIELDS)
    for p in pairs:
        role, _, key = p.partition("=")
        if role not in out or not key:
            raise ValueError(f"--field takes role=key with a role of {sorted(out)}")
        out[role] = key
    return out


def _settings(args: argparse.Namespace) -> mc.Settings:
    return mc.Settings(args.classify, args.model, args.cap_usd, Path(args.answers) if args.answers else None)


def history(args: argparse.Namespace) -> int:
    reg = mh.with_census(ms.load(Path(args.registry)))
    requests = mh.read_census(Path(args.census), _fields(args.field))
    if args.key:
        requests = mh.read_key(Path(args.key), requests)
    rows = mh.read_ledger(Path(args.ledger))
    keys = workspace_keys(args.seat)  # the seats the ledger is from: their workspace kinds wait on purpose
    d = md.Deriver(reg, workspace_keys=keys).feed(rows)
    misses = d.misses()
    # A second, untouched derivation: the classifier writes subs onto ``misses``.
    live = md.Deriver(reg, workspace_keys=keys).feed(rows).misses()
    mh.adopt_kinds(requests, {j.task_id: j.kind for j in d.tasks.values()})
    files = mx.read_files(Path(args.files)) if args.files else None
    inferred = mx.hand_finishes(misses, d.facts(), files) if files is not None else []
    marked = mh.mark_hand_done(requests, set(args.hand_action))
    outcome = mc.classify(reg, [(m, d.why.get((m.task or m.request, m.code), "")) for m in misses], _settings(args))
    lines, bars_ok = mh.report(requests, misses + inferred, reg)
    live_line, live_ok = mh.live_bar(requests, live)
    lines.append(live_line)
    bars_ok = bars_ok and live_ok
    lines += mh.derived_lines(misses, SPLIT_CODES)
    lines += [f"HANDFINISH from_files={len(inferred)} from_census={marked}", outcome.line()]
    if args.attribute:
        lines += ma.attribute(
            reg,
            rows,
            requests,
            lambda dv, ms_: mx.hand_finishes(ms_, dv.facts(), files) if files is not None else [],
            keys,
        )
    checks, checks_ok = mh.self_check(requests, misses, reg)
    print("\n".join(lines + checks))
    if not checks_ok:
        return EXIT_SELFCHECK
    return EXIT_OK if bars_ok else EXIT_BAR


def replay_argv(args: argparse.Namespace) -> int:
    case = Path(args.replay_argv)
    doc = known_row(json.loads((case / "miss.json").read_text(encoding="utf-8")))  # ops-case-save says ``lane``
    m = ms.Miss(**{k: ms.clean(k, doc.get(k)) for k in ms.SIG_FIELDS})
    reg = ms.load(Path(args.registry)).replay_for(m)
    if reg is None:
        print(f"REPLAY_GAP {m.slug}")
        return EXIT_NO_REPLAY
    argv = ["-m", str(reg["module"]), str(case / "job")]
    if (case / "key.json").is_file():
        argv += ["--key", str(case / "key.json")]
    if m.stage and "*" not in (reg.get("stages") or []):
        argv += ["--stage", m.stage]
    print(json.dumps(argv))
    return EXIT_OK


def _seats(path: Path) -> list[str]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for ws in (doc.get("workspaces") or {}).values():
        app = str((ws or {}).get("seat_app") or "")
        if app.startswith("hermes-"):
            out.append(app[len("hermes-") :])
    return sorted(out)


def workspace_keys(slugs: list[str]) -> frozenset[str]:
    """The kind keys these seats' kind-proofs close FOR the firm's workspace (``taken_by: workrunner``): a task
    waiting at one waits for the workspace on purpose, never a miss."""
    root = work_health_revoked.CUSTOMERS
    return frozenset(k for s in slugs for k in work_health_revoked.revoked_keys(s, root))


def _seat_misses(slug: str, rows: list[dict], reg: ms.Registry, files: dict[str, str]) -> ch.Seat:
    """One seat's misses, with a hand finish inferred where its matter file feed is given."""
    # A task waiting at a kind the seat closed for the firm's workspace waits for it on purpose: no miss.
    workspace = workspace_keys([slug])
    d = md.Deriver(reg, workspace_keys=workspace).feed(rows)
    misses = d.misses()
    if slug in files:
        misses += mx.hand_finishes(misses, d.facts(), mx.read_files(Path(files[slug])))
    return ch.Seat(misses, d.passes(), d.latest)


def _seat_rows(slug: str, offline: dict[str, str], since: datetime) -> list[dict]:
    if slug in offline:
        return json.loads(Path(offline[slug]).read_text(encoding="utf-8"))
    from bin.lib import seam_pull
    from bin.lib import work_health_sources as src

    client = seam_pull.seam_client_from_env(slug)
    if client is None:
        raise RuntimeError("no runtime-read credential in this environment")
    return src.load_module("work_health_script", "work-health.py").read_ledger(client, since)


def _jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(path)


def collect(args: argparse.Namespace, now: Optional[datetime] = None) -> int:
    now = now or datetime.now(timezone.utc)
    state_dir = Path(args.state)
    state_dir.mkdir(parents=True, exist_ok=True)
    reg = ms.load(Path(args.registry))
    offline = dict(p.split("=", 1) for p in args.offline)
    files = dict(p.split("=", 1) for p in args.seat_files)
    seats: dict[str, ch.Seat] = {}
    unread = 0
    for slug in args.seat or _seats(Path(args.workspaces)):
        try:
            rows = _seat_rows(slug, offline, now - timedelta(days=args.lookback_days))
        except Exception as exc:  # noqa: BLE001 - an unreadable seat is said and fails the run, never read as no misses
            missing = f" {exc.name}" if isinstance(exc, ModuleNotFoundError) else ""
            print(f"UNREAD {slug} {type(exc).__name__}{missing}")
            unread += 1
            continue
        seats[slug] = _seat_misses(slug, rows, reg, files)
    state = ch.State.load(state_dir / "miss-seen.json")
    queue = _jsonl(state_dir / "miss-queue.jsonl")
    results = _jsonl(state_dir / "miss-results.jsonl")
    out = ch.run_once(seats, reg, ms.Git(Path(args.repo)), Path(args.fixes), state, queue, results, now)
    state.save(state_dir / "miss-seen.json")
    _write_jsonl(state_dir / "miss-queue.jsonl", queue)
    print("COLLECTED " + (" ".join(f"{k}={v}" for k, v in sorted(out.items())) or "nothing new"))
    return EXIT_BAR if unread or out.get("badfile") else EXIT_OK


def _parser() -> argparse.ArgumentParser:
    home = Path(os.environ.get("HOME", "."))
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--registry", default=str(ms.REGISTRY))
    ap.add_argument("--history", action="store_true")
    ap.add_argument("--ledger")
    ap.add_argument("--census")
    ap.add_argument("--key", "--hand-key", dest="key", help="the verified per-request key (jsonl)")
    ap.add_argument("--field", action="append", default=[], help="census role=key (roles: " + " ".join(mh.FIELDS) + ")")
    ap.add_argument("--files", help="history: the workspace's matter file events (jsonl: matter, at, ours)")
    ap.add_argument(
        "--hand-action",
        action="append",
        default=[],
        help="history: a census person_action code that means a person finished it by hand",
    )
    ap.add_argument(
        "--attribute",
        action="store_true",
        help="history: which collector change moved each cause (bin/lib/miss_attribute.py)",
    )
    ap.add_argument("--classify", choices=mc.MODES, default="off", help="history: the sub classifier (default off)")
    ap.add_argument("--answers", help="classifier recordings (prompt sha256 -> answer)")
    ap.add_argument("--cap-usd", type=float, default=limit.MISS_SORTER_LIMIT_USD, help="classifier hard spend cap")
    ap.add_argument("--model", default=mc.DEFAULT_MODEL)
    ap.add_argument("--replay-argv", metavar="CASE_DIR")
    ap.add_argument("--seat", action="append", default=[])
    ap.add_argument("--offline", action="append", default=[], help="slug=rows.json, instead of the seam")
    ap.add_argument("--seat-files", action="append", default=[], help="slug=matter-files.jsonl (hand finishes)")
    ap.add_argument("--workspaces", default=str(WORKSPACES))
    ap.add_argument("--state", default=str(home / "state"))
    ap.add_argument("--fixes", default=str(home / "state" / "fixes"))
    ap.add_argument("--repo", default=str(REPO))
    ap.add_argument("--lookback-days", type=int, default=7)
    return ap


def main(argv: Optional[list[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.history:
            if not (args.ledger and args.census):
                print("--history needs --ledger and --census", file=sys.stderr)
                return EXIT_ARGS
            return history(args)
        if args.replay_argv:
            return replay_argv(args)
        return collect(args)
    except (OSError, ValueError) as exc:
        print(f"miss-collect: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        return EXIT_ARGS


if __name__ == "__main__":
    raise SystemExit(main())
