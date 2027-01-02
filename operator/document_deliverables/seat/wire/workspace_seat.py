"""The seat from the firm's workspace, for a task that runs there unchanged: the seat backend ``workspace``.

The litigation task (``tasks litigate``) reads more of the firm's Smokeball than a file listing: the staff
list, the open matters, each matter's stage, its events and its folder writes. On the seat it does that with
the connector's own client (``seat.ClientSeat``). On the firm's workspace the token never leaves the seat, so
this backend is ``seat.SshSeat`` (listing, folders, the mint, the https fetch, all as before) plus the two
things the task needs from the client itself, each run ON the seat by the connector through
``operator/bin/seat-probe.sh``, which names the writer (``SMD_ACTOR``):

* ``client.get(path, **params)`` and ``client.request(method, path, params=, json=)``: one call each, its
  parsed JSON back, a refusal raised as ``RemoteApiError`` carrying the HTTP ``status`` as the connector's
  ``SmokeballApiError`` does (``litigation/stage.py`` reads it);
* ``create_folder`` and ``add_file``: the folder and the file the filing stage makes (``filing.py``), the
  file's bytes placed in the seat's /tmp for the one command (root, ``fly ssh`` with the bytes on stdin)
  and removed by the script before it writes. The filing stage reads every file back by hash as before.

Nothing here retries a write: the filing stage owns that (an outcome it cannot see is read back, never
resent). Nothing here names a firm, a matter or a kind of task.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
import subprocess
import time
from typing import Any

from document_deliverables.seat.wire import seat_bound
from document_deliverables.seat.wire.seat import SEAT_PYTHON, SENTINEL, SeatError, SshSeat

#: Who the seat-probe stamps on every write (``SMD_DIRECT_WRITE_ACTOR``): the firm's workspace.
ACTOR = "workrunner"
#: The seat's Fly app for a slug (``hermes-<slug>``).
APP_PREFIX = "hermes-"
TIMEOUT_S = 900
#: In the output of a write the seat holds (the connector's ``write_record.SEAT_PAUSED_TOKEN``), the reason's word after it.
#: Read there and not imported: a workspace may run beside a seat's connector older or newer than its own.
PAUSED_TOKEN = "@@SMD-SEAT-PAUSED@@"
_WHY = re.compile(re.escape(PAUSED_TOKEN) + r" refused \((\w+)\)")

#: What a program that broke on the seat was stopped by: the type that opens the first line after a traceback's own.
_TRACE = "Traceback (most recent call last)"
_BROKE = re.compile(r"(?m)^ .*\n(?:[A-Za-z_]\w*\.)*([A-Za-z_]\w*)(?=:|$)")

#: One connector call on the seat: argv[1] is base64 JSON {"method", "path", "params", "json"}.
_CALL_SCRIPT = r"""
import base64, json, sys
from smokeball_connector.client import build_client_from_env
q = json.loads(base64.b64decode(sys.argv[1]).decode())
try:
    got = build_client_from_env().request(q["method"], q["path"], params=q.get("params") or None, json=q.get("json"))
    print("@@SEAT@@" + json.dumps({"ok": True, "value": got}))
except Exception as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "status": getattr(exc, "status", None),
                                   "error": type(exc).__name__, "why": str(exc)[:300]}))
"""

#: A folder on a matter: argv mid, name.
_FOLDER_SCRIPT = r"""
import json, sys
from smokeball_connector.client import build_client_from_env
r = build_client_from_env().create_folder(sys.argv[1], sys.argv[2])
print("@@SEAT@@" + json.dumps({"ok": True, "value": r if isinstance(r, dict) else {}}))
"""

#: A file into a folder: argv mid, folder_id, name, the placed path (removed before the write).
_ADD_SCRIPT = r"""
import json, os, sys
from smokeball_connector.client import build_client_from_env
mid, folder_id, name, path = sys.argv[1:5]
data = open(path, "rb").read()
os.remove(path)
r = build_client_from_env().add_file(mid, name, data, folder_id=folder_id)
print("@@SEAT@@" + json.dumps({"ok": True, "value": r if isinstance(r, dict) else {}}))
"""


class SeatPaused(SeatError):
    """The seat began no write: the client has the Operator paused. Nothing was sent. Raised with no message, so its
    code (``document_deliverables/seat/door.py`` ``error_code``) is ``seat_paused`` alone."""


class SeatNotPermitted(SeatPaused):
    """The seat began no write: its limit does not allow one. A ``SeatPaused``, so whoever holds for a pause holds."""


class SeatLimitUnread(SeatPaused):
    """The seat began no write: its limit cannot be read. Held as ``SeatNotPermitted`` is."""


def hold_named(name: str) -> type[SeatPaused] | None:
    """The class of a held write by its name: ``SeatPaused`` or any made from it, however far down. None for another."""
    kinds: list[type[SeatPaused]] = [SeatPaused]
    for kind in kinds:
        kinds.extend(kind.__subclasses__())
    return next((kind for kind in kinds if kind.__name__ == name), None)


def _held(said: str) -> SeatPaused:
    """The refusal in a held write's output, as the class its word names (``seat_not_permitted``: ``SeatNotPermitted``).
    A word with no class, or none (an older connector's), is ``SeatPaused``."""
    why = _WHY.search(said)
    return ((hold_named(why[1].title().replace("_", "")) if why else None) or SeatPaused)()


class RemoteApiError(SeatError):
    """The connector refused a call on the seat; ``status`` is its HTTP status, as ``SmokeballApiError``'s."""

    def __init__(self, message: str, status: int | None) -> None:
        super().__init__(message)
        self.status = status


class RemoteClient:
    """The connector client's read and request surface, each call run on the seat."""

    def __init__(self, seat: WorkspaceSeat) -> None:
        self._seat = seat

    def request(self, method: str, path: str, *, params: dict[str, Any] | None = None, json: Any = None) -> Any:
        body = {"method": method, "path": path, "params": params or {}, "json": json}
        got = self._seat.connector(_CALL_SCRIPT, base64.b64encode(_dumps(body)).decode("ascii"))
        if not got.get("ok"):
            raise RemoteApiError(f"Smokeball {method} {path}: {got.get('error')}: {got.get('why')}", got.get("status"))
        return got.get("value")

    def get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params=params)


def _dumps(value: Any) -> bytes:
    return json.dumps(value).encode("utf-8")


class WorkspaceSeat(SshSeat):
    """``SshSeat`` plus the connector's client and its two writes, run on the seat."""

    def __init__(self, customer_slug: str, probe: str | None = None, timeout: int = 300) -> None:
        super().__init__(customer_slug, probe=probe, timeout=timeout)
        self.client = RemoteClient(self)

    def connector(self, script: str, *args: str) -> dict[str, Any]:
        """One connector script on the seat as the hermes user (seat-probe names the writer); its JSON."""
        code = f"import sys;sys.argv=['seat',{','.join(json.dumps(a) for a in args)}];exec({script!r})"
        done = seat_bound.run_call(  # a refusal by the release drain is waited out here, this call only
            [self.probe, self.customer_slug, SEAT_PYTHON, "-c", code],
            TIMEOUT_S,
            run=subprocess.run,
            sleep=time.sleep,
            clock=time.monotonic,
            capture_output=True,
            text=True,
            env={**os.environ, "SMD_ACTOR": ACTOR, **seat_bound.probe_env(TIMEOUT_S, self.mark)},
        )
        if PAUSED_TOKEN in (said := f"{done.stdout}\n{done.stderr}"):
            raise _held(said)
        if SENTINEL not in done.stdout:
            _before, broke, trace = done.stderr.rpartition(_TRACE)
            kind = _BROKE.search(trace) if broke else None  # the first after the frames: a message may hold more lines
            said = f"seat call returned no payload{f' {kind[1]}' if kind else ''}"  # what is kept as the error's code
            raise SeatError(f"{said}: {done.stderr.strip()[-300:]}")
        got = json.loads(done.stdout.split(SENTINEL, 1)[1].strip().splitlines()[0])
        return got if isinstance(got, dict) else {}

    def _place(self, path: str, data: bytes) -> None:
        """The bytes at ``path`` in the seat's /tmp, the hermes user's, 0600 (root over ``fly ssh``)."""
        script = f"umask 077; cat > {shlex.quote(path)}; chown hermes {shlex.quote(path)}"
        # Stopped on the seat before we stop waiting.
        command = seat_bound.seat_command(["sh", "-c", script], TIMEOUT_S, self.mark)
        done = seat_bound.run_call(
            ["fly", "ssh", "console", "-a", APP_PREFIX + self.customer_slug, "--pty=false", "-C", command],
            TIMEOUT_S,
            run=subprocess.run,
            sleep=time.sleep,
            clock=time.monotonic,
            input=data,
            capture_output=True,
        )
        if done.returncode != 0:
            raise SeatError(f"the file's bytes could not be placed on the seat (exit {done.returncode})")

    def create_folder(self, matter_id: str, name: str) -> dict[str, Any]:
        got = self.connector(_FOLDER_SCRIPT, matter_id, name)
        return dict(got.get("value") or {})

    def add_file(self, matter_id: str, folder_id: str, name: str, data: bytes) -> dict[str, Any]:
        path = f"/tmp/smd-workspace-{hashlib.sha256(data).hexdigest()[:16]}"
        self._place(path, data)
        got = self.connector(_ADD_SCRIPT, matter_id, folder_id, name, path)
        if not got.get("ok"):
            raise SeatError("the file was not written on the seat")
        return dict(got.get("value") or {})


__all__ = [
    "ACTOR",
    "PAUSED_TOKEN",
    "RemoteApiError",
    "RemoteClient",
    "SeatLimitUnread",
    "SeatNotPermitted",
    "SeatPaused",
    "WorkspaceSeat",
    "hold_named",
]
