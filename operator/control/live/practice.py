"""The firm's practice system on the seat: the file door's calls, made by a program of the connector's own
(practice_worker.py), which starts at the first call and is kept until :meth:`Practice.close`.

Its settings are the ones the seat was given (``SMOKEBALL_*`` in root's environment, from the seat's customer.yaml)
and the shared token file, never a running gateway's: a gateway that is restarting costs no filing a try.
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from control.ports import FileRow, Folder, PortFailed, ReadBack

WORKER = Path(__file__).with_name("practice_worker.py")
TOKEN = "/run/smd-smokeball-token/refresh_token"
ACTOR_ENV = "SMD_DIRECT_WRITE_ACTOR"
ACTOR = "request-control"
_KEEP = ("PATH", "LANG", "HOME", "SSL_CERT_FILE", "SSL_CERT_DIR")
#: One call, its rate-limit waits and a large file's bytes included.
CALL_S = 900.0


def loops_env(proc: Path = Path("/proc")) -> dict[str, str]:
    """The settings as root's own loop was given them, for a command that came over ssh and was given none."""
    for at in proc.glob("[0-9]*"):
        try:
            if at.stat().st_uid == 0 and b"root_pollers" in (at / "cmdline").read_bytes().split(b"\0"):
                pairs = (p.partition(b"=") for p in (at / "environ").read_bytes().split(b"\0"))
                return {k.decode(): v.decode() for k, _, v in pairs if k.startswith(b"SMOKEBALL_")}
        except (OSError, ValueError):
            continue
    return {}


def worker_env(env: Mapping[str, str] = os.environ) -> dict[str, str]:
    from shared.connector_check import _TOKEN_FILE_ENV
    from shared.gateway_identity import SOCKET_ENV  # the connector records each write through it

    said = {k: v for k, v in env.items() if k in (*_KEEP, SOCKET_ENV) or k.startswith("SMOKEBALL_")}
    if not any(k.startswith("SMOKEBALL_") for k in said):
        said |= loops_env()
    return {_TOKEN_FILE_ENV["smokeball"][0]: TOKEN, **said, ACTOR_ENV: ACTOR}


def start(python: str) -> Callable[[], subprocess.Popen[bytes]]:
    def begin() -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603 - a fixed argv, no shell
            [python, "-I", str(WORKER)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=worker_env(),
        )  # fmt: skip

    return begin


class _Line:
    """One worker, one call at a time. A worker that dies or is late is let go, and the next call starts another."""

    def __init__(self, begin: Callable[[], subprocess.Popen[bytes]], call_s: float) -> None:
        self._begin, self._call_s = begin, call_s
        self._worker: subprocess.Popen[bytes] | None = None
        self._rest = b""
        self._one = threading.Lock()

    def ask(self, said: dict[str, Any], begun: Callable[[str], None] | None = None) -> Any:
        with self._one:
            until = time.monotonic() + self._call_s
            try:
                self._tell(said)
                got = self._hear(until)
                if "begun" in got and begun is not None:
                    begun(got["begun"])  # raising here leaves the file with no bytes: the worker is let go below
                    self._tell({"go": True})
                    got = self._hear(until)
            except (OSError, ValueError):
                self._let_go()
                raise PortFailed("practice_unreached") from None
            except BaseException:
                self._let_go()
                raise
        if got.get("ok") is not True:
            raise PortFailed(str(got.get("code") or "practice_unreached"))
        return got.get("value")

    def _tell(self, said: dict[str, Any]) -> None:
        if self._worker is None or self._worker.poll() is not None:
            self._let_go()
            self._worker = self._begin()
        assert self._worker.stdin is not None
        self._worker.stdin.write(json.dumps(said).encode() + b"\n")
        self._worker.stdin.flush()

    def _hear(self, until: float) -> dict[str, Any]:
        assert self._worker is not None and self._worker.stdout is not None
        out = self._worker.stdout.fileno()
        while b"\n" not in self._rest:
            left = until - time.monotonic()
            if left <= 0 or not select.select([out], [], [], left)[0]:
                raise OSError("late")
            chunk = os.read(out, 1 << 16)
            if not chunk:
                raise OSError("gone")
            self._rest += chunk
        line, _, self._rest = self._rest.partition(b"\n")
        got = json.loads(line)
        if not isinstance(got, dict):
            raise ValueError("not an answer")
        return got

    def _let_go(self) -> None:
        worker, self._worker, self._rest = self._worker, None, b""
        if worker is None:
            return
        worker.kill()
        worker.wait()
        for end in (worker.stdin, worker.stdout):
            if end is not None:
                try:
                    end.close()
                except OSError:
                    pass

    def close(self) -> None:
        with self._one:
            self._let_go()


class Practice:
    """``matters``: where a file may be, given its id, when this process has not met it (after a restart)."""

    def __init__(
        self,
        begin: Callable[[], subprocess.Popen[bytes]],
        matters: Callable[[str], Iterable[str]],
        *,
        call_s: float = CALL_S,
    ) -> None:
        self._line, self._matters = _Line(begin, call_s), matters
        self._on: dict[str, str] = {}

    def close(self) -> None:
        self._line.close()

    def folders(self, matter: str) -> list[Folder]:
        return [Folder(**f) for f in self._line.ask({"do": "folders", "matter": matter})]

    def files(self, matter: str) -> list[FileRow]:
        found = [FileRow(**f) for f in self._line.ask({"do": "files", "matter": matter})]
        self._on.update({f.file_id: matter for f in found})
        return found

    def make_folder(self, matter: str, name: str, parent_id: str) -> str:
        return self._line.ask({"do": "make_folder", "matter": matter, "name": name, "parent_id": parent_id})

    def add_file(self, matter: str, folder_id: str, name: str, path: Path, begun: Callable[[str], None]) -> str:
        def kept(file_id: str) -> None:
            self._on[file_id] = matter
            begun(file_id)

        said = {"do": "add_file", "matter": matter, "folder_id": folder_id, "name": name, "path": str(path)}
        return self._line.ask(said, kept)

    def add_version(self, file_id: str, base_version: str, path: Path) -> None:
        said = {"do": "add_version", "file_id": file_id, "base_version": base_version, "path": str(path)}
        self._line.ask({**said, "matter": self._matter(file_id)})

    def read_back(self, file_id: str) -> ReadBack:
        return ReadBack(**self._line.ask({"do": "read_back", "matter": self._matter(file_id), "file_id": file_id}))

    def move_file(self, matter: str, file_id: str, folder_id: str) -> None:
        self._line.ask({"do": "move_file", "matter": matter, "file_id": file_id, "folder_id": folder_id})

    def fetch(self, matter: str, file_id: str, path: Path) -> None:
        self._line.ask({"do": "fetch", "matter": matter, "file_id": file_id, "path": str(path)})

    def _matter(self, file_id: str) -> str:
        if file_id not in self._on:
            for matter in dict.fromkeys(m for m in self._matters(file_id) if m):
                try:
                    self._line.ask({"do": "holds", "matter": matter, "file_id": file_id})
                except PortFailed as exc:
                    if exc.code == "no_such_file":
                        continue
                    raise
                self._on[file_id] = matter
                break
            else:
                raise PortFailed("no_such_file")
        return self._on[file_id]

    # The reads that lay out the work are the workspace's: nothing on the seat makes them.

    def _elsewhere(self, *_a: Any, **_k: Any) -> Any:
        raise PortFailed("not_on_the_seat")

    cases = pull_files = page_readings = client_names = lead_attorney = library = rules = voice = _elsewhere


__all__ = ["Practice", "loops_env", "start", "worker_env"]
