"""The library keeper's reader pass: a sample of the firm's Word papers read ahead of any request, each judged by
one agent run as finished or not, whose, and of what kind, and the kinds the firm files counted (2026-12-22).

OFF unless this workspace's workspaces.json entry names its cap, a finite positive number of dollars:

    "workrunner": {"stock_reader": {"first_fill_max_usd": N}}

Absent, zero, a string, a boolean or an infinity is off: it never launches. The reader is the FIRST FILL only,
never a recurring run (Captain, 2026-12-22: an established firm rarely invents a kind of paper; upkeep is the
lead's find and keep at request time, row_examples.py). ``first_fill_max_usd`` caps the lifetime total kept in
the keeper's ``reader.json``; one pass is given at most :data:`PASS_MAX_USD` of it. Both stages read only files
saved within the last ``recent_months`` (default :data:`RECENT_MONTHS`; :func:`recent`): the firm's current
papers, not its whole history. Once that total is reached,
or both stages (stock_sample.py) have nothing left to read, ``reader.json`` is marked ``first_fill_done`` and the
reader never launches again. A ``reader.json`` that cannot be read refuses the pass (``state_unreadable``): spend
is never reset to nothing.

A pass runs under its own lock, only when nothing else runs on the workspace (:func:`others_running`: a lead, a
task, a workspace run or any claude in print mode; a hand-work session left open is not the firm's work, and
another reader invocation is settled by the lock, never yielded to), and yields if one starts. One ``stock_keeper reader`` invocation runs passes back to back
(:func:`tick`) while each ends ``ran`` and one more, at the last pass's pull and apply seconds and the model's wall
limit, still ends inside :data:`TICK_S`; every pass makes all of its own checks before it launches. A pass
reads at most :data:`stock_sample.PASS_MAX` papers chosen by code (stock_sample.py: by name signature, owner and
date, never everything) and pulls them through the seat into ``library-keeper/candidates/``, :data:`PULL_AT_ONCE`
matters side by side. Code writes the
prompt (stock_reader_answer.prompt: the brief, the pass, the kinds the library holds, the roster, and every
paper's extract under an opaque id) to ``candidates/prompt.md``. ONE model call with no tools, no settings and an
empty working folder (stock_reader_launch.py) reads it on standard input, on the ops claude shim and the client's
metered key with no seat token, the model ``stock:reader`` (packs/law_ca/documents/models.toml) and
``--max-budget-usd`` what one pass may spend; its JSON result goes to ``candidates/run.json``. The model returns
one JSON document; code validates it and acts on each item itself (stock_reader_answer.apply, library_find.keep:
the exact checks, the comparison form, the caps, the lock, the seat's stock verb). Nothing the model writes is
run. Before a real launch the installed CLI's help must name every flag the call needs (``cli_flags_missing``).

Spend: the run's ``total_cost_usd``, or all it was given when that cannot be read. Each charge is also a line in
``~ops/state/library-reader-spend.jsonl`` (:data:`SPEND`: amounts and times only), outside the keeper's folder,
so a rebuilt keeper cache keeps its spend; the larger of the two totals rules, and a keeper that shows the reader
ran with no spend record anywhere launches nothing (``spend_record_missing``). A pass marks itself running in
``reader.json`` before it launches; one found still marked (the workspace stopped under it) is charged its whole
budget once, and nothing is launched in that tick. A run past :data:`WALL_S`, or one that must yield, is sent
SIGTERM and, :data:`GRACE_S` later, SIGKILL. An answer that is not the one JSON object is ``bad_answer``: charged,
nothing applied.

What is cached, per file id and version: stock_reader_answer.py. A file the seat's image is behind for is passed
over for :data:`BEHIND_S`; a file the seat refuses or does not hold is tried :data:`MAX_TRIES` times, one it
answers with an error of its own :data:`SEAT_ERROR_TRIES` times (``unread_seat_error``); a pass whose pull gave
nothing marks nothing. A file a pass reads and settles nothing about is read at most twice, and a run that errs at
$0 twice in a row stalls the reader until its code changes (stock_reader_bounds.py). The pass's folder (the papers,
the prompt, the answer, the run's standard error) is emptied as soon as the pass holds its lock and on every
ending.

Lines for the hourly triage: ``STOCKREADER off | first_fill_done <capped|nothing_left> <spent> | skipped <why> |
state_unreadable | spend_record_missing | spend_record_unwritable | charged_unfinished <usd> | stalled <code> | none <why> |
<bad_answer|run_error> <spent> [left_out <n>] | ran <stage> <acted> <kept> <spent> [dropped <n>] [left_out <n>] |
limit <wall|yielded> <spent>``.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import math
import os
import secrets
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from document_deliverables.library.keeper import library_find as F
from document_deliverables.library.keeper import stock_keeper_state as S
from document_deliverables.library.keeper import stock_reader_answer as A
from document_deliverables.library.keeper import stock_reader_bounds as B
from document_deliverables.library.keeper import stock_reader_launch as L
from document_deliverables.library.keeper import stock_sample as Z
from document_deliverables.library.keeper.stock_reader_answer import cacheable
from document_deliverables.library.keeper.stock_reader_launch import launch

SWITCH = "stock_reader"
STATE = "reader.json"
#: The wall-clock limit on one reader run, and how long a run sent SIGTERM has before SIGKILL.
WALL_S = 1800
GRACE_S = 30
WATCH_EVERY_S = 10
#: A file the seat could not give is tried this many times, then passed over at its version.
MAX_TRIES = 3
#: A file whose kind the seat's image does not take yet is not read again for this long.
BEHIND_S = 86400
#: The most one pass may spend of the first fill's cap (a pass stopped under it is charged this, not the cap).
PASS_MAX_USD = 3.0
#: How far back the reader looks by default, in months, and the most a workspace may set.
RECENT_MONTHS = 24
MONTHS_MAX = 240
MODEL_KEY = "stock:reader"
SPEND = Path.home() / "state" / "library-reader-spend.jsonl"
#: A file the seat answered with an error of its own (a 5xx, a busy or full seat) is passed this many times, then
#: left unread (``unread_seat_error``).
SEAT_ERROR_TRIES = 6
BRIEF = Path(__file__).resolve().parent / "stock-brief.md"
#: A pass with less than this left of the cap is not launched: the fill is done, capped.
MIN_PASS_USD = 1.0
#: How long one hourly invocation may run passes back to back (:func:`tick`): a pass begins only while one more,
#: its pull, model and apply, still ends inside this, so the invocation ends before the next hourly one starts.
TICK_S = 3300
#: How many matters' files one pass pulls side by side. Two, the workspace's own bound on its heaviest reads of one
#: live seat (seat/wire/case_turn.py: four at once stalled it, 2026-12-16); the reader runs only when nothing else does.
PULL_AT_ONCE = 2
#: The last pass's seconds per step, numbers only, in ``reader.json`` (:func:`_read`).
STEP_S = "last_pass_s"
#: The pull and apply seconds one more pass is given when no pass has recorded them (:func:`next_pass_s`).
NO_RECORD_S = 600


def _usd(value: Any) -> float | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0
    return float(value) if ok else None


def settings(repo: Path, seat_app: str) -> dict[str, Any]:
    """This workspace's ``workrunner.stock_reader`` entry, or {}."""
    try:
        doc = json.loads((repo / "operator" / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    for entry in (doc.get("workspaces") or {}).values() if isinstance(doc, dict) else ():
        if isinstance(entry, dict) and entry.get("seat_app") == seat_app:
            got = (entry.get("workrunner") or {}).get(SWITCH)
            return got if isinstance(got, dict) else {}
    return {}


def caps(repo: Path, seat_app: str) -> float | None:
    """The first fill's cap in dollars, or None: off."""
    return _usd(settings(repo, seat_app).get("first_fill_max_usd"))


def pass_files(repo: Path, seat_app: str) -> int:
    """How many papers one pass reads (``pass_files``, 1 to stock_reader_answer.PASS_FILES_MAX: what fits the
    message), else stock_sample.PASS_MAX; a setting above it is not taken."""
    got = settings(repo, seat_app).get("pass_files")
    if isinstance(got, int) and not isinstance(got, bool) and 1 <= got <= A.PASS_FILES_MAX:
        return got
    return Z.PASS_MAX


def recent_months(repo: Path, seat_app: str) -> int:
    """How far back the reader looks (``recent_months``, a whole number from 1 to :data:`MONTHS_MAX`), else
    :data:`RECENT_MONTHS`."""
    got = settings(repo, seat_app).get("recent_months")
    if isinstance(got, int) and not isinstance(got, bool) and 1 <= got <= MONTHS_MAX:
        return got
    return RECENT_MONTHS


def _spent(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def state(keeper: Path, now: float) -> dict[str, Any] | None:
    """The pass's state; None when the file is there and cannot be read."""
    path = keeper / STATE
    try:
        got = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or not _spent(got.get("lifetime_usd", 0)):
        return None
    if not all(isinstance(got.get(k, {}), dict) for k in ("judged", "behind", "tries", "seat_errors", "no_example",
                                                          "named", "answer_tries")):  # fmt: skip
        return None
    del now  # kept in the signature: the callers' clock, for the seat-behind window
    ledger = spent_total()
    if ledger is None:
        return None
    base = {"judged": {}, "behind": {}, "tries": {}, "seat_errors": {}, "no_example": {}, "named": {}, "answer_tries": {},
            **got}  # fmt: skip
    return {**base, "lifetime_usd": max(float(got.get("lifetime_usd") or 0.0), ledger)}


#: The state's list of charges the spend file could not take (:func:`unwritten`).
UNWRITTEN = "spend_unwritten"
#: A launch's stop when its process never began (stock_reader_launch.launch).
NOT_STARTED = "not_started"


def spend_file() -> Path:
    """The reader's spend, one line per charge (amounts and times only), OUTSIDE the keeper's folder, so a rebuild
    of the keeper's cache never takes the spend with it (``~ops/state/library-reader-spend.jsonl``)."""
    return SPEND


def spent_total() -> float | None:
    """The spend file's total, 0.0 when there is none; None when it is there and cannot be read."""
    path = spend_file()
    if not path.exists():
        return 0.0
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    total = 0.0
    for line in lines:
        with contextlib.suppress(ValueError, AttributeError, TypeError):
            usd = json.loads(line).get("usd")
            total += float(usd) if _spent(usd) else 0.0
    return total


def spend_missing(keeper: Path) -> bool:
    """The keeper shows the reader ran (its verdicts, or examples it kept) and no spend record is anywhere: the
    spend cannot be known, so nothing is launched (``spend_record_missing``)."""
    raw = S.read_json(keeper / STATE, {})
    raw = raw if isinstance(raw, dict) else {}
    if spend_file().exists() or float(raw.get("lifetime_usd") or 0) > 0:
        return False
    kept = S.read_json(keeper / F.KEPT, {})
    by_reader = isinstance(kept, dict) and any(isinstance(k, dict) and k.get("by") == "reader" for k in kept.values())
    return bool(raw.get("judged")) or by_reader


def _update(keeper: Path, now: float, change: Callable[[dict[str, Any]], None]) -> bool:
    """``change`` applied to the state under the verbs' lock; False when the state cannot be read."""
    with F._kept_lock(keeper):
        st = state(keeper, now)
        if st is None:
            return False
        change(st)
        S.write_json(keeper / STATE, st)
        return True


def charge(keeper: Path, now: float, usd: float, floor: float = 0.0) -> None:
    """``usd`` added to the lifetime total, never below ``floor``: the total read before the run launched, so a
    run that lowered the file is still charged from where it was."""

    def add(st: dict[str, Any]) -> None:
        st["lifetime_usd"] = max(float(st["lifetime_usd"]), floor) + usd
        st.pop("running", None)

    _update(keeper, now, add)  # first, so the total it raises is read before this charge is in the spend file
    if not _record(now, usd):  # never suppressed: the next pass launches nothing until the line is written
        _update(keeper, now, lambda st: st.setdefault(UNWRITTEN, []).append({"at": int(now), "usd": round(usd, 6)}))


def _record(now: float, usd: float) -> bool:
    """One charge appended to the spend file; False when it could not be written."""
    try:
        path = spend_file()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": int(now), "usd": round(usd, 6)}) + "\n")
    except OSError:
        return False
    return True


def unwritten(keeper: Path, now: float, st: dict[str, Any]) -> bool:
    """True while a charge the spend file could not take is still unwritten: each is written again first, and
    the pass launches nothing until all are (``spend_record_unwritable``)."""
    owed = [o for o in st.get(UNWRITTEN) or [] if isinstance(o, dict)]
    if not owed:
        return False
    if not all(_record(float(o.get("at") or now), _usd(o.get("usd")) or 0.0) for o in owed):
        return True
    _update(keeper, now, lambda s: s.pop(UNWRITTEN, None))
    return False


def owed(spent: float | None, stop: str, budget: float, out: Path) -> float:
    """What a run is charged: a stopped run (wall, yield, kill, crash) all it was given or what it reported if
    more, unless it never began (``not_started`` and no output at all); a run that ended on its own what it
    reported, or all it was given when that cannot be read."""
    if stop == NOT_STARTED and not any(_size(p) for p in (out, out.with_name("run.err"))):
        return 0.0
    if stop:
        return max(spent or 0.0, budget)
    return budget if spent is None else spent


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def left(st: dict[str, Any], cap: float) -> float:
    return max(0.0, cap - float(st["lifetime_usd"]))


def finish(keeper: Path, now: float, why: str) -> str:
    """The first fill marked done: the reader never launches again (module doc)."""
    _update(keeper, now, lambda s: s.update(first_fill_done={"why": why, "at": int(now)}))
    st = state(keeper, now) or {"lifetime_usd": 0.0}
    return f"STOCKREADER first_fill_done {why} {float(st['lifetime_usd']):.2f}"


def lead_alive(home: Path = Path.home()) -> bool:
    """A lead runs: one of bin/ops-supervisor's lead pid files names a live process."""
    for pid_file in (home / "state" / "monitor").glob("lead-*/pid"):
        try:
            os.kill(int(pid_file.read_text().split()[0]), 0)
            return True
        except (OSError, ValueError, IndexError):
            continue
    return False


def _ps() -> str:
    return subprocess.run(["ps", "-axww", "-o", "pgid=,args="], capture_output=True, text=True, check=False,
                          timeout=10).stdout  # fmt: skip


#: The words that put claude in print mode: how every run the firm's work starts is made (ops-supervisor's lead,
#: the workspace's agents, a task's model call), never an interactive session.
PRINT_FLAGS = frozenset({"-p", "--print"})


def others_running(home: Path = Path.home(), ps: Callable[[], str] = _ps, mine: int | None = None) -> bool:
    """The firm's own work under way: a live lead, any task (``ops-job``, which runs a lead's ``claude -p`` and every
    task), a workspace run, or a claude in print mode (:data:`PRINT_FLAGS`); or the processes cannot be listed
    (never read as "nothing runs"). A claude in no task and not in print mode is a hand-work or other interactive
    session, open or finished and left open: not the firm's work, so it never makes the reader yield. Told by how
    each process was started, never by a session's name. ``mine``: the reader run's own process group, which is not
    another. Another ``stock_keeper reader`` invocation is not other work: the pass lock settles readers against
    each other (a second one ends ``skipped reader_running`` and launches nothing), so the next hourly invocation
    never makes a running pass yield and be charged its budget. Its model run, were it ever to start one, is a
    claude in print mode like any other. Read before a launch and by the launch's watch (stock_reader_launch)."""
    if lead_alive(home):
        return True
    try:
        listing = ps()
    except (OSError, subprocess.SubprocessError):
        return True
    if not listing.strip():
        return True
    for line in listing.splitlines():
        pgid, _, args = line.strip().partition(" ")
        if mine is not None and pgid == str(mine) or pgid == str(os.getpgrp()):
            continue  # the reader's own run, and the reader's own process group
        words = args.split()
        # any task, ops-job itself or as its shell's script
        task = any(os.path.basename(w) == "ops-job" for w in words[:2])
        if task or "ops-coordinator-run" in args:
            return True
        claude = any(os.path.basename(w) == "claude" for w in words[:2])  # claude, or the shim as a shell's script
        if claude and PRINT_FLAGS & set(words):
            return True
    return False


@contextlib.contextmanager
def _pass_lock(keeper: Path) -> Iterator[bool]:
    keeper.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(keeper / ".reader.lock", "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def _tag(c: dict[str, Any]) -> str:
    return f"{c['id']}|{c.get('versionId') or ''}"


def _behind(st: dict[str, Any], now: float) -> set[str]:
    """The file ids passed over while the seat is behind (the judged ones the plan leaves out itself)."""
    return {t.split("|", 1)[0] for t, at in st["behind"].items() if now - float(at or 0) < BEHIND_S}


def _plan(keeper: Path, rows: list[dict[str, Any]], st: dict[str, Any], now: float,
          limit: int | None = Z.PASS_MAX) -> tuple[str, list[dict[str, Any]]]:  # fmt: skip
    no_example = A.excluded(st.get("no_example") or {})
    return Z.plan(keeper, rows, st.get("judged") or {}, no_example, _behind(st, now), limit)


def gather(seat: Any, seat_stock: Any, keeper: Path, st: dict[str, Any], now: float,
           months: int = RECENT_MONTHS, limit: int = Z.PASS_MAX) -> tuple[dict[str, Any], str]:  # fmt: skip
    """(the candidates pulled, '' or why none), the stage in each candidate. A file the seat answered for and
    could not give is tried again up to :data:`MAX_TRIES`; one the seat never answered for is not marked."""
    held, _c, _s, why = F._held(seat_stock, keeper)
    if why:
        return {}, why
    rows, why = F.candidates(keeper, held, None, limit=10**6)
    if why:
        return {}, why
    rows = Z.recent(rows, months, now)
    if not rows:
        return {}, "no_recent"  # nothing dated to plan from is never "done"
    stage, picks = _plan(keeper, rows, {"behind": {}, **st}, now, limit)
    if not picks:
        _s, waiting = _plan(keeper, rows, {**st, "behind": {}}, now, limit=1)
        return {}, "seat_behind" if waiting else "nothing_left"  # files the seat is behind for are not "done"
    refused: set[str] = set()
    errors: set[str] = set()
    got = F.pull(seat, picks, keeper / F.CANDIDATES, refused, errors, at_once=PULL_AT_ONCE)
    sig = Z.signatures(rows)

    def tried(s: dict[str, Any]) -> None:
        for r in picks:
            if str(r["id"]) in refused:
                n = s["tries"][_tag(r)] = int(s["tries"].get(_tag(r)) or 0) + 1
                if n >= MAX_TRIES:
                    s["judged"][_tag(r)] = {"said": "unread", "kind": "", "at": int(now)}
            elif str(r["id"]) in errors:  # the seat's own error: its own count, so it cannot repeat forever
                n = s["seat_errors"][_tag(r)] = int(s["seat_errors"].get(_tag(r)) or 0) + 1
                if n >= SEAT_ERROR_TRIES:
                    s["judged"][_tag(r)] = {"said": "unread_seat_error", "kind": "", "at": int(now)}

    if refused or errors:
        _update(keeper, now, tried)
    if not got:
        return {}, "none_pulled"
    mark = secrets.token_hex(6)  # the pass's own marker: no paper's words can know it (stock_reader_answer.py)
    got = {
        k: {**v, "signature": sig.get(k, ""), "stage": stage, "pid": f"{mark}-{n}"}
        for n, (k, v) in enumerate(got.items(), 1)
    }
    F.save_found(keeper / F.CANDIDATES, got)
    return got, ""


def brief(keeper: Path, roster: list[str], got: dict[str, Any], firm: list[str]) -> Path | None:
    """The reader's whole message, written by code to a file that is the call's standard input
    (stock_reader_answer.prompt: each paper under an opaque id); None when it is over
    stock_reader_answer.PROMPT_MAX_BYTES (never sent)."""
    stage = next((str(c.get("stage") or "") for c in got.values()), "")
    text = A.prompt(BRIEF.read_text(encoding="utf-8"), STAGE_SAID.get(stage, ""), keeper, roster, got, firm)
    if len(text.encode("utf-8")) > A.PROMPT_MAX_BYTES:
        return None
    path = keeper / F.CANDIDATES / "prompt.md"
    path.write_text(text, encoding="utf-8")
    return path


#: What the reader is told each stage is for (stock_sample.py).
STAGE_SAID = {
    "count": "COUNT. A few papers of each kind of name the firm uses. Name the kind of EVERY paper (keep a good "
    "one, else `not`); set `no_example_kind` only when the firm does not make papers of that kind.",
    "fill": "FILL. Papers of kinds already counted, a few per attorney. Keep each finished one of the firm's.",
}


#: The launcher: (argv, the prompt file, the result file) -> (spent or None, '' or the limit that stopped it).
Launcher = Callable[[list[str], Path, Path], tuple[float | None, str]]


def run(workrunner: Path, seat_app: str, repo: Path, seat: Any = None, seat_stock: Any = None,
        launcher: Launcher | None = None, now: float | None = None,
        running: Callable[[], bool] = others_running) -> str:  # fmt: skip
    """One reader pass (module doc): its triage line."""
    cap = caps(repo, seat_app)
    keeper, at = S.home(workrunner), time.time() if now is None else now
    if cap is None:
        with _pass_lock(keeper) as mine:
            if mine:  # papers a pass left before the reader was turned off go now, never at its next switch-on
                _drop_papers(keeper)
        return "STOCKREADER off"
    with _pass_lock(keeper) as mine:
        if not mine:
            return "STOCKREADER skipped reader_running"
        _drop_papers(keeper)  # anything a pass that died left behind goes at once (module doc)
        try:
            return _pass(keeper, workrunner, seat_app, repo, seat, seat_stock, launcher, at, running, cap)
        finally:
            _drop_papers(keeper)


#: The seat pull's own download folders (seat_pull.py), made beside ``candidates/``: whole papers. A pass killed
#: outright (SIGKILL) can leave one; nothing else pulls into the keeper's folder.
PULL_SPOOL = ".pull-files-*"


def _drop_papers(keeper: Path) -> None:
    """``candidates/`` and any pull download folder, under the pass lock."""
    F.drop(keeper / F.CANDIDATES)
    for spool in keeper.glob(PULL_SPOOL):
        F.drop(spool)


def _pass(keeper: Path, workrunner: Path, seat_app: str, repo: Path, seat: Any, seat_stock: Any,
          launcher: Launcher | None, at: float, running: Callable[[], bool], cap: float) -> str:  # fmt: skip
    """The pass under its lock (:func:`run`)."""
    st = state(keeper, at)
    if st is None:
        return "STOCKREADER state_unreadable"
    if spend_missing(keeper):
        return "STOCKREADER spend_record_missing"
    _update(keeper, at, A.reopen)  # what other rules left out, asked again once; after the check above, which reads it
    st = state(keeper, at) or st
    if isinstance(st.get("first_fill_done"), dict):
        done = st["first_fill_done"]
        return f"STOCKREADER first_fill_done {done.get('why', '')} {float(st['lifetime_usd']):.2f}"
    if isinstance(st.get("running"), dict):  # a pass the workspace stopped under: charged once, no launch now
        owed = _usd(st["running"].get("budget")) or 0.0
        charge(keeper, at, owed)
        return f"STOCKREADER charged_unfinished {owed:.2f}"
    if unwritten(keeper, at, st):
        return "STOCKREADER spend_record_unwritable"
    if code := B.stalled(st):
        return f"STOCKREADER stalled {code}"
    if running():
        return "STOCKREADER skipped others_running"
    if left(st, cap) < MIN_PASS_USD:
        return finish(keeper, at, "capped")
    budget = min(left(st, cap), PASS_MAX_USD)
    if launcher is None and (miss := L.missing_flags(L.help_text())):
        return f"STOCKREADER none cli_flags_missing {miss[0]}"
    if seat is None:
        from document_deliverables.seat.calls.seat_calls import RealSeat
        from document_deliverables.seat.calls.seat_stock import StockSeat

        seat = RealSeat(seat_app, repo, log=lambda _m: None)
        seat_stock = StockSeat(seat)
    return _read(keeper, workrunner, seat_app, repo, seat, seat_stock, launcher or launch, at, budget, running)


def _read(keeper: Path, workrunner: Path, seat_app: str, repo: Path, seat: Any, seat_stock: Any,
          launcher: Launcher, at: float, budget: float, running: Callable[[], bool]) -> str:  # fmt: skip
    from packs.law_ca.documents import models

    del workrunner
    months = recent_months(repo, seat_app)
    before = state(keeper, at) or {}
    firm = A.the_firm(seat_stock)
    if firm is None:
        return "STOCKREADER none roster_unreadable"
    secs: dict[str, float] = {}
    began = time.monotonic()
    got, why = gather(seat, seat_stock, keeper, before, at, months, pass_files(repo, seat_app))
    secs["pull"] = _since(began)
    _steps(keeper, at, secs)
    if why == "nothing_left":
        return finish(keeper, at, "nothing_left")
    if why or not got:
        return f"STOCKREADER none {why}".strip()
    if running():  # something began while the papers were pulled: nothing is launched, nothing charged
        return "STOCKREADER skipped others_running"
    path = brief(keeper, firm[0], got, firm[1])
    if path is None:
        return "STOCKREADER none prompt_too_large"
    floor = float(before.get("lifetime_usd") or 0.0)
    if not _update(keeper, at, lambda s: s.update(running={"budget": budget, "at": int(at)})):
        return "STOCKREADER state_unreadable"
    spent, stop, out = None, "crashed", keeper / F.CANDIDATES / "run.json"
    began = time.monotonic()
    try:
        spent, stop = launcher(L.command(budget, models.of(MODEL_KEY)), path, out)
    finally:
        cost = owed(spent, stop, budget, out)
        charge(keeper, at, cost, floor)  # every ending, a crash included
        secs["model"] = _since(began)
        _steps(keeper, at, secs)
    if stop:
        return f"STOCKREADER limit {stop} {cost:.2f}"
    try:
        answer = out.read_text(encoding="utf-8", errors="replace")
    except OSError:
        answer = ""
    bad, acted, dropped = _acts(keeper, at, seat_stock, got, answer, secs)
    bad = B.error_of(answer, bad)
    B.ended(keeper, at, bad if bad == "run_error" or (bad and cost == 0) else "")  # (bounds module)
    free = bad == "run_error" and cost == 0  # the model never answered and nothing was spent: not the papers'
    out_n = 0 if free else B.settle(keeper, at, got)
    _only_this_pass(keeper, at, before, got)
    write_report(keeper, state(keeper, at) or {}, months)
    tail = f" left_out {out_n}" if out_n else ""
    if bad:
        return f"STOCKREADER {bad} {cost:.2f}{tail}"
    st = state(keeper, at) or {"judged": {}}
    kept = sum(1 for c in got.values() if str((st["judged"].get(_tag(c)) or {}).get("said", "")).startswith("kept"))
    stage = next((str(c.get("stage") or "") for c in got.values()), "")
    return f"STOCKREADER ran {stage} {acted} {kept} {cost:.2f}{f' dropped {dropped}' if dropped else ''}{tail}"


def _acts(keeper: Path, at: float, seat_stock: Any, got: dict[str, Any], answer: str, secs: dict[str, float],
          ) -> tuple[str, int, int]:  # fmt: skip
    """The answer acted on (stock_reader_answer.apply): ('' or why not, acted, dropped). Its seconds and keeps go
    into ``last_pass_s`` when the acts end, however they end."""
    began = time.monotonic()
    try:
        bad, acted, dropped, secs["keeps"] = A.apply(keeper, seat_stock, got, answer)
    finally:
        secs["apply"] = _since(began)
        _steps(keeper, at, secs)
    return bad, acted, dropped


def _since(began: float) -> float:
    return round(time.monotonic() - began, 1)


def _steps(keeper: Path, at: float, secs: dict[str, float]) -> None:
    """This pass's seconds so far (pull, model, apply) and, once acted, its keeps: numbers only, in place of the
    last pass's."""
    _update(keeper, at, lambda s: s.update({STEP_S: dict(secs)}))


def _only_this_pass(keeper: Path, at: float, before: dict[str, Any], got: dict[str, Any]) -> None:
    """The verdicts kept after a run: those from before it, and this pass's own candidates' (no other)."""
    mine = {_tag(c) for c in got.values()}
    old = before.get("judged") or {}

    def keep_ours(s: dict[str, Any]) -> None:
        s["judged"] = {t: v for t, v in s["judged"].items() if t in mine or t in old}

    _update(keeper, at, keep_ours)


def write_report(keeper: Path, st: dict[str, Any], months: int = RECENT_MONTHS) -> dict[str, Any]:
    """The count after a pass (stock_sample.report), from the listing the keeper holds."""
    rows, _why = F.candidates(keeper, set(S.read_json(keeper / F.KEPT, {})), None, limit=10**6)
    rows = Z.recent(rows, months, time.time())
    named = {k: str(v.get("describe") or "") for k, v in (st.get("named") or {}).items() if isinstance(v, dict)}
    doc = Z.report(keeper, rows, st.get("judged") or {}, A.excluded(st.get("no_example") or {}), named)
    S.write_json(keeper / Z.REPORT, doc)
    return doc


def tick(workrunner: Path, seat_app: str, repo: Path, one: Callable[[Path, str, Path], str] | None = None,
         clock: Callable[[], float] = time.monotonic, say: Callable[[str], None] = print) -> str:  # fmt: skip
    """Passes back to back, each one :func:`run` with all its own checks (the lock, the cap, other work, the
    spend), while each ends ``ran`` and one more fits in :data:`TICK_S` (:func:`next_pass_s`): every pass's line is
    remembered and said, and the last is returned. Any other ending (the fill done, other work, a bad answer, a
    limit) stops."""
    start, line = clock(), ""
    while not line or (line.startswith("STOCKREADER ran ") and clock() - start + next_pass_s(workrunner) <= TICK_S):
        line = (one or run)(workrunner, seat_app, repo)
        remember(workrunner, line)
        say(line)
    return line


def next_pass_s(workrunner: Path) -> float:
    """The most one more pass may take: the last pass's pull and apply seconds (``last_pass_s``) and the model's
    wall limit with its grace; with no record of both, :data:`NO_RECORD_S` in their place."""
    got = (state(S.home(workrunner), time.time()) or {}).get(STEP_S)
    raw = [got.get(k) for k in ("pull", "apply")] if isinstance(got, dict) else []
    steps = [float(v) for v in raw if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0]
    return (sum(steps) if len(steps) == 2 else NO_RECORD_S) + WALL_S + GRACE_S


def remember(workrunner: Path, line: str) -> None:
    """The pass's ending, for the hourly triage (``stock_keeper health``): kept only when the reader is on."""
    if line != "STOCKREADER off":
        _update(S.home(workrunner), time.time(), lambda s: s.update(last=line))


def _stopped(_signum: int, _frame: Any) -> None:
    """SIGTERM as SystemExit, so a pass stopped from outside (ops-idle-stop, a release) unwinds through its
    finally blocks: the candidates folder with the prompt and the run's output is dropped (:func:`run`)."""
    raise SystemExit(128 + signal.SIGTERM)


def cli(args: Any, repo: Path) -> int:
    """``stock_keeper reader | reader-dry | kinds`` (stock_keeper.READER_CMDS)."""
    if args.cmd == "reader-dry":
        from document_deliverables.library.keeper.stock_reader_dry import dry

        print(dry(args.workrunner, bool(args.why), recent_months(repo, args.seat_app), pass_files(repo, args.seat_app)))
    elif args.cmd == "kinds":
        keeper = S.home(args.workrunner)
        print(Z.table(write_report(keeper, state(keeper, time.time()) or {}, recent_months(repo, args.seat_app))))
    elif args.cmd == "reader":
        signal.signal(signal.SIGTERM, _stopped)  # the pass's finally blocks run: its prompt and run files go
        tick(args.workrunner, args.seat_app, repo)
    return 0


__all__ = [
    "PASS_MAX_USD",
    "SWITCH",
    "WALL_S",
    "cacheable",
    "caps",
    "charge",
    "cli",
    "finish",
    "lead_alive",
    "PRINT_FLAGS",
    "others_running",
    "remember",
    "run",
    "state",
    "tick",
]
