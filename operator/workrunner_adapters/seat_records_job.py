"""Carry one records request waiting on a firm's seat through the work runner, in the firm's workspace.

Called by seat_job ``run_job`` (through sitting_lanes.py) for a job of the records lane's own queue (a
request whose lane the seat's old route no longer runs waits there, ``lane_unproven: matter-records``).
The kind is the law pack's ``matter_records``: one agent chooses files from the matter's own listing, a
second checks the choice (advice only), and code decides what is sent and every word of the reply.

At every sitting:

1. The envelope is read once and kept in the job's home (``records-envelope.json``): the requester, the
   request's thread and its own words, the matter as staff named it. A request that names no matter is
   held for SMD before anything is taken (``needs_smd:no_matter``).
2. The seat row is taken (RUNNING, ``workrunner``; seat_take.py), then the inputs are laid out once on
   the volume (``<home>/inputs``): the matter resolved and listed exactly as the seat's send will resolve
   and list it (seat_records ``records_listing``, page counts null) and the firm's internal-paper marks.
   Selection is by the listing, never by reading the matter: a file is pulled only when the kind asks for
   its pages (``page_count {matter, file}``, counted with pdfinfo from the pulled PDF) or the send names
   it, once per job, kept across sittings (records_send ``fetch``). ``matter_files`` is the files pulled
   so far. No page picture is made.
3. The runner drives the kind (sitting.py): the stage note at each new step, a drain before the claim's
   wall, ``continue`` and ``waiting_usage`` as every lane. A stop the kind declares, or any question, is
   held for SMD (``needs_smd:<code>``), the take kept; a true could-not ends the seat row failed.
4. The kind's one effect is staged, not sent (records_send.py): when the runner job finishes, the effect's
   values are mapped to the seat send's record (file ids, ranges, each file's sha256 and size as the
   workspace read it) and sent by the seat, dry run then confirm. A selected file that changed on the
   matter since it was read ends ``continue:select_again``: the layout is thrown away and the next sitting
   selects again in a new runner job (at most ``CHANGES_MOST`` times, then held).

The workspace's inputs (``<home>/inputs``) are removed when the job ends: delivered or a could-not.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.core import drain, intake, store
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.errors import NotSupported, ReceiverError, WorkDeferred
from workrunner.ports.worker import Worker
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner.standins.level import FixedLevel
from workrunner_adapters import chron_records, records_pages, records_send, sitting
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import write_whole

KIND = "matter_records"
ENVELOPE = "records-envelope.json"
#: The longest stage note the records lane keeps (records_ledger).
MARKER_MOST = 40
#: A listing the seat refused for a reason SMD settles (a matter number naming no matter or several, the
#: firm's records inputs not usable): held for SMD, never a retry.
HELD_LISTING = ("matter_unresolved", "records_inputs_unusable", "month_not_metered")


def is_records(home: Path) -> bool:
    """Whether this job's home is a records job's: its envelope was kept on a first sitting."""
    return (home / ENVELOPE).is_file()


class Sitting(sitting.Sitting):
    """One sitting of one records job."""

    lane = "records"

    def __init__(self, job_id: str, home: Path, seat: SeatCall, env: dict[str, Any], facts: dict[str, Any]) -> None:
        super().__init__(job_id, home, seat, env, facts)
        self.units = [{"unit": "records"}]
        self.matter = " ".join(str(env.get("matter_id") or "").split())
        #: How many times a changed file sent the selection back (records_send.select_again).
        self.again = records_send.changes(home)

    def submit_key(self, unit: str) -> str:
        return f"{self.job_id}:{unit}" + (f":again_{self.again}" if self.again else "")

    def marker(self, st: store.Store, job_id: int) -> str:
        row = store.job(st.conn, job_id)
        step = str(row["cursor_step"] or "start")
        return sitting.as_marker(step + (f"_again_{self.again}" if self.again else ""), MARKER_MOST)


# -- the inputs -----------------------------------------------------------------------------------


def lay_out(s: Sitting) -> str | None:
    """The matter's listing and the firm's marks in ``<home>/inputs``, once; None when laid out, else why not
    (``needs_smd:<code>`` for a matter or inputs SMD settles, ``listing_<code>``). No file is pulled here:
    a file is pulled only when the kind asks for its pages or the send names it (records_send.fetch)."""
    inputs = s.home / "inputs"
    if (inputs / ".ready").exists():
        return None
    shutil.rmtree(inputs, ignore_errors=True)
    (inputs / "files").mkdir(parents=True)
    listed = s.seat("records_listing", {"matter": s.matter})
    if not listed.get("ok"):
        held = listed.get("error") in HELD_LISTING
        return f"needs_smd:{listed.get('error')}" if held else f"listing_{listed.get('error')}"
    # No page counts: the seat keeps a file's count only by the sha256 of its bytes (the page finder's index,
    # the extract cache), and its listing carries no content hash, so none can be read without the bytes.
    files = [{**f, "page_count": None} for f in listed["files"] if f.get("file_id")]
    write_whole(inputs / "listing.json", json.dumps({"files": files}))
    write_whole(inputs / "marks.json", json.dumps(listed.get("marks") or {"words": [], "folders": []}))
    write_whole(inputs / "read.json", json.dumps({"matter_id": listed["matter_id"], "files": {}}))
    (inputs / ".ready").write_text("")
    return None


class RecordsDoorway:
    """The matter as the runner sees it for one records job: the laid-out reads, a file's pages counted from
    the file pulled once, and the one send staged (records_send.py sends it once the runner job finishes)."""

    def __init__(self, home: Path, matter: str, seat: SeatCall, tools: chron_records.PdfTools) -> None:
        self.home, self.matter, self.seat, self.tools = home, matter, seat, tools
        self.inputs = home / "inputs"
        self.no_space = False

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if query.get("matter") != self.matter:
            raise KeyError(f"no read {target!r} for this job's matter")
        if target == "listing":
            return {"path": str(self.inputs / "listing.json")}
        if target == "firm_marks":
            return json.loads((self.inputs / "marks.json").read_text())
        if target == "matter_files":
            return {"path": str(self.inputs / "files")}  # the files pulled for this job so far
        if target == "page_count":
            return {"page_count": self.page_count(str(query.get("file") or ""))}
        if target == "page_text":
            return {"path": self.page_text(str(query.get("file") or ""))}
        raise KeyError(f"no read {target!r} for a records job")

    def _pulled(self, file_id: str) -> dict[str, Any] | None:
        """One listed PDF pulled once for this job (records_send ``fetch``); None when it is not a PDF, is past
        what the seat fetches, or will not fetch. A full volume ends the sitting ``no_space``."""
        try:
            read = records_send.fetch(self.home, self.seat, [file_id], pdf_only=True)
        except records_send.NoRoom:
            self.no_space = True
            raise WorkDeferred("no_space") from None
        except ValueError:
            return None
        return read.get(file_id)

    def page_text(self, file_id: str) -> str | None:
        """The folder of one PDF's pages, text or picture (records_pages.py); None when it has none."""
        got = self._pulled(file_id)
        if got is None:
            return None
        try:
            folder = records_pages.lay_out_pages(
                self.inputs / "files" / got["path"], self.inputs / "pages" / file_id, self.tools
            )
        except chron_records.NoSpace:
            self.no_space = True
            raise WorkDeferred("no_space") from None
        return None if folder is None else str(folder)

    def page_count(self, file_id: str) -> int | None:
        """The pages of one listed PDF, counted from the file pulled once for this job; None when it cannot be
        counted (not a PDF, past what the seat fetches, not fetched, encrypted or broken)."""
        got = self._pulled(file_id)
        if got is None:
            return None
        if "page_count" not in got:
            got["page_count"] = _pages(self.tools, self.inputs / "files" / got["path"])
            records_send.remember(self.home, file_id, got)
        return got["page_count"]

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if verb != "send_records" or target != self.matter or payload.get("matter") != self.matter:
            raise ReceiverError("refused: a send for another matter, or not a send")
        return records_send.stage(self.home, idem_key, payload)

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        return records_send.staged(self.home).get(idem_key)

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        raise NotSupported("a staged send is confirmed by its own payload; the seat's send is read back on delivery")


def _pages(tools: chron_records.PdfTools, pdf: Path) -> int | None:
    """The file's page count, or None when it cannot be counted (an encrypted or broken PDF)."""
    try:
        count = tools.page_count(pdf)
    except (chron_records.ToolFailed, OSError):
        return None
    return count if count > 0 else None


# -- the sitting ----------------------------------------------------------------------------------


def run_records(
    job_id: str,
    *,
    home: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    cap_usd: float,
    envelope: dict[str, Any] | None = None,
    tools: chron_records.PdfTools | None = None,
    pause_at: float | None = None,
) -> str:
    """One sitting of one records job. Returns the ending code (bin/ops-workrunner-run reads it)."""
    home.mkdir(parents=True, exist_ok=True)
    if envelope is not None and not is_records(home):
        write_whole(home / ENVELOPE, json.dumps(envelope))
    env = json.loads((home / ENVELOPE).read_text())
    s = Sitting(job_id, home, seat, env, {})
    kind = s.registry.get(KIND)
    if kind is None:
        return f"kind_not_built:{KIND}"
    if not s.matter:
        return "needs_smd:no_matter"  # nothing taken: the seat cannot resolve a matter the request never named
    if s.again > records_send.CHANGES_MOST:
        return "needs_smd:files_keep_changing"
    limits = seat("records_limits", {"job": job_id})
    if not limits.get("ok"):
        held = limits.get("error") in HELD_LISTING
        return f"needs_smd:{limits.get('error')}" if held else f"limits_{limits.get('error')}"
    if int(limits["month_left_micros"]) <= 0:
        return "cost_limit:monthly_budget"  # nothing taken: the month's budget is spent, held for SMD
    taken = seat("records_take", {"job": job_id})
    if not taken.get("ok"):
        return f"take_{taken.get('error')}"
    why = lay_out(s)
    if why:
        return sitting.not_laid_out(s, why)
    # What this job may spend in all: the smaller of the firm's per-job cap and its month left, never past the
    # kind's own ceiling or the workspace's; the kind plans every paid run inside it (``cap_left_micros``).
    left = min(int(limits["cap_micros"]), int(limits["month_left_micros"]))
    cap = min(int(cap_usd * 1_000_000), int(kind.decl.cap_micros or cap_usd * 1_000_000), left)
    end = sit(s, make_worker(), cap, pause_at, tools or chron_records.Poppler())
    if end == "finished":
        end = records_send.send(s)
    else:
        end = after(s, end)
    if end.startswith(("delivered", "could_not_")):
        shutil.rmtree(home / "inputs", ignore_errors=True)  # the matter's bytes leave the workspace with the job
    elif not end.startswith("continue:select_again"):
        s.note(s.last_marker or "start")  # held, waiting or continued: the seat row carries the cost so far
    return end


def sit(s: Sitting, worker: Worker, cap_micros: int, pause_at: float | None, tools: chron_records.PdfTools) -> str:
    """The kind's runner job to its ending this sitting: ``finished``, or the ending sitting.py reads."""
    name = str(s.units[0]["unit"])
    state = s.state_dir(name)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    ports.doorway = s.doorway = RecordsDoorway(s.home, s.matter, s.seat, tools)
    ports.worker = worker
    ports.level = FixedLevel("handles")
    st = store.Store(state / "state.db")
    drain.clear(st)  # a sitting that paused for its wall left the flag; this one runs
    inputs = {"matter": s.matter, "ask": str(s.env.get("request_text") or ""), "cap_left_micros": cap_micros}
    job_id = intake.submit(
        st, s.registry, kind=KIND, inputs=inputs, routine_id=f"seat:{KIND}", reply_to=None,
        now=SystemClock().now(), submit_key=s.submit_key(name), cost_cap_micros=cap_micros,
    )  # fmt: skip
    runner = Runner(Runtime(st, s.registry, ports, state), slots=1)
    runner.start()
    try:
        sitting.drive(s, runner, st, job_id, sitting.pause_time(pause_at))
    finally:
        runner.close()
    try:
        if s.doorway.no_space:
            return "no_space"  # held: SMD frees the volume; the next sitting goes on from the same place
        return sitting.ending(s, st, job_id)
    finally:
        st.conn.close()


def after(s: Sitting, end: str) -> str:
    """A runner job that did not finish: a stop the kind declares is held for SMD like a question (the take
    kept, one email); everything else as every lane (sitting.py ``after``)."""
    if end.startswith("help_") and end != "help_usage_limit":
        return f"needs_smd:{end.removeprefix('help_')}"
    return sitting.after(s, end)
