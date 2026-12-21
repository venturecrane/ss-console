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
runner's state are kept outside the row's home (prepare_reads ``matter_side``), each run's apart, and deleted once
the run is settled.

ONE PAID RUN BESIDE THE LEAD. side_run.py: the row is held by one prepare or recipe at a time, and the run's
ceiling (half of what the conversation has left) is reserved as ``worker-runs/recipe-<n>.given`` before it starts.
That is the envelope's ``cap_usd``, so the route's own cost cap stops it there. Nothing stops it from outside: it
files nothing, so it runs to its route's own end (the sitting's wall), and is then settled at the runner's metered
spend (``recipe-<n>.json``, ``{"total_cost_usd": x}``), as prepare is. A run that raised, or was killed outright (a
restart: settled by the next ``status`` or ``news``), is settled as a killed prepare is: at its whole limit, or what
its runner state shows paid or reserved when more. The lead's run may end while it runs:
bin/ops-monitor resumes the lead with its ending (:func:`news`).

NEVER IN A REHEARSAL. The worker is the walled agent, which on a client workspace runs on the firm's own key, and
code there has no subscription to run it on (bin/claude: only an interactive hand-work session gets one). So with
the rehearsal switch set (rehearse_seat ``ENV``), or a row home under a rehearsal's case home, the recipe refuses
in one plain line before anything starts, and the lead does the work as before.

A recipe slow, refused or failed means carry on without it. A sitting the route ends ``continue:`` is run again
at once in the same process, until it ends otherwise, ends ``continue:`` as it did before (``failed:stalled``), or
the one wall of all its sittings comes (``failed:deadline``).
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
#: Beside a run's ending: what its runner state said of how it ended, read before that state is deleted.
WHY, WHY_EVENTS = "why.json", 40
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
    got = side_run.start(home, KIND, [*argv, "recipe-run", home.name, "--", *rest], home / OUT)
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


def _close(home: Path, given: Path, end: str, *, died: bool) -> None:
    """The run (its reservation's ``.json``) settled, its ending kept, its pulled copy and runner state deleted; a
    run that did not finish keeps what that state said of its ending first (``why.json``, :func:`why`). Ended
    by its route: its metered spend. ``died`` (it raised, or nothing of it runs and it left no ending): as a killed
    prepare is, its whole limit, or what its runner state shows paid or reserved when that is more. Never less than a
    settle already written."""
    from workrunner_adapters import side_run
    from workrunner_adapters.prepare_reads import matter_side, settle, spent_on_file

    job_home = matter_side(home) / FOLDER / given.stem
    paid = spent_usd(job_home, reserved=died)
    settle(given, max(paid, side_run.limit(given) if died else 0.0, spent_on_file(given) or 0.0))
    (home / FOLDER / given.stem).mkdir(parents=True, exist_ok=True)
    if not end.startswith("done "):
        (home / FOLDER / given.stem / WHY).write_text(
            json.dumps(why(job_home), indent=1, default=str), encoding="utf-8"
        )
    (home / FOLDER / given.stem / ENDING).write_text(end, encoding="utf-8")
    shutil.rmtree(job_home, ignore_errors=True)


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
        _close(home, given, end, died=died)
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
    env = {"matter": {"id": str(row["matter_id"]), "number": str(row.get("matter_number") or ""), "title": ""},
           "units": found, "request_ref": str(row.get("request_ref") or ""),
           "cap_usd": round(side_run.limit(given), 2)}  # fmt: skip
    out, job = home / FOLDER / given.stem, f"{SYNTHETIC}-{given.stem}-{home.name}"
    out.mkdir(parents=True, exist_ok=True)
    (out / UNIT).write_text(found[0]["unit"], encoding="utf-8")
    job_home, seen, began = matter_side(home) / FOLDER / given.stem, set(), time.monotonic()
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
