"""One request's record: a folder with one state file, kept where the agents may not write (``~/state/monitor``).

    python -m document_deliverables.coordinator.record --seat-app A       every request, one line each (:func:`listed`)

``state.json`` holds each finished step's words, written before the next step starts, so a killed run goes on from there.
``lock`` is held while a run of the request, or the agent it started, lives: it is not started again, and
bin/ops-supervisor does not change the checkout. SMD is told and a task closed here.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import document_deliverables
from document_deliverables.delivery import save
from document_deliverables.coordinator import limit, ready_made, take
from document_deliverables.library import reading
from document_deliverables.plumbing import LIBRARY, PAUSED, firm
from document_deliverables.coordinator.thread import ROW_ID, read_json, text_of, whole

ROW = re.compile(ROW_ID.pattern + "$")
SLUG_FILE = Path("/etc/smd-ops-workspace")


def slug() -> str:
    """The workspace's name, as bin/ops-supervisor reads it."""
    return os.environ.get("OPS_WORKSPACE_SLUG", "") or text_of(SLUG_FILE).strip()


@dataclass
class Place:
    """This workspace: the ops user's home, the checkout, the seat and the model."""

    repo: Path
    seat_app: str
    model: str
    home: Path = field(default_factory=Path.home)

    def switch(self) -> bool:
        """Whether ``monitor.eight`` for this seat in workspaces.json is ``standalone``. Any other word is off: a request
        not taken here is not started, and the hourly health check says so once it has not moved for two hours."""
        return firm.block(self.repo, self.seat_app, "monitor").get("eight") == take.STANDALONE

    def tasks(self) -> list[tuple[str, Path]]:
        """Every open request's id and its task, oldest first."""
        found = sorted((self.home / "inbox").glob("task-monitor-*.md"))
        return [(m.group(), t) for t in found if (m := ROW.search(t.stem))]

    def open_rows(self) -> list[str]:
        """The open requests and scheduled runs. Switched off, those taken here are still theirs: nothing else ends them."""
        rows = [row for row, _task in self.tasks()]
        return rows if self.switch() else [r for r in rows if take.route(self.home / "workrunner" / r)]


def place_from(argv: list[str] | None, prog: str, *more: str) -> tuple[Place, argparse.Namespace]:
    ap = argparse.ArgumentParser(prog=f"python -m {prog}")
    for name in more:
        ap.add_argument(name)
    for flag in ("--seat-app", "--repo", "--model"):
        ap.add_argument(flag, required=True)
    ap.add_argument("--home", default="", help="as bin/ops-supervisor names it: ~/workrunner")
    a = ap.parse_args(argv)
    return Place(Path(a.repo), a.seat_app, a.model), a


class Record:
    def __init__(self, place: Place, row: str) -> None:
        self.place, self.row = place, row
        self.dir = place.home / "state" / "monitor" / "eight" / row
        self.home = place.home / "workrunner" / row
        self.work = place.home / "work" / slug() / f"handover-{row}"
        self.lock = -1
        self.state = self._read()

    def _read(self) -> dict[str, Any]:
        try:
            return json.loads((self.dir / "state.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return dict(step="", said={}, steps={}, opened=time.time(), restarts=0, stopped="", told="")

    def save(self, **now: Any) -> None:
        """``steps``: each paid run and the step open when it was set aside, for the report of what a request cost."""
        if self.state["step"] and "steps" in self.state:
            for run in (self.home / limit.RUNS).glob("*.given"):
                self.state["steps"].setdefault(run.stem, self.state["step"])
        self.state.update(now, at=time.time())
        whole(self.dir / "state.json", json.dumps(self.state, indent=1))

    def result(self) -> dict[str, Any]:
        """The Worker's hand-back; {} when there is none that can be read."""
        got = read_json(self.work / "result.json", {})
        return got if isinstance(got, dict) else {}

    def chosen(self, files: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What the Library chose for each document's kind; for one of a kind never laid out, all that it chose."""
        every = {p.parent.name: read_json(p, {}) for p in (self.home / LIBRARY).glob(f"*/{reading.CHOICE}")}
        kinds = [reading.slot(f.get("kind")) for f in files]
        return [c for k in kinds for c in ([every[k]] if k in every else every.values())]

    def take(self) -> bool:
        """This process now runs the request; False when another, or an agent one left behind, still does."""
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock = os.open(self.dir / "lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.lock)
            return False
        self.state = self._read()
        return True

    def drop(self) -> None:
        os.close(self.lock)

    def tell_smd(self, code: str, line: str) -> None:
        """A task for SMD (bin/ops-supervisor ``to_smd``), a page of the code alone: the line may hold client words."""
        held = self.home / "staged" / "filed"
        names = "; ".join(sorted(p.name + self._sent(p) for p in held.iterdir())) if held.is_dir() else ""
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        said = f"Row: {self.row}\nEnding: {code}\n{line}\nRecord: {self.dir}\nWork: {self.work}\nStaged documents: "
        whole(self.place.home / "inbox" / f"pending-{stamp}-{self.row}-person.md", f"{said}{names or 'none'}\n")
        page(f"monitor {self.row} {code}")

    def _sent(self, staged: Path) -> str:
        """The mark of a staged document (``<n> <name>``) whose save has a receipt. A receipt is there before its send,
        so it says to look, and never that the document is surely there."""
        sent = (n := staged.name.partition(" ")[0]).isdigit() and save.receipt(self.home, f"file-{int(n) - 1}").exists()
        return " (already saved or sent: look on the matter before saving it again)" if sent else ""

    def close(self, how: str) -> None:
        """The request's task closed with its outcome, as bin/ops-supervisor ``close`` does."""
        self.save(ended=how)
        for task in (self.place.home / "inbox").glob(f"task-monitor-*-{self.row}.md"):
            with (self.place.home / "outbox" / task.name).open("a", encoding="utf-8") as out:
                out.write(f"MONITOR {self.row} {how} at={time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}\n")
            task.rename(task.with_name(f"closed-{task.name.removeprefix('task-')}"))


def listed(place: Place) -> list[str]:
    """``EIGHT <row> <step> <seconds since it last moved> <open|how it ended> <run|->`` for every request that has a record
    or an open task, then ``EIGHTLISTED``. ``run``: a ready-made run goes on. Step ``unreadable``: its record cannot be read.
    An open one, told by the inbox alone, that its seat holds is ``stopped:<a word of PAUSED>``, and still goes on."""
    at, waiting = place.home / "state" / "monitor" / "eight", sorted((place.home / "inbox").glob("monitor-*.md"))
    tasks = {m.group(): t for t in waiting if (m := ROW.search(t.stem))} | dict(place.tasks())
    out = []
    for row in sorted({p.name for p in at.glob("*") if ROW.fullmatch(p.name)} | set(tasks)):
        try:
            state = Record(place, row).state
            step, moved, how, stop = state["step"] or "-", state.get("at"), state.get("ended"), state.get("stopped", "")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            step, moved, how, stop = "unreadable", None, "", ""
        if moved is None:  # taken, and not begun
            left = (at / row / take.ROUTE, tasks.get(row), at / row)  # none: its task was claimed as this was read
            moved = next((p.stat().st_mtime for p in left if p and p.exists()), time.time())
        run = "run" if ready_made.running(place.home / "workrunner" / row) else "-"
        now = f"stopped:{stop}" if f"{stop}".removeprefix("seat_error_") in PAUSED else "open"
        how = now if row in tasks else how or "closed"
        out.append(f"EIGHT {row} {step.replace(' ', '-')} {time.time() - moved:.0f} {how} {run}")
    return [*out, "EIGHTLISTED"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.coordinator.record")
    ap.add_argument("--seat-app", default="", help="the seat of this workspace; the list is the same without it")
    ap.add_argument("--repo", default=str(Path(document_deliverables.__file__).resolve().parent.parent))
    a = ap.parse_args(argv)
    print("\n".join(listed(Place(Path(a.repo), a.seat_app, ""))))
    return 0


def page(words: str) -> None:
    if not (url := os.environ.get("OPS_HC_URL")):
        print(f"no OPS_HC_URL; not paged: {words}")
        return
    cmd = ["curl", "-fsS", "-m", "10", "--retry", "3", "--data-raw", words, "--config", "-"]  # the url, on its stdin
    got = subprocess.run(cmd, input=f'url = "{url}/fail"', text=True, stdout=subprocess.DEVNULL, check=False)  # noqa: S603 - no shell: fixed curl flags and our own code words
    if got.returncode:
        print(f"page failed: {words}")


if __name__ == "__main__":
    raise SystemExit(main())
