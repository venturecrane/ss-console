"""What the workspace asks the seat (control/coordinator/coordinator.py holds the answers).

A transport is ``call(verb, args, body) -> answer``: the Coordinator's method by name, its arguments, and for ``blob``
the file whose bytes go with it. It never raises for a call that did not come through; it answers :data:`NOT_REACHED`,
and every call here may be asked again with the same arguments.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

Answer = dict[str, Any]

SPEAKS = (1,)
NOT_REACHED = "not_reached"
#: The seat's command: one JSON line of arguments on its standard input, then the bytes of a ``blob``.
SEAT_COMMAND = "control.live.seat_cmd"


class Call(Protocol):
    def __call__(self, verb: str, args: dict[str, Any], body: Path | None = None) -> Answer: ...


class Seat:
    def __init__(self, call: Call) -> None:
        self._call = call

    def _ask(self, verb: str, body: Path | None = None, **args: Any) -> Answer:
        return self._call(verb, args, body)

    def offers(self) -> Answer:
        return self._ask("offers", speaks=list(SPEAKS))

    def take(self, request_id: str, pass_n: int, taker: str) -> Answer:
        return self._ask("take", request_id=request_id, pass_n=pass_n, taker=taker, speaks=list(SPEAKS))

    def sync(self, request_id: str, token: str, held: bool = False, code: str = "", why: str = "") -> Answer:
        """``held``: nothing more is done on it here until something new comes, and why."""
        more = {"held": True, "code": code, "why": why} if held else {}
        return self._ask("sync", request_id=request_id, token=token, speaks=list(SPEAKS), **more)

    def matter(self, request_id: str, token: str, matter_id: str) -> Answer:
        return self._ask("matter", request_id=request_id, token=token, matter_id=matter_id, speaks=list(SPEAKS))

    def ready(self, commit: str) -> Answer:
        """Tell the seat this workspace is ready at ``commit``, and hear whether the seat is."""
        return self._ask("ready", commit=commit)

    def act(self, request_id: str, token: str, act: dict[str, Any]) -> Answer:
        """One act on the matter's own files (coordinator/matter_acts.py)."""
        return self._ask("act", request_id=request_id, token=token, act=act, speaks=list(SPEAKS))

    def blob(self, request_id: str, token: str, sha: str, path: Path) -> Answer:
        return self._ask("blob", path, request_id=request_id, token=token, sha=sha)

    def result(self, request_id: str, token: str, manifest: dict[str, Any]) -> Answer:
        return self._ask("result", request_id=request_id, token=token, manifest=manifest, speaks=list(SPEAKS))

    def correct(self, request_id: str, text: str) -> Answer:
        return self._ask("correct", request_id=request_id, text=text, speaks=list(SPEAKS))


def over_ssh(
    root: Callable[[list[str], bytes], subprocess.CompletedProcess[bytes]],
    payload: Callable[[bytes], Answer],
    command: list[str],
) -> Call:
    """The transport today's jobs use: ``root`` and ``payload`` are seat_calls ``RealSeat``'s own, which waits a seat's
    restart out, and ``command`` the seat's Python with the environment it needs."""

    def call(verb: str, args: dict[str, Any], body: Path | None = None) -> Answer:
        head = json.dumps(args, separators=(",", ":")).encode() + b"\n"
        try:
            done = root([*command, "-m", SEAT_COMMAND, verb], head + (body.read_bytes() if body else b""))
            got = payload(done.stdout)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            return {"ok": False, "error": NOT_REACHED}
        # Every answer of the control's names its protocol; one that does not was never the control's.
        return got if "protocol" in got else {"ok": False, "error": NOT_REACHED}

    return call


def real(app: str, repo: Path, log: Callable[[str], None]) -> Call:
    """The transport to one seat."""
    from workrunner_adapters.seat_calls import RealSeat

    seat = RealSeat(app, repo, log)
    command = ["env", seat.broker_env(), f"PYTHONPATH={seat.layout['CONTROL_ROOT']}", seat.layout["JOBS_PYTHON"]]
    return over_ssh(seat._root, seat._payload, command)


__all__ = ["NOT_REACHED", "SEAT_COMMAND", "SPEAKS", "Answer", "Call", "Seat", "over_ssh", "real"]
