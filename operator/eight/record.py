"""One request's record: a folder with one state file, kept where the agents may not write (``~/state/monitor``).

    python -m eight.record --seat-app A       every request, one line each (:func:`listed`)

``state.json`` holds each finished step's words, written before the next step starts, so a run killed anywhere goes on
from there. ``lock`` is held while a run of the request, or the agent it started, lives: it is not started again, and
bin/ops-monitor neither changes the checkout nor starts a lead. SMD is told and a task closed here, where it does both.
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

from eight import save
from eight.plumbing import ready_made, take
from eight.plumbing.thread import whole

ROW = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}$")
SLUG_FILE = Path("/etc/smd-ops-workspace")


def slug() -> str:
    """The workspace's name, as bin/ops-monitor reads it."""
    given = os.environ.get("OPS_WORKSPACE_SLUG", "")
    return given or (SLUG_FILE.read_text(encoding="utf-8").strip() if SLUG_FILE.is_file() else "")


@dataclass
class Place:
    """This workspace: the ops user's home, the checkout, the seat and the model."""

    repo: Path
    seat_app: str
    model: str
    home: Path = field(default_factory=Path.home)

    def switch(self) -> bool:
        """Whether ``monitor.eight`` for this seat in workspaces.json is ``standalone``: any other word is off, and
        then nothing is started: a Coordinator already running goes on, one that stopped is not started again, and the
        hourly health check says so once its request has not moved for two hours."""
        path = self.repo / "operator" / "ops-machine" / "workspaces.json"
        spaces = json.loads(path.read_text(encoding="utf-8"))["workspaces"].values()
        said = [w.get("monitor", {}).get("eight") for w in spaces if w.get("seat_app") == self.seat_app]
        return said[:1] == [take.STANDALONE]

    def tasks(self) -> list[tuple[str, Path]]:
        """Every open request's id and its task, oldest first."""
        found = sorted((self.home / "inbox").glob("task-monitor-*.md"))
        return [(m.group(), t) for t in found if (m := ROW.search(t.stem))]

    def open_rows(self) -> list[str]:
        """The eight components' open requests. Switched off, those taken here are still theirs: nothing else can read
        their receipts, and would save the same document again."""
        rows = [row for row, _task in self.tasks()]
        return rows if self.switch() else [r for r in rows if take.route(self.home / "workrunner" / r)]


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
            return {"step": "", "said": {}, "opened": time.time(), "restarts": 0, "stopped": "", "told": ""}

    def save(self, **now: Any) -> None:
        self.state.update(now, at=time.time())
        whole(self.dir / "state.json", json.dumps(self.state, indent=1))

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
        """A task for SMD (bin/ops-monitor ``to_smd``), and a page of the code alone: the line may hold client words."""
        held = self.home / "staged" / "filed"
        names = "; ".join(sorted(p.name + self._sent(p) for p in held.iterdir())) if held.is_dir() else ""
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        whole(
            self.place.home / "inbox" / f"pending-{stamp}-{self.row}-person.md",
            f"Row: {self.row}\nEnding: {code}\n{line}\nRecord: {self.dir}\nWork: {self.work}\n"
            f"Staged documents: {names or 'none'}\n",
        )
        page(f"monitor {self.row} {code}")

    def _sent(self, staged: Path) -> str:
        """The mark of a staged document (``<n> <name>``) whose save has a receipt. A receipt is there before its send,
        so it says to look, and never that the document is surely there."""
        n = staged.name.partition(" ")[0]
        sent = n.isdigit() and save.receipt(self.home, f"file-{int(n) - 1}").exists()
        return " (already saved or sent: look on the matter before saving it again)" if sent else ""

    def close(self, how: str) -> None:
        """The request's task closed with its outcome, as bin/ops-monitor ``close`` does."""
        self.save(ended=how)
        for task in (self.place.home / "inbox").glob(f"task-monitor-*-{self.row}.md"):
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            with (self.place.home / "outbox" / task.name).open("a", encoding="utf-8") as out:
                out.write(f"MONITOR {self.row} {how} at={stamp}\n")
            task.rename(task.with_name(f"closed-{task.name.removeprefix('task-')}"))


def listed(place: Place) -> list[str]:
    """``EIGHT <row> <step> <seconds since it last moved> <open|how it ended> <run|->`` for every request that has a record
    or an open task, ``run`` while a ready-made run goes on; then ``EIGHTLISTED``, without which the list is not whole. Ids
    and codes only. A record that cannot be read has the step ``unreadable``, and hides no other. Open is told by the
    inbox alone, whatever the switch says: a task bin/ops-monitor has not claimed (``monitor-*``) is as open as one it has,
    and is listed with no record too, for nothing else would ever say that nobody works on it."""
    at, waiting = place.home / "state" / "monitor" / "eight", sorted((place.home / "inbox").glob("monitor-*.md"))
    tasks = {m.group(): t for t in waiting if (m := ROW.search(t.stem))} | dict(place.tasks())
    out = []
    for row in sorted({p.name for p in at.glob("*") if ROW.fullmatch(p.name)} | set(tasks)):
        try:
            state = Record(place, row).state
            step, moved, how = state["step"] or "-", state.get("at"), state.get("ended") or "closed"
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            step, moved, how = "unreadable", None, "closed"
        if moved is None:  # taken, and not begun
            moved = next(
                (p.stat().st_mtime for p in (at / row / take.ROUTE, tasks.get(row), at / row) if p and p.exists()),
                time.time(),  # its task was claimed as this was read
            )
        run = "run" if ready_made.running(place.home / "workrunner" / row) else "-"
        out.append(
            f"EIGHT {row} {step.replace(' ', '-')} {time.time() - moved:.0f} {'open' if row in tasks else how} {run}"
        )
    return [*out, "EIGHTLISTED"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eight.record")
    ap.add_argument("--seat-app", default="", help="the seat of this workspace; the list is the same without it")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[2]))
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
