"""A STAGED hand-over: the whole request done, nothing filed and no reply sent, until a person's check files it.

Why (2026-12-15): a $0 proof showed the automatic hand-over's second reader passed 8 of 9 flawed end-to-end
results. Until that gate is proven, a workspace's hand-over runs every step as it does live, but every filing
is HELD the way a dry sitting holds it (dry_sitting.py ``DrySeat``) and the seat's delivery, which sends the
Operator's one reply, is never called. The switch is per workspace, ``handover.file`` in
ops-machine/workspaces.json: ``"live"`` files and replies as before; ``"staged"``, a missing key, or a
registry that cannot be read holds (fail safe). :func:`file_mode` reads it.

THE HELD FILINGS ARE ON DISK, never only in memory. Each one is kept as it is held, in
``<home>/staged/held.json``, under an id stable for that document (a new document's from its name and bytes,
a new version's from the file it versions), with its bytes in ``<home>/staged/filed/``. A run cut short and
resumed finds every filing its doorway already holds a receipt for (``<home>/filed.json``) still held, under
the same id the receipt names: no counter restarts at 0.

A staged run ends ``staged_for_check`` (the claim ends done; bin/ops-workrunner-run). It leaves, in
``<home>/staged/``: ``staged.json`` (the outcome, the matter, every held filing's name, sha256, size and target,
the record the seat's delivery would be given, and the reply text code would send), ``record.json``,
``filed/`` and ``dry-manifest.json`` (``lane: handover``), the finish's inputs (handover_finish.py, reached
only through finish_from.py). It marks the row staged on the seat (``handover_stage``: the seat's deadline
moves to its longer staged one, and the hourly triage lists the row as waiting on SMD's check, paging after an
hour, for as long as it is open and the workspace's; bin/lib/work_health_owed.py). And it leaves one
hand-work task in ``~/inbox`` (the ``pending-<stamp>-<owed id>.md`` form ops-start takes) naming the finish
command. A record that names a held document this run does not hold, or a manifest that would lose a held
document, ends the row could-not instead (paged): never a staged result that could reply about a file it
does not file.

THE ONE SHARED CHECK BEFORE ANY STAGING (12-15). The firm was told on Dec 9 that its format is checked before
anything is filed. :func:`stage` is the one step every workspace route that files reaches before its result can
be filed (the walled run, ``handover_job.run_job``; the monitor agent's worker, ``handover_worker.stage_result``;
the checked finish files only what was staged). Before it writes anything it runs ``records_contract.
filing_check.check`` on every held document (the walled run excepted: its own ``code_check`` step ran it on the
same held bytes in the same run, ``checked_in_run``), with the parts that ``code_check`` uses
(``packs/general/handover/flow.py`` ``checks_for``: the pack, the firm's examples laid out in the row's home,
the row's document class). A Word file with no example of the firm's to check it against blocks
(``check_unavailable``), never passes unchecked. Blocked: nothing staged, the findings (codes and file names
only) written to :data:`CHECK_FILE` in the row's home, and :data:`NOT_STAGED_CHECK` returned.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner_adapters.dry_sitting import FINISH, READ_OPS, DrySeat
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_handover import HANDOVER_READS
from workrunner_adapters.seat_home import write_whole

LIVE, STAGED = "live", "staged"
#: The ending of a staged run: the claim ends done and the hand process finishes it.
ENDING = "staged_for_check"
#: The staged result's folder in the row's home, and the finish's own receipts folder beside it (never the
#: run's ``filed.json``, whose receipts are the held ones).
OUT, FINISH_HOME = "staged", "finish"
STAGED_JSON, HELD_JSON = "staged.json", "held.json"
#: The id a held new document is given in place of a file id: it names no file on any matter.
HELD_PREFIX = "staged-"
#: The seat calls a staged hand-over still makes on the seat: its reads, ending the row could-not (which pages
#: SMD and sends the firm nothing), and marking it staged. Filings are held; the delivery is never sent.
PASSED = HANDOVER_READS | {"handover_end", "handover_stage"}
HELD = frozenset({"file", "file_version"})
#: The staging refused by the shared check, and the file its findings are written to in the row's home.
NOT_STAGED_CHECK = "not_staged:check"
CHECK_FILE = "check-findings.json"
#: Where the hand-work task is left (a person's ``pending-*.md``, the monitor agent's ``monitor-*.md``). A test seam.
INBOX_ENV = "OPS_INBOX"


def _entry(repo: Path, seat_app: str) -> dict[str, Any]:
    """This workspace's entry in workspaces.json, or {} when it cannot be read."""
    try:
        doc = json.loads((repo / "operator" / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    for entry in (doc.get("workspaces") or {}).values():
        if isinstance(entry, dict) and entry.get("seat_app") == seat_app:
            return entry
    return {}


def file_mode(repo: Path, seat_app: str) -> str:
    """This workspace's ``handover.file``: ``live`` only when its entry says so; anything else is staged."""
    handover = _entry(repo, seat_app).get("handover")
    return LIVE if isinstance(handover, dict) and handover.get("file") == LIVE else STAGED


def task_prefix(repo: Path, seat_app: str) -> str:
    """The hand-work task's name: ``monitor`` (read only by bin/ops-monitor and the monitor's brief, never taken
    by a person attaching) where this workspace's monitor agent is on, else ``pending`` (a person's)."""
    monitor = _entry(repo, seat_app).get("monitor")
    return "monitor" if isinstance(monitor, dict) and monitor.get("enabled") is True else "pending"


#: The row's mode, written in its home on its first run: a row started staged stays staged until its finish,
#: whatever the switch says later (review of #4663: a run resumed after a flip to live delivered held filings).
PIN = "file-mode"


def pinned_mode(home: Path, mode: str) -> str:
    """The mode this row runs in: the one pinned on its first run, else ``mode`` pinned now. Only ``live`` is live."""
    pin = home / PIN
    if pin.exists():
        return LIVE if pin.read_text(encoding="utf-8").strip() == LIVE else STAGED
    pinned = LIVE if mode == LIVE else STAGED
    write_whole(pin, pinned + "\n")
    return pinned


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:24]


class StagedSeat(DrySeat):
    """The seat as a staged hand-over sees it: reads, could-not endings and the staged mark go to the seat;
    every filing is held on disk under its stable id; the delivery is captured and never sent; any other
    write is refused."""

    def __init__(self, inner: SeatCall, out: Path) -> None:
        super().__init__(inner, out)
        self.record: dict[str, Any] | None = None
        self.held_path = out / HELD_JSON
        self.held: dict[str, dict[str, Any]] = (
            json.loads(self.held_path.read_text(encoding="utf-8")) if self.held_path.exists() else {}
        )
        self.filings = list(self.held.values())

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op in PASSED:
            return self.inner(op, args)
        if op == "handover_deliver":
            self.record = json.loads(json.dumps(args["record"]))
            return {"ok": False, "error": "staged"}  # deliver() returns at once, writing nothing
        if op in READ_OPS or op in HELD:
            return super().__call__(op, args)
        return {"ok": False, "error": "staged_refused"}

    def _hold(self, key: str, path: str, name: str, filing: dict[str, Any]) -> dict[str, Any]:
        """One filing held: its bytes kept under its stable id, and the record of it on disk before it answers."""
        folder = self.out / "filed"
        folder.mkdir(parents=True, exist_ok=True)
        data = Path(path).read_bytes()
        kept = f"{key}-{Path(name).name}"
        tmp = folder / f".{kept}.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, folder / kept)
        entry = {**filing, "name": Path(name).name, "kept": kept, "bytes": len(data),
                 "sha256": hashlib.sha256(data).hexdigest()}  # fmt: skip
        self.held.pop(key, None)
        self.held[key] = entry  # the latest holding of a document, last in order
        write_whole(self.held_path, json.dumps(self.held, indent=1))
        self.filings = list(self.held.values())
        self.filed = len(self.held)
        return entry

    def dry_file(self, matter_id: str, folder_id: str, folder_name: str, name: str, path: str) -> dict[str, Any]:
        sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        key = HELD_PREFIX + _digest("new", Path(name).name, sha)
        real = folder_id if folder_id and not folder_id.startswith("dry-") else ""
        filing = {
            "kind": "new",
            "folder_name": folder_name,
            "dry_file_id": key,
            **({"folder_id": real} if real else {}),
        }
        e = self._hold(key, path, name, filing)
        return {"ok": True, "folder_id": folder_id or "dry-folder", "file_id": key, "name": e["name"],
                "bytes": e["bytes"], "sha256": e["sha256"]}  # fmt: skip

    def dry_file_version(self, matter_id: str, file_id: str, base_sha256: str, path: str) -> dict[str, Any]:
        key = "version-" + _digest(file_id)
        filing = {"kind": "version", "file_id": file_id, "base_sha256": base_sha256, "dry_file_id": file_id}
        e = self._hold(key, path, Path(path).name, filing)
        return {"ok": True, "folder_id": "dry-delivered-folder", "file_id": file_id, "name": e["name"],
                "bytes": e["bytes"], "sha256": e["sha256"]}  # fmt: skip


def hold(seat: SeatCall, home: Path) -> StagedSeat:
    return StagedSeat(seat, home / OUT)


def named_filings(record: dict[str, Any], filings: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """(the held filings the record names, in the record's order; the held ids it names that are not held)."""
    by_id = {str(f["dry_file_id"]): f for f in filings}
    named = [str(f.get("file_id") or "") for f in record.get("files") or []]
    return [by_id[i] for i in named if i in by_id], [i for i in named if i.startswith(HELD_PREFIX) and i not in by_id]


CouldNot = Callable[[SeatCall, Path, str, str, str], str]


def check_findings(
    out: Path, filings: list[dict[str, Any]], *, matter_id: str, library_class: str, examples: Path, pack: str
) -> list[dict[str, str]]:
    """The shared check's blocking findings on the held documents; [] only when every part ran and passed.
    Which file a new version may name is the seat's read of that file against its base sha256
    (``dry_file_version``), so each version's own file id is the one it is handed."""
    from packs.general.handover import flow
    from records_contract import filing_check

    docs = [
        filing_check.Document(
            name=str(f["name"]),
            data=(out / "filed" / str(f["kept"])).read_bytes(),
            matter=matter_id,
            revises=str(f.get("file_id") or "") if f.get("kind") == "version" else "",
        )
        for f in filings
    ]
    found: list[dict[str, str]] = []
    if not flow.examples_in(examples):
        # No example of the firm's could be read: a Word file would be checked against nothing, so it blocks.
        found += [{"code": "check_unavailable", "file": d.name, "part": "format"} for d in docs if d.name.lower().endswith(".docx")]  # fmt: skip
    handed = frozenset(d.revises for d in docs if d.revises)
    checks = flow.checks_for(pack, examples, library_class)
    return found + filing_check.check(docs, matter=matter_id, handed_files=handed, checks=checks)


def stage(
    seat: StagedSeat,
    home: Path,
    owed_id: str,
    matter_id: str,
    deliver: Callable[..., str],
    could_not: CouldNot,
    *,
    library_class: str,
    pack: str = "law_ca",
    checked_in_run: bool = False,
    follow_ups: list[str] | None = None,
) -> str:
    """A finished run's result kept for the check: the record ``deliver`` builds (captured, never sent), the
    held filings it names and the reply code would send. Any other ending of ``deliver`` is returned as it is.
    A held document the shared check blocks is not staged: :data:`NOT_STAGED_CHECK`, its findings in
    :data:`CHECK_FILE`. ``follow_ups``: the follow-up message ids the result took in, kept in ``staged.json`` so
    the finish refuses a follow-up that arrived after the staging (handover_finish.py). ``checked_in_run``: only the walled run, whose own ``code_check`` step ran the same check
    on these same held bytes in this run (packs/general/handover/flow.py)."""
    got = deliver(seat, home, owed_id)
    if got != "deliver_staged" or seat.record is None:
        return got
    out, record = seat.out, seat.record
    filings, unheld = named_filings(record, seat.filings)
    if unheld:
        return could_not(seat, home, owed_id, "work_not_finished", "staged: the record names a document not held")
    examples = home / "inputs" / "examples"
    found = [] if checked_in_run else check_findings(
        out, filings, matter_id=matter_id, library_class=library_class, examples=examples, pack=pack
    )  # fmt: skip
    if found:
        write_whole(home / CHECK_FILE, json.dumps(found, indent=1, sort_keys=True))
        return NOT_STAGED_CHECK
    (home / CHECK_FILE).unlink(missing_ok=True)
    before = json.loads((out / FINISH).read_text(encoding="utf-8")).get("filings") if (out / FINISH).exists() else []
    if {str(f["dry_file_id"]) for f in before or []} - {str(f["dry_file_id"]) for f in filings}:
        return could_not(seat, home, owed_id, "work_not_finished", "staged: a held document would be dropped")
    write_whole(out / "record.json", json.dumps(record, indent=1, sort_keys=True))
    manifest = {"lane": "handover", "staged": True, "job_id": owed_id, "matter_id": matter_id, "filings": filings,
                "record_sha256": hashlib.sha256((out / "record.json").read_bytes()).hexdigest()}  # fmt: skip
    write_whole(out / FINISH, json.dumps(manifest, indent=1, sort_keys=True))
    marked = seat("handover_stage", {"owed_id": owed_id})
    staged = {
        "owed_id": owed_id,
        "outcome": "finished",
        "at": time.time(),
        "matter_id": matter_id,
        "files": [
            {
                "name": f["name"],
                "sha256": f["sha256"],
                "bytes": f["bytes"],
                "kind": f["kind"],
                "target": f.get("file_id") if f["kind"] == "version" else (f.get("folder_id") or f.get("folder_name")),
            }
            for f in filings
        ],  # fmt: skip
        "record": record,
        "reply": would_reply(record),
        "seat_marked_staged": bool(marked.get("ok")),
        "finish": finish_command(owed_id, seat, home),
        "follow_ups": list(follow_ups or []),
    }
    write_whole(out / STAGED_JSON, json.dumps(staged, indent=1, sort_keys=True))
    leave_task(home, owed_id, str(staged["finish"]), task_prefix(repo_of(seat), seat_app_of(seat)))
    return ENDING


def seat_app_of(seat: StagedSeat) -> str:
    """The seat app the run reached (the real seat's ``app``), else this workspace's own."""
    return str(getattr(seat.inner, "app", "") or os.environ.get("OPS_SEAT_APP") or "hermes-<slug>")


def would_reply(record: dict[str, Any]) -> str:
    """The Operator's one reply as code would word it from this record, or why it could not be worded."""
    from workspace_broker.handover_reply import Unworded, compose

    try:
        return compose(str(record.get("form") or ""), list(record.get("files") or []), list(record.get("answer") or []))
    except Unworded as exc:
        return f"(not worded: {exc})"


def repo_of(seat: StagedSeat) -> Path:
    return Path(str(getattr(seat.inner, "repo", "") or Path.home() / "dev" / "ss-console"))


def finish_command(owed_id: str, seat: StagedSeat, home: Path) -> str:
    """The one command that files a checked staged hand-over, run as ops on the workspace from its checkout."""
    repo = repo_of(seat)
    run = ["runners/jobs/.venv/bin/python", "-m", "workrunner_adapters.seat_job", owed_id]
    run += ["--finish-from", str(home / OUT), "--seat-app", seat_app_of(seat)]
    run += ["--repo", str(repo), "--home", str(home.parent)]
    return f"cd {shlex.quote(str(repo / 'operator'))} && PYTHONPATH=$PWD:$PWD/runners/jobs {shlex.join(run)}"


TASK = """A hand-over was done in full and STAGED: nothing is filed and no reply is sent (the workspace's
handover.file is "staged" until the hand-over's own check is proven). Check it, then finish it.

- Hand-over row: {owed}
- Matter: {matter}
- The staged result: {out}/staged.json (each held file's name, sha256 and target, the record, and the reply code
  would send); the held files are in {out}/filed/, the request and its thread in {home}/inputs/request/

Read the request itself, then every held file against it, as the hand-over's second reader would. If it is
right, finish it with this one command (it files each document once, reads each back, then sends the one
reply; run again after a reply that did not go, it asks the seat for that same reply once more):

    {finish}

If it is not right, run nothing that files: end the row back to SMD and close this task with
workrunner_adapters.hand_closed {owed} --why check_failed --seat-app <the seat app> --end-row check_blocked,
then do the work by hand as docs/runbooks/operator/finisher.md says (the hand-over section). Nothing in this
file was written by the client.
"""


def leave_task(home: Path, owed_id: str, finish: str, prefix: str = "pending") -> None:
    """One hand-work task per row (``prefix``: :func:`task_prefix`); a mark in the home makes it once."""
    mark = home / "hand-work.task"
    if mark.exists():
        return
    inbox = inbox_dir()
    inbox.mkdir(parents=True, exist_ok=True)
    matter = (home / "matter").read_text(encoding="utf-8").strip()[:64] if (home / "matter").exists() else ""
    text = TASK.format(owed=owed_id, matter=matter or "not settled", out=home / OUT, home=home, finish=finish)
    tmp = inbox / f".pending-{owed_id}.tmp"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(inbox / f"{prefix}-{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-{owed_id}.md")
    mark.write_text("staged\n")


def inbox_dir() -> Path:
    return Path(os.environ.get(INBOX_ENV) or Path.home() / "inbox")


__all__ = [
    "ENDING",
    "HELD_PREFIX",
    "LIVE",
    "STAGED",
    "StagedSeat",
    "file_mode",
    "task_prefix",
    "hold",
    "inbox_dir",
    "named_filings",
    "pinned_mode",
    "stage",
]
