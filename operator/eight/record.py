"""One request's record: a folder with one state file, kept where the agents may not write (``~/state/monitor``).

``state.json`` holds each finished step's words, written before the next step starts, so a run killed anywhere goes on
from there. ``lock`` is held while a run of the request lives; the agent it started holds it too, so a request whose
Coordinator died is not started again while its agent still works, and bin/ops-monitor neither changes the checkout nor
starts a lead under it. SMD is told and a task is closed here, in the same
places bin/ops-monitor does both.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.still_ours import slug

ROW = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}$")


@dataclass
class Place:
    """This workspace: the ops user's home, the checkout, the seat and the model."""

    repo: Path
    seat_app: str
    model: str
    home: Path = field(default_factory=Path.home)

    def switched_on(self) -> bool:
        """``monitor.eight`` for this seat in workspaces.json, beside today's route switches; absent is off."""
        path = self.repo / "operator" / "ops-machine" / "workspaces.json"
        spaces = json.loads(path.read_text(encoding="utf-8"))["workspaces"].values()
        return any(w.get("seat_app") == self.seat_app and w.get("monitor", {}).get("eight") is True for w in spaces)

    def open_rows(self) -> list[str]:
        tasks = sorted((self.home / "inbox").glob("task-monitor-*.md"))
        return [m.group() for t in tasks if (m := ROW.search(t.stem))]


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
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state.update(now, at=time.time())
        write_whole(self.dir / "state.json", json.dumps(self.state, indent=1))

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
        """A task for SMD (bin/ops-monitor ``to_smd``) and one page. The page carries the code alone; the line, which
        may hold the client's words, stays on this machine."""
        held = self.home / "staged" / "filed"
        names = "; ".join(sorted(p.name for p in held.iterdir())) if held.is_dir() else ""
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        write_whole(
            self.place.home / "inbox" / f"pending-{stamp}-{self.row}-person.md",
            f"Row: {self.row}\nEnding: {code}\n{line}\nRecord: {self.dir}\nWork: {self.work}\n"
            f"Staged documents: {names or 'none'}\n",
        )
        page(f"monitor {self.row} {code}")

    def close(self, how: str) -> None:
        """The request's task closed with its outcome, as bin/ops-monitor ``close`` does."""
        for task in (self.place.home / "inbox").glob(f"task-monitor-*-{self.row}.md"):
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            with (self.place.home / "outbox" / task.name).open("a", encoding="utf-8") as out:
                out.write(f"MONITOR {self.row} {how} at={stamp}\n")
            task.rename(task.with_name(f"closed-{task.name.removeprefix('task-')}"))


def page(words: str) -> None:
    if not (url := os.environ.get("OPS_HC_URL")):
        print(f"no OPS_HC_URL; not paged: {words}")
        return
    cmd = ["curl", "-fsS", "-m", "10", "--retry", "3", "--data-raw", words, "--config", "-"]  # the url, on its stdin
    got = subprocess.run(cmd, input=f'url = "{url}/fail"', text=True, stdout=subprocess.DEVNULL, check=False)  # noqa: S603 - no shell: fixed curl flags and our own code words
    if got.returncode:
        print(f"page failed: {words}")
