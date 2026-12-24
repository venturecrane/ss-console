"""The signer scans of one workspace held to the seat's load, and one matter's reads shared by its rows (2026-12-23).

LOAD. A scan pulls only while it holds two locks under ``~/workrunner/.signer-scan/``: its matter's (one scan pulling
per matter at a time) and one of :data:`SLOTS` workspace slots (at most that many scans pulling at once). It takes them
before its first pull, waiting within its own wall, and keeps them until its loop ends. A scan that reads only files
already on disk, carried reads, or a rehearsal takes neither.

SHARED READS. What any row's scan read of a matter's saved emails, for a signer against a roster, is kept in
``~/workrunner/.signer-scan/m-<matter digest>/carry.json`` (finished reads only, never one begun and not finished). A
later row of the same matter, signer and roster takes each unchanged (id, saved date) from it instead of pulling. It
holds the signer's message text and stays on the workspace. Its ``.DELIVERED`` marker is rewritten with today's date at
each write, so the daily sweep (bin/ops-sweep) removes the folder 30 days after its last use, as it removes a row home.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO, Any

from workrunner_adapters import signer_read as rd

SHARED = ".signer-scan"
#: Scans pulling at once on one workspace.
SLOTS = 2
#: How often a scan waiting for its matter or a slot tries again.
GATE_EVERY_S = 5


def root(home: Path) -> Path:
    """The workspace's shared folder, beside the row homes (a row home is ``~/workrunner/<row>``)."""
    return home.parent / SHARED


def _digest(matter: str) -> str:
    return hashlib.sha256(matter.encode("utf-8")).hexdigest()[:24]


def _try(path: Path) -> IO[str] | None:
    f = path.open("a", encoding="utf-8")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


class Gate:
    """The matter's lock and a workspace slot, taken once before a scan's first pull."""

    def __init__(self, home: Path, matter: str) -> None:
        self.dir, self.matter, self.held = root(home), _digest(matter), list[IO[str]]()

    def enter(self, until: float, stop: Callable[[], bool]) -> bool:
        """Whether both are held, waiting until ``until`` (time.monotonic) at most."""
        if self.held:
            return True
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        while not stop():
            mine = self.held[0] if self.held else _try(self.dir / f"m-{self.matter}.lock")
            if mine is not None:
                self.held = [mine]
                slot = next((f for n in range(SLOTS) if (f := _try(self.dir / f"slot-{n}.lock"))), None)
                if slot is not None:
                    self.held.append(slot)
                    return True
            if time.monotonic() + GATE_EVERY_S > until:
                break
            time.sleep(GATE_EVERY_S)
        self.leave()
        return False

    def leave(self) -> None:
        for f in self.held:
            f.close()  # the lock goes with it
        self.held = []


def _folder(home: Path, matter: str) -> Path:
    return root(home) / f"m-{_digest(matter)}"


def carried(home: Path, matter: str, signer: str, key: str) -> dict[str, dict[str, Any]]:
    """The matter's finished reads for this signer and roster, by email id."""
    got = rd.carried(_folder(home, matter) / "carry.json", signer, key)
    return {k: v for k, v in got.items() if isinstance(v.get("said"), list)}


@contextlib.contextmanager
def _locked(path: Path) -> Iterator[None]:
    with path.open("a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def share(home: Path, matter: str, signer: str, key: str, read: dict[str, dict[str, Any]]) -> None:
    """``read``'s finished entries added to the matter's, and its retention marker renewed. Never raises."""
    from workrunner_adapters.seat_home import write_whole

    done = {k: v for k, v in read.items() if isinstance(v.get("said"), list)}
    if not matter or not done:
        return
    folder = _folder(home, matter)
    with contextlib.suppress(OSError):
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _locked(root(home) / f"m-{_digest(matter)}.carry.lock"):
            rd.keep(folder / "carry.json", signer, key, {**carried(home, matter, signer, key), **done})
            write_whole(folder / ".DELIVERED", time.strftime("%Y-%m-%d") + "\n")


__all__ = ["SLOTS", "Gate", "carried", "root", "share"]
