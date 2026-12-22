"""A recipe the Operator already owns, run for the lead as one of its tools (row_tools ``recipe``): the cheaper
route first, its output judged and corrected by the lead against the sources.

    row_tools recipe <row> chronology [-- <client name words>]   started detached; ``running`` while it runs
    row_tools recipe <row> status                                each client's running, done <output>, or failed:<code>
    python -m workrunner_adapters.row_recipe news <row home>...    (bin/ops-monitor: an ending the lead has not read)

WHY (2026-12-16). A handed-over chronology was written by a whole agent reading the case. The seat chronology's
own route (seat_chron_job ``run_chron``) does it for what the recipe costs; the lead now starts it and checks it.

THE CHRONOLOGY. The seat's route exactly, with its envelope built from the row: the matter, the request's email
id, and one client as the seat's contact card gives it (``client_names``: name, the card's own last name, birth
date), the matter's one client or the one whose name holds every word the lead gave, word for word. On a joint
matter each client is its own run, one after another; a client's finished run never stands in for another's. A
revision of a delivered chronology is not built here: the lead does that one as before.

FILES NOTHING, SENDS NOTHING. Every seat call goes through dry_sitting ``DrySeat``: a read reaches the seat, every
write (the take, the progress notes, the filing, the delivery record) is logged as the command it would have sent
and answered done, and a filing is copied into ``recipe/recipe-<n>/filed/`` in the row's folder, the output the
lead reads. The firm's page allowance holds as on the real seat: a standing approval is refused here, so a matter
past the allowance ends ``failed:waiting_allowance...`` and the lead takes it over. The pulled matter and the
runner's state are kept outside the row's home (prepare_reads ``matter_side``), each run's apart.

A RUN THAT DID NOT FINISH KEEPS ITS WORK (2026-12-21: a run paid $1.49, failed in its read step's first model call,
and its state was deleted, so starting again began from nothing). Its pulled matter and runner state stay under
``.matter/<row>/recipe/<run>/``, and ``recipe <row> chronology`` for the same client resumes it: the same job home and
the same runner job, so every settled model call replays free. The resume clears one stop only, an open
``work_failed`` help request in clear mode (a call that failed; signals ``help_clear``), so the step runs again from
where it failed. Any other stop (the bar not met, a measure void, an allowance wait) is never cleared here, since a
clearance there files the chronology as it stood: the run reports its code again and stays kept. Its reservation
must cover the job's first cap less what the job has paid (the cap was fixed at its first submit), else
``refused:over_cap`` with nothing started; it is settled at what the job paid since the resume, so the row is
never charged twice for a sitting. The kept state is deleted when a run ends ``done``, when the job cannot be
resumed (it reached step-in, ``failed:step_in:<code>``, or ended for good), and with the row (seat_home
``keep_as_delivered``, hand_closed ``close``).

ONE PAID RUN BESIDE THE LEAD. side_run.py: the row is held by one prepare or recipe at a time, and the run's
ceiling (half of what the conversation has left) is reserved as ``worker-runs/recipe-<n>.given`` before it starts.
That is the envelope's ``cap_usd``, so the route's own cost cap stops it there. Nothing stops it from outside: it
files nothing, so it runs to its route's own end (the sitting's wall), and is then settled at the runner's metered
spend (``recipe-<n>.json``, ``{"total_cost_usd": x}``), as prepare is. A run that raised, or was killed outright (a
restart: settled by the next ``status`` or ``news``), is settled as a killed prepare is: at its whole limit, or what
its runner state shows paid or reserved since it began when more, and is kept to resume as any unfinished run is.
The lead's run may end while it runs:
bin/ops-monitor resumes the lead with its ending (:func:`news`).

NEVER IN A REHEARSAL. The worker is the walled agent, which on a client workspace runs on the firm's own key, and
code there has no subscription to run it on (bin/claude: only an interactive hand-work session gets one). So with
the rehearsal switch set (rehearse_seat ``ENV``), or a row home under a rehearsal's case home, the recipe refuses
in one plain line before anything starts, and the lead does the work as before.

A recipe that failed is run again (it resumes where it stopped); one refused or that ends ``failed:step_in:`` will
not resume. A sitting the route ends ``continue:`` is run again at once in the same process, until it ends
otherwise, ends ``continue:`` as it did before (``failed:stalled``), or the one wall of all its sittings comes
(``failed:deadline``).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from workrunner_adapters.dry_sitting import DrySeat

#: The paid route: a real request's chronology on the row's own cap, the seat route's own walled worker. It does not
#: call paid_guard.refuse_on_client_key (tests/test_paid_guard.py); it refuses every rehearsal itself (:func:`refused`).
PAID_ROUTE = True
CHRONOLOGY, KIND = "chronology", "recipe"
#: Its runs' lines, in the row's home; each run's output, client and ending under ``recipe/recipe-<n>/``.
OUT, FOLDER, UNIT, ENDING, TOLD = "recipe.out", "recipe", "unit", "ending", "told"
#: Beside a run's ending: what its runner state said of how it ended (kept or not, the record of the step that failed).
WHY, WHY_EVENTS = "why.json", 40
#: Beside a run: the job it drives (``origin``, the run that first submitted it), the cap fixed at that submit, and
#: what the job had paid when this run began (``paid_before``), so it is settled at what it paid since. ``resumed``:
#: a kept run taken over by a later one, which names it.
RESUME, RESUMED = "resume.json", "resumed"
#: The one stop a resume clears: a run that failed (the kind's ``work_failed``), asked anew from where it failed.
WORK_FAILED = "work_failed"
REHEARSAL = "recipe refused: a rehearsal never runs the recipe's paid worker; do the work without it"


class RecipeSeat(DrySeat):
    """The dry seat, with the firm's page allowance kept: a standing approval past it is refused."""

    def dry_chron_approve_standing(self, job: str, need: int, pages: int, left: int) -> dict[str, Any]:
        return {"ok": False, "error": "recipe_keeps_the_allowance"}


def refused(home: Path) -> str:
    """The one plain line when this is a rehearsal (rehearse_seat's switch, or a case home above the row), else ""."""
    from workrunner_adapters import rehearse_seat

    in_case = any((p / rehearse_seat.MARKER).is_file() for p in [home, *home.parents])
    return REHEARSAL if os.environ.get(rehearse_seat.ENV) or in_case else ""


def start(seat: Any, home: Path, row: dict[str, Any], rest: list[str], argv: list[str]) -> str:
    """The recipe for one client started detached, or where it stands. Never waits."""
    from workrunner_adapters import side_run

    if rest[:1] == ["status"]:
        return status(home)
    if rest[:1] != [CHRONOLOGY]:
        return "usage: recipe <row> chronology [-- <client name words>] | recipe <row> status"
    if why := refused(home):
        return why
    found = units(seat, str(row.get("matter_id") or ""), rest[1:])
    if isinstance(found, str):
        return f"failed:{found}"
    unit = found[0]["unit"]
    done = [end for u, end in _runs(home) if u == unit and end.startswith("done ")]
    if done:
        return done[-1]
    held = side_run.holder(home)
    if held and held[0] == KIND and _text(home / FOLDER / held[1] / UNIT) not in ("", unit):
        return "refused:recipe_running_for_another_client"
    kept = None if held else _kept(home, unit)
    need = _need(home, kept) if kept else None  # a resume's reservation covers the job's first cap less its spend
    got = side_run.start(home, KIND, [*argv, "recipe-run", home.name, "--", *rest], home / OUT, need=need)
    if got == "started" and (held := side_run.holder(home)):
        (home / FOLDER / held[1]).mkdir(parents=True, exist_ok=True)
        (home / FOLDER / held[1] / UNIT).write_text(unit, encoding="utf-8")
    return got


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _runs(home: Path, *, read: bool = False) -> list[tuple[str, str]]:
    """(client, state) of each run, oldest first; a run nothing of runs, with no ending, settled from its runner state
    first. ``read``: each ending marked read by the lead."""
    from workrunner_adapters import side_run
    from workrunner_adapters.prepare_reads import RUNS

    held = side_run.holder(home)
    out = []
    for given in sorted((home / RUNS).glob(f"{KIND}-*.given"), key=lambda p: int(p.stem.split("-")[1])):
        folder = home / FOLDER / given.stem
        if held in ((KIND, given.stem), (KIND, "")):  # "": its starter holds the row, the run not yet begun
            out.append((_text(folder / UNIT), "running"))
            continue
        if not (folder / ENDING).exists():
            _close(home, given.with_suffix(".json"), "failed:no_ending", died=True)
        if read:
            (folder / TOLD).touch()
        out.append((_text(folder / UNIT), _text(folder / ENDING)))
    return out


def _num(path: Path) -> int:
    try:
        return int(path.name.split("-")[1])
    except (IndexError, ValueError):
        return 0


def _kept(home: Path, unit: str, mine: str = "") -> str | None:
    """The client's newest run that ended unfinished and kept its job home, not yet taken over; else None."""
    from workrunner_adapters.prepare_reads import matter_side

    for folder in sorted((home / FOLDER).glob(f"{KIND}-*"), key=_num, reverse=True):
        if folder.name == mine or _text(folder / UNIT) != unit or not (folder / ENDING).exists():
            continue
        if _text(folder / ENDING).startswith("done "):
            return None
        if not (folder / RESUMED).exists() and (matter_side(home) / FOLDER / folder.name).is_dir():
            return folder.name
    return None


def _resume_of(home: Path, stem: str) -> dict[str, Any]:
    """A run's job, the cap fixed when it was first submitted and what it had paid when this run began."""
    from workrunner_adapters import side_run
    from workrunner_adapters.prepare_reads import RUNS

    try:
        got = json.loads((home / FOLDER / stem / RESUME).read_text(encoding="utf-8"))
        return {
            "origin": str(got["origin"]),
            "cap_usd": float(got["cap_usd"]),
            "paid_before": float(got["paid_before"]),
        }
    except (OSError, ValueError, KeyError, TypeError):
        try:
            cap = round(side_run.limit(home / RUNS / f"{stem}.json"), 2)
        except (OSError, ValueError):
            cap = 0.0
        return {"origin": stem, "cap_usd": cap, "paid_before": 0.0}


def _need(home: Path, kept: str) -> float:
    """What a resume of the kept run may still pay: the job's first cap less everything the job has paid."""
    from workrunner_adapters.prepare_reads import matter_side

    return max(0.0, _resume_of(home, kept)["cap_usd"] - spent_usd(matter_side(home) / FOLDER / kept))


def status(home: Path) -> str:
    runs = {u or "client": end for u, end in _runs(home, read=True)}  # the latest run of each client
    return "; ".join(f"{u} {end}" for u, end in runs.items()) or "not_started"


def news(homes: list[Path]) -> str:
    """``running`` while a recipe runs on any of the rows; else each ending the lead has not read, marked read."""
    from workrunner_adapters import side_run

    if any((side_run.holder(h) or ("",))[0] == KIND for h in homes):
        return "running"
    out = []
    for home in homes:
        _runs(home)  # a run killed outright settled first
        for ending in sorted((home / FOLDER).glob(f"{KIND}-*/{ENDING}")):
            if not (ending.parent / TOLD).exists():
                (ending.parent / TOLD).touch()
                out.append(f"{home.name} {_text(ending.parent / UNIT) or 'client'} {_text(ending)}")
    return "; ".join(out)


def units(seat: Any, matter_id: str, words: list[str]) -> list[dict[str, Any]] | str:
    """The one client the chronology is for, as a unit of the chronology envelope (medchron_ledger
    ``validate_envelope``): its name, the card's own last name as its surname, its birth date; or a code."""
    if not matter_id:
        return "no_matter"
    got = seat("client_names", {"matter_id": matter_id})
    if not got.get("ok"):
        return f"client_names_{got.get('error') or 'unread'}"
    want = {w.casefold() for w in words}
    found = [c for c in got.get("clients") or [] if want <= set(str(c.get("name") or "").casefold().split())]
    if len(found) != 1:
        return "no_client" if not found else "more_than_one_client_name_one"
    name, surname = " ".join(str(found[0].get("name") or "").split()), str(found[0].get("surname") or "").strip()
    slug = re.sub(r"[^a-z0-9-]+", "-", surname.lower()).strip("-")[:40]
    if not name or not re.fullmatch(r"[a-z][a-z0-9-]*", slug):
        return "client_no_surname"
    unit = {"unit": slug, "client_name": name, "surname": surname, "name_token": surname}
    y, _, md = str(found[0].get("birth_date") or "").partition("-")
    if md:
        unit["dob"] = f"{md[:2]}/{md[3:5]}/{y}"
    return [unit]


#: A runner state's metered spend; with ``reserved``, its calls reserved and never settled too (workrunner.core.spend).
METERED = "SELECT COALESCE(SUM(spent + presumed), 0) FROM runs"
RESERVED = "SELECT COALESCE(SUM(spent + presumed + reserved), 0) FROM runs"


def spent_usd(job_home: Path, *, reserved: bool = False) -> float:
    from workrunner.core import store

    total = 0
    for db in sorted((job_home / "state").glob("*/state.db")):
        st = store.Store(db)
        try:
            total += int(st.conn.execute(RESERVED if reserved else METERED).fetchone()[0])
        finally:
            st.conn.close()
    return total / 1_000_000


def why(job_home: Path) -> list[dict[str, Any]]:
    """Each job of a run's runner state: its state, every stop it asked help for (step, code, what was tried), each
    model call that came back an error (its key and the error's name) and its last events. Read before the state is deleted, so a failed run keeps the record of the step that failed."""
    import sqlite3

    out: list[dict[str, Any]] = []
    for db in sorted((job_home / "state").glob("*/state.db")):
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        except sqlite3.Error as exc:
            out.append({"state_db": db.parent.name, "unread": type(exc).__name__})
            continue
        conn.row_factory = sqlite3.Row
        try:
            jobs = [dict(r) for r in conn.execute("SELECT id, state FROM jobs ORDER BY id")]
            helps = [dict(r) for r in conn.execute(
                "SELECT job_id, step, stop_code, tried, mode, state FROM help_requests ORDER BY id")]  # fmt: skip
            last = [dict(r) for r in conn.execute(
                "SELECT job_id, type, at, data_json FROM events ORDER BY id DESC LIMIT ?", (WHY_EVENTS,))]  # fmt: skip
            calls = [dict(r) for r in conn.execute(
                "SELECT job_id, step, call_key, json_extract(reply_json, '$.content.error') AS error FROM calls "
                "WHERE json_valid(reply_json) AND json_extract(reply_json, '$.content.error') IS NOT NULL ORDER BY id")]  # fmt: skip
            out.append({"state_db": db.parent.name, "jobs": jobs, "help": helps, "failed_calls": calls,
                        "events": last[::-1]})  # fmt: skip
        except sqlite3.Error as exc:
            out.append({"state_db": db.parent.name, "unread": f"{type(exc).__name__}: {exc}"[:200]})
        finally:
            conn.close()
    return out


def _close(home: Path, given: Path, end: str, *, died: bool) -> str:
    """The run (its reservation's ``.json``) settled and its ending kept; a run that did not finish keeps what its
    runner state said of its ending (``why.json``, :func:`why`) and, while the job can be resumed (:func:`resumable`),
    its pulled copy and runner state too; else they are deleted. Ended by its route: what the job paid since this
    run began. ``died`` (it raised, or nothing of it runs and it left no ending): as a killed prepare is, its whole
    limit, or what its runner state shows paid or reserved since it began when that is more. Never less than a
    settle already written. Returns the ending written: one past step-in reads ``failed:step_in:<code>``."""
    from workrunner_adapters import side_run
    from workrunner_adapters.prepare_reads import matter_side, settle, spent_on_file

    job_home = matter_side(home) / FOLDER / given.stem
    before = _resume_of(home, given.stem)["paid_before"] if (home / FOLDER / given.stem / RESUME).exists() else 0.0
    paid = max(0.0, spent_usd(job_home, reserved=died) - before)
    settle(given, max(paid, side_run.limit(given) if died else 0.0, spent_on_file(given) or 0.0))
    (home / FOLDER / given.stem).mkdir(parents=True, exist_ok=True)
    keep = False
    if not end.startswith("done "):
        (home / FOLDER / given.stem / WHY).write_text(
            json.dumps(why(job_home), indent=1, default=str), encoding="utf-8"
        )
        if stepped_in(job_home):
            end = f"failed:step_in:{end.removeprefix('failed:')}"
        keep = resumable(home, job_home)
    (home / FOLDER / given.stem / ENDING).write_text(end, encoding="utf-8")
    if not keep:
        shutil.rmtree(job_home, ignore_errors=True)
    if _settled(home):  # the row was settled while this run held it (seat_home drop_matter_side left it to us)
        shutil.rmtree(matter_side(home), ignore_errors=True)
    return end


def _settled(home: Path) -> bool:
    """The row delivered (seat_home ``keep_as_delivered``) or closed another way (hand_closed ``close``)."""
    return (home / ".DELIVERED").exists() or (home / "closed.json").exists()


def _open_help(job_home: Path) -> list[dict[str, Any]] | None:
    """Every open help request and every job's state in a run's runner state; None when it holds none or does not
    read."""
    import sqlite3

    dbs = sorted((job_home / "state").glob("*/state.db"))
    if not dbs:
        return None
    out: list[dict[str, Any]] = []
    for db in dbs:
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        except sqlite3.Error:
            return None
        try:
            jobs = conn.execute("SELECT id, state FROM jobs").fetchall()
            helps = conn.execute(
                "SELECT id, job_id, stop_code, mode FROM help_requests WHERE state = 'open' ORDER BY id").fetchall()  # fmt: skip
        except sqlite3.Error:
            return None
        finally:
            conn.close()
        out.append({"db": db, "jobs": [(int(j), str(s)) for j, s in jobs],
                    "help": [(int(i), int(j), str(c), str(m)) for i, j, c, m in helps]})  # fmt: skip
    return out


def stepped_in(job_home: Path) -> bool:
    """A job of the run is past its clears (its open help request is a step-in): it cannot be resumed."""
    return any(m == "step_in" for s in _open_help(job_home) or [] for _i, _j, _c, m in s["help"])


def resumable(home: Path, job_home: Path) -> bool:
    """Whether a run that did not finish keeps its job home: the row not settled, runner state that reads, and every
    job in it neither ended (finished, could not, stopped) nor past its clears."""
    from workrunner.core.states import TERMINAL

    if _settled(home):
        return False
    states = _open_help(job_home)
    if not states:
        return False
    return not any(st in TERMINAL for s in states for _j, st in s["jobs"]) and not stepped_in(job_home)


def clear_work_failed(job_home: Path, key: str) -> int:
    """The resume's one clearance: each open ``work_failed`` help request in clear mode sent its help-clear signal,
    applied at the runner's next tick (signals ``help_clear``), so the step runs again from where it failed while its
    settled calls replay. Nothing at all is cleared when any open stop is another one: a clearance on the bar or the
    measure files the chronology as it stood (measure.py), so that run reports its code again. How many were sent."""
    from workrunner.core import signals, store

    states = _open_help(job_home) or []
    helps = [(s["db"], h) for s in states for h in s["help"]]
    if not helps or any(code != WORK_FAILED or mode != "clear" for _db, (_i, _j, code, mode) in helps):
        return 0
    for db, (help_id, job_id, _code, _mode) in helps:
        st = store.Store(db)
        try:
            payload = {"type": "help_clear", "help": help_id,
                       "clearance": "recipe run again: the run that failed is asked anew"}  # fmt: skip
            signals.receive(st, job_id=job_id, idem_key=f"recipe-resume:{key}:{help_id}", payload=payload,
                            now=time.time())  # fmt: skip
        finally:
            st.conn.close()
    return len(helps)


def run(seat: Any, home: Path, row: dict[str, Any], rest: list[str]) -> str:
    """The detached run its starter began: the chronology through the seat's route, nothing filed or sent, run to
    its own end, its spend on the row."""
    from workrunner_adapters import side_run

    if why := refused(home):
        return why
    given = side_run.given(home, KIND)
    if given is None:
        return "refused:recipe_run_is_started_by_recipe"
    side_run.hold(home, KIND, given)
    end, died = "failed:recipe_error", True
    try:
        end, died = _drive(seat, home, row, rest, given), False
    finally:
        end = _close(home, given, end, died=died)
        side_run.release(home)
    return end


def _drive(seat: Any, home: Path, row: dict[str, Any], rest: list[str], given: Path) -> str:
    from workrunner_adapters import seat_chron_job, seat_job, side_run, sitting
    from workrunner_adapters.dry_sitting import SYNTHETIC
    from workrunner_adapters.prepare_reads import matter_side
    from workrunner_adapters.worker_cli import walled

    if rest[:1] != [CHRONOLOGY]:
        return "failed:no_recipe"
    found = units(seat, str(row.get("matter_id") or ""), rest[1:])
    if isinstance(found, str):
        return f"failed:{found}"
    out, side, unit = home / FOLDER / given.stem, matter_side(home) / FOLDER, found[0]["unit"]
    out.mkdir(parents=True, exist_ok=True)
    (out / UNIT).write_text(unit, encoding="utf-8")
    job_home, seen, began = side / given.stem, set(), time.monotonic()
    kept = _kept(home, unit, mine=given.stem)
    if kept:  # the client's unfinished run resumed: its job home and job, the cap its first submit fixed
        was = _resume_of(home, kept)
        paid = spent_usd(side / kept)
        if side_run.limit(given) + 0.01 < was["cap_usd"] - paid:
            return "refused:over_cap"  # nothing started, the kept run untouched
        resume = {"origin": was["origin"], "cap_usd": was["cap_usd"], "paid_before": paid}
        (out / RESUME).write_text(json.dumps(resume), encoding="utf-8")  # before anything is paid
        (side / kept).rename(job_home)
        (home / FOLDER / kept / RESUMED).write_text(given.stem, encoding="utf-8")
        (home / FOLDER / kept / TOLD).touch()
        clear_work_failed(job_home, given.stem)
    else:
        resume = {"origin": given.stem, "cap_usd": round(side_run.limit(given), 2), "paid_before": 0.0}
        (out / RESUME).write_text(json.dumps(resume), encoding="utf-8")
    env = {"matter": {"id": str(row["matter_id"]), "number": str(row.get("matter_number") or ""), "title": ""},
           "units": found, "request_ref": str(row.get("request_ref") or ""), "cap_usd": resume["cap_usd"]}  # fmt: skip
    job = f"{SYNTHETIC}-{resume['origin']}-{home.name}"
    while True:  # one wall for every sitting together, as one seat sitting has
        if time.monotonic() >= began + seat_job.WALL_S - sitting.PAUSE_BEFORE_S:
            return "failed:deadline"
        end = seat_chron_job.run_chron(
            job, home=job_home, seat=RecipeSeat(seat, out), envelope=env,
            make_worker=lambda: walled(deadline=began + seat_job.WALL_S - seat_job.DELIVER_MARGIN_S),
            pause_at=began + seat_job.WALL_S - sitting.PAUSE_BEFORE_S,
        )  # fmt: skip
        if not end.startswith("continue:"):
            break
        if end in seen:
            return "failed:stalled"
        seen.add(end)
    filed = sorted((out / "filed").glob("*.docx"))
    return f"done {filed[-1]}" if end.startswith("delivered") and filed else f"failed:{end or 'no_ending'}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.row_recipe")
    ap.add_argument("cmd", choices=("news",))
    ap.add_argument("homes", nargs="*")
    a = ap.parse_args(argv)
    print(news([Path(h) for h in a.homes]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
