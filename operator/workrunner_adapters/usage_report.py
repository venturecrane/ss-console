"""What each request's paid runs cost, read from its files on the workspace and sent to the firm's seat.

    python -m workrunner_adapters.usage_report --seat-app A --repo R [--home ~]
    python -m workrunner_adapters.usage_report --dry [--since YYYY-MM-DD] [--home ~]

The first is the firm's ``eight.report`` in workspaces.json: every look of the Supervisor and every Coordinator starts it
as it ends (operator/eight/plumbing/ready_made.py ``report``), and neither waits for it.

The seat keeps the firm's drafting costs and every rule about them (``workspace_broker/drafting_usage.py``); this
program only reads. For every request whose files are still here (``~/workrunner/<row>``) it builds one payload:

    {"request": id, "begun_at": utc, "ended": "" | how, "delivered": bool, "form": str, "change": str,
     "kinds": [the Library's kind of each document made], "counts": {files, duplicates, pages, scanned_pages},
     "runs": [{"run": "recipe-2", "step": str, "usd": x, "basis": reported | metered | limit,
               "models": {model: usd}, "at": utc it was started, "resumes": first run of the same work | "",
               "work_kind": the kind of work a ready-made run does, its entry's in workspaces.json | ""}]}

Ids, figures and code words only: never a name, a file's name or a document's words.

A RUN'S COST is what its result says (``reported``); for a chronology recipe whose own runner state is still here, what
that shows was paid (``metered``), since one killed outright is settled at more; and for a run that left no result, or
was settled at its whole limit, that limit (``limit``), which the seat never bills. A run with no result yet, of a
request that is still open, is left out until it has one. Its STEP comes from the record's ``steps``, and for a run not
yet written there it is the step the open request is at; a request begun before that map was kept has "not recorded".

A request that no paid run was begun for is not told while it is open: the seat takes one it is told of as begun, and
one that waits for the firm's yes to its cost is not.

SENDING (:func:`send`). Every request whose payload is not the one the seat last took goes in one call; what was taken
is kept as hashes in ``~/state/monitor/usage-sent.json``, beside the requests' records. A call that is missed is made
up by the next, and SMD is told once when none got through for six hours. ``--dry`` prints the payloads and needs no seat.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eight.plumbing import cost, ops, ready_made, seat
from eight.plumbing.thread import ROW_ID, read_json, whole
from eight.record import Place, Record, page
from workrunner_adapters import prepare_reads, row_recipe, side_run
from workrunner_adapters.lead_spend import by_model

NOT_RECORDED = "not recorded"
REPORTED, METERED, LIMIT = "reported", "metered", "limit"
SENT, LOCK = "usage-sent.json", "usage-sent.lock"
#: What an older seat answers to a call it does not have (``tasks.handover_seat``): not yet, not a fault.
NOT_YET = "usage"
#: SMD is told once changes have gone unsent this long.
OVERDUE_S, OVERDUE_CODE = 6 * 3600.0, "usage_not_reported"

_RUN = re.compile(r"([a-z][a-z0-9_]*)-(\d+)\.(?:given|json)")
#: The run whose cost its own runner keeps, and the ones that settle a run killed outright at its whole limit.
RECIPE = "recipe"
SETTLED_AT_LIMIT = ("prepare", RECIPE)
Payload = dict[str, Any]


# ---- one run -----------------------------------------------------------------------------------------------


def _utc(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _amount(value: float | None) -> float | None:
    """NaN and a minus are no amounts."""
    return value if value is not None and 0 <= value < math.inf else None


def _limit(given: Path) -> float:
    try:
        return _amount(side_run.limit(given)) or 0.0
    except (OSError, ValueError):
        return 0.0


def _said_by(result: Path) -> dict[str, float]:
    """An agent's own split of its cost by model (``modelUsage``); {} for a result that carries none."""
    out: dict[str, float] = {}
    for line in result.read_text(encoding="utf-8", errors="replace").splitlines() if result.is_file() else ():
        try:
            used = json.loads(line).get("modelUsage") if line.startswith("{") else None
            for model, use in (used or {}).items():
                out[model] = out.get(model, 0.0) + float(use["costUSD"])
        except (ValueError, KeyError, TypeError, AttributeError):
            return {}
    return out


def _split(shares: dict[str, float], usd: float) -> dict[str, float]:
    """A run's cost by model, in the shares its calls had, so that it adds up to what the run cost."""
    total = sum(shares.values())
    if not total or _amount(total) is None:
        return {NOT_RECORDED: usd} if usd else {}
    return {model: round(usd * share / total, 6) for model, share in sorted(shares.items()) if share}


def _recipe_paid(home: Path, run: str) -> float | None:
    """What a recipe's own runner state shows it paid since it began, None once that is gone. ``row_recipe.spent_usd``
    opens the state to write (it brings an older one up to date); this only reads, with the same question."""
    states = sorted((prepare_reads.matter_side(home) / row_recipe.FOLDER / run / "state").glob("*/state.db"))
    if not states:
        return None
    paid = 0
    try:
        for state in states:
            conn = sqlite3.connect(f"file:{state}?mode=ro", uri=True, timeout=5.0)
            try:
                paid += int(conn.execute(row_recipe.METERED).fetchone()[0])
            finally:
                conn.close()
    except sqlite3.Error:
        return None
    return max(0.0, paid / 1_000_000 - _resumed(home, run)[1])


def _resumed(home: Path, run: str) -> tuple[str, float]:
    """The run whose work this one went on with, "" for none, and what had been paid by then."""
    got = read_json(home / row_recipe.FOLDER / run / row_recipe.RESUME, {})
    try:
        origin, before = str(got["origin"]), float(got["paid_before"])
    except (KeyError, TypeError, ValueError):
        return "", 0.0
    return ("" if origin == run else origin), before


def _cost(home: Path, kind: str, run: str, is_open: bool) -> tuple[float, str] | None:
    """A run's cost and how it is known; None while the run goes on."""
    given, result = (home / prepare_reads.RUNS / f"{run}{end}" for end in (".given", ".json"))
    if kind == RECIPE and (paid := _recipe_paid(home, run)) is not None:
        return paid, METERED
    usd = _amount(prepare_reads.spent_on_file(result))
    if usd is None:
        return None if is_open and not result.exists() else (_limit(given), LIMIT)
    ending = home / row_recipe.FOLDER / run / row_recipe.ENDING
    ended = kind == RECIPE and ending.is_file() and ending.read_text(encoding="utf-8").startswith("done ")
    if kind in SETTLED_AT_LIMIT and usd and given.is_file() and not ended and abs(usd - _limit(given)) < 1e-6:
        return usd, LIMIT
    return usd, REPORTED


def _models(home: Path, kind: str, run: str) -> dict[str, float]:
    """The shares of a run's cost its models had: an agent's own words, else the calls its program wrote down. One
    ledger may hold the calls of several runs of a kind; each is then split as they all were."""
    runs, side = home / prepare_reads.RUNS, prepare_reads.matter_side(home)
    if said := _said_by(runs / f"{run}.json"):
        return said
    if kind == RECIPE:
        found = sorted((side / row_recipe.FOLDER / run).rglob("usage-ledger.jsonl"))
    else:
        one = {"prepare": side / prepare_reads.WORK / "usage-ledger.jsonl", "verify": runs / "verify-usage.jsonl"}
        found = [p for p in (one.get(kind),) if p and p.is_file()]
    return by_model(found)


def runs_of(home: Path, steps: dict[str, Any], is_open: bool, now: str = "",
            does: dict[str, str] | None = None) -> list[Payload]:  # fmt: skip
    """``now``: the step of a run ``steps`` does not name. ``does``: the kind of work of each ready-made run."""
    at = home / prepare_reads.RUNS
    named = {(m[1], int(m[2])) for p in (at.iterdir() if at.is_dir() else ()) if (m := _RUN.fullmatch(p.name))}
    out = []
    for kind, n in sorted(named):
        run = f"{kind}-{n}"
        if (paid := _cost(home, kind, run, is_open)) is None:
            continue
        usd, basis = round(paid[0], 6), paid[1]
        began = next(p for p in (at / f"{run}.given", at / f"{run}.json") if p.exists()).stat().st_mtime
        resumes = _resumed(home, run)[0] if kind == RECIPE else ""
        out.append({"run": run, "step": str(steps.get(run) or now or NOT_RECORDED), "usd": usd, "basis": basis,
                    "models": _split(_models(home, kind, run), usd), "at": _utc(began), "resumes": resumes,
                    "work_kind": (does or {}).get(kind, "")})  # fmt: skip
    return out


# ---- one request -------------------------------------------------------------------------------------------


def counts_of(home: Path) -> dict[str, int | None]:
    """What of the matter was read: its files, the exact duplicates set aside, the pages, and the pages with no text of
    their own (scans). None for one that is not on record. The prepared index lists no scans, and the manifest that does
    goes with the matter's files when the request is delivered: the seat keeps what it was told before."""
    from workrunner_adapters import chron_records

    out: dict[str, int | None] = dict.fromkeys(("files", "duplicates", "pages", "scanned_pages"))
    side = prepare_reads.matter_side(home)
    for path in (prepare_reads.records_dir(home) / chron_records.MANIFEST,
                 *sorted((side / row_recipe.FOLDER).rglob(chron_records.MANIFEST), reverse=True)):  # fmt: skip
        try:
            n = chron_records.counts_of(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        out.update(files=n["files"], duplicates=n["duplicates"], pages=n["pages"], scanned_pages=n["image_pages"])
        break
    index = read_json(home / prepare_reads.PREPARED / prepare_reads.INDEX, {})
    files = index.get("files") if isinstance(index, dict) else None
    if files:  # what the request's own agents could read, the emails and Word files too
        own = [f for f in files if not f.get("duplicate_of")]
        read = [len(f.get("read") or []) for f in own]
        out.update(files=sum(1 for n in read if n), duplicates=len(files) - len(own), pages=sum(read))
    return out


def kinds_of_work(place: Place) -> dict[str, str]:
    """The kind of work each of the firm's ready-made runs does, by the run's name."""
    entries = ready_made.declared(cost.settings(place.repo, place.seat_app))
    return {name: str(entry.get("work_kind") or "") for name, entry in entries.items()}


def payload_of(place: Place, row: str) -> Payload | None:
    """One request as the seat keeps it; None when it has neither a record nor a paid run, or has not begun."""
    rec = Record(place, row)  # reads its state, and takes nothing
    recorded = (rec.dir / "state.json").is_file()
    if not recorded and not (rec.home / prepare_reads.RUNS).is_dir():
        return None
    delivered, state = rec.home / "delivered.json", rec.state
    ended = str(state.get("ended") or "") if recorded else "no record"
    is_open, steps = not ended and not delivered.is_file(), state.get("steps")
    if is_open and not any((rec.home / prepare_reads.RUNS).glob("*-*.*")):
        return None  # not begun, or its seat holds it for the firm's yes
    now = str(state.get("step") or "") if is_open and steps is not None else ""
    runs = runs_of(rec.home, steps or {}, is_open, now, kinds_of_work(place))
    result = rec.result()
    files = [f for f in result.get("files") or [] if isinstance(f, dict)]
    begun = float(state["opened"]) if recorded else (rec.home / prepare_reads.RUNS).stat().st_mtime
    first = min([_utc(begun), *(r["at"] for r in runs)])
    form = read_json(rec.home / "saves" / "record-sent.json", {}).get("form") or result.get("form")
    return {
        "request": row,
        "begun_at": first,
        "ended": ended,
        "delivered": delivered.is_file(),
        "form": str(form or ""),
        "change": str(state.get("change") or ""),
        "kinds": sorted({str(f["kind"])[:60] for f in files if f.get("kind")}),
        "counts": counts_of(rec.home),
        "runs": runs,
    }


def changed_at(place: Place, row: str) -> float:
    """When the request's record or one of its paid runs last changed; 0 when it has neither."""
    runs = place.home / "workrunner" / row / prepare_reads.RUNS
    found = [
        place.home / "state" / "monitor" / "eight" / row / "state.json",
        *(runs.glob("*") if runs.is_dir() else ()),
    ]
    return max((p.stat().st_mtime for p in found if p.is_file()), default=0.0)


def payloads(place: Place, since: float = 0.0) -> list[Payload]:
    """Every request whose files are here and that has a record or a paid run. One that cannot be read is said and left
    out: it never keeps the others from being told."""
    homes = place.home / "workrunner"
    out = []
    for row in sorted(p.name for p in homes.iterdir() if ROW_ID.fullmatch(p.name)) if homes.is_dir() else ():
        try:
            if changed_at(place, row) >= since and (one := payload_of(place, row)):
                out.append(one)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            print(f"USAGE {row} unread {type(exc).__name__}", file=sys.stderr)
    return out


# ---- sending -----------------------------------------------------------------------------------------------


def digest(payload: Payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def send(place: Place, call: Callable[[list[Payload]], dict[str, Any]], now: float | None = None) -> str:
    """Every changed request in one ``call``, and what came of it in a word: ``nothing_new``, ``sent <n>``, ``not_yet``
    (an older seat), ``unsent`` (it will be made up), ``overdue`` (unsent for :data:`OVERDUE_S`, said once) or ``another`` (one is
    being sent: two at once could leave the seat with the older of two payloads). ``call`` is the seat's answer:
    ``{"ok", "kept", "unknown", "refused"}``, ids each. Never raises for a seat that cannot be reached."""
    at = place.home / "state" / "monitor"
    at.mkdir(parents=True, exist_ok=True)
    with (at / LOCK).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return "another"
        return _send(place, at / SENT, call, time.time() if now is None else now)


def _send(place: Place, kept_at: Path, call: Callable[[list[Payload]], dict[str, Any]], now: float) -> str:
    kept = read_json(kept_at, {})
    sent = dict(kept.get("sent") or {}) if isinstance(kept, dict) else {}
    waiting = kept.get("unsent_since") if isinstance(kept, dict) else None
    found = {p["request"]: p for p in payloads(place)}
    new = {row: digest(p) for row, p in found.items() if sent.get(row) != digest(p)}
    if not new:
        if waiting:
            whole(kept_at, json.dumps({"sent": sent, "unsent_since": None}, sort_keys=True))
        return "nothing_new"
    try:
        got = call([found[row] for row in new])
    except Exception as exc:  # noqa: BLE001 - whatever kept the seat from answering, the next look sends it
        got = {"ok": False, "error": type(exc).__name__}
    if not got.get("ok"):
        if got.get("error") == NOT_YET:
            return "not_yet"
        since, told = waiting or now, bool(waiting and kept.get("told"))
        late = now - since >= OVERDUE_S
        whole(kept_at, json.dumps({"sent": sent, "unsent_since": since, "told": late}, sort_keys=True))
        return "overdue" if late and not told else "unsent"
    # A request the seat does not know, or whose payload it refuses, is answered: sent again only when it changes.
    here = {row: old for row, old in sent.items() if (place.home / "workrunner" / row).is_dir()}
    whole(kept_at, json.dumps({"sent": here | new, "unsent_since": None}, sort_keys=True))
    return f"sent {len(new)}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.usage_report")
    ap.add_argument("--dry", action="store_true", help="print the payloads and send nothing")
    ap.add_argument("--since", default="", help="only requests changed since this day (UTC), YYYY-MM-DD")
    ap.add_argument("--seat-app", default="", help="the firm's seat, hermes-<slug>; needed to send")
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    ap.add_argument("--home", type=Path, default=Path(os.path.expanduser("~")))
    a = ap.parse_args(argv)
    place = Place(a.repo, a.seat_app, "", a.home)
    if not a.dry:
        if not a.seat_app:
            print("USAGE not sent: --seat-app names the seat to send to; --dry sends nothing", file=sys.stderr)
            return 2
        said = send(place, lambda found: ops.usage_report(seat.open_seat(a.seat_app, a.repo, a.home), requests=found))
        if said == "overdue":
            page(f"monitor {OVERDUE_CODE}")
        if said not in ("nothing_new", "not_yet", "another"):
            print(f"USAGE {said}")
        return 0
    since = datetime.fromisoformat(a.since).replace(tzinfo=timezone.utc).timestamp() if a.since else 0.0
    print(json.dumps({"requests": payloads(place, since)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
