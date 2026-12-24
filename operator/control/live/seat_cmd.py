"""What the firm's workspace, and SMD, ask the control on the seat; run there as root, one call a run:

    python -m control.live.seat_cmd <verb>

Standard input is one JSON line of arguments, and for ``blob`` the file's bytes after it. The answer is the
Coordinator's own, on one line after ``@@SEAT@@`` (the reader is control/workspace/seat.py). A call that could not
reach the control says no protocol, so it is never taken for the control's word, and may be made again. ``look`` reads
the seat's mail, files and User Profile without the Coordinator (control/live/look.py).

It asks nothing of a model and starts nothing by itself: an open record moves on at the loop's next round. While the
switch is off and nothing was ever taken there is no store, and none is made.
"""

from __future__ import annotations

import importlib.util
import inspect
import json
import os
import sys
from typing import IO, Any

from control import live

SENTINEL = "@@SEAT@@"
VERBS = ("offers", "take", "sync", "matter", "act", "blob", "result", "correct")
READY, LOOK = "ready", "look"
AGAIN_ENV = "SMD_CONTROL_SEAT_PYTHON"


def _named(args: dict[str, Any]) -> tuple[str, ...]:
    """The matters a call names: a revised file is looked at before the result that names its matter is kept."""
    manifest = args.get("manifest")
    if not isinstance(manifest, dict):
        return (str(args["matter"]),) if args.get("matter") else ()
    items = [i for i in manifest.get("items") or [] if isinstance(i, dict)]
    return tuple(str(m) for m in (*(i.get("matter_id") for i in items), manifest.get("matter_id")) if m)


def answer(verb: str, stdin: IO[bytes]) -> dict[str, Any]:
    if verb == READY:
        from control.live.ready_seat import ready

        said = json.loads(stdin.readline() or b"{}")
        return ready(commit=str(said.get("commit") or "") if isinstance(said, dict) else "")
    if verb not in (*VERBS, LOOK):
        return {"ok": False, "error": "unknown_verb"}
    args = json.loads(stdin.readline() or b"{}")
    if not isinstance(args, dict):
        return {"ok": False, "error": "malformed_call"}
    if not live.store(live.home()).is_file():
        return {"ok": False, "error": "control_off"}
    from control.live.look import look
    from control.live.seat import open_seat

    seat = open_seat(near=_named(args))
    if verb == LOOK:
        try:
            return look(seat, args)
        finally:
            seat.practice.close()
    control = seat.coordinator()
    try:
        call = getattr(control, verb)
        if verb == "blob":
            args["source"] = stdin
        try:
            inspect.signature(call).bind(**args)
        except TypeError:
            return {"ok": False, "error": "malformed_call"}
        return call(**args)
    finally:
        control.close()
        seat.practice.close()


def _in_the_seats_python() -> None:
    """The workspace reaches the seat by the jobs' Python, which has none of the seat's own modules. Go on in the one
    that has them; the input is not read yet."""
    try:
        here = importlib.util.find_spec("shared.customer_config") is not None
    except ModuleNotFoundError:
        here = False
    if here or os.environ.get(AGAIN_ENV):
        return
    from jobs.seat_layout import CONTROL_ROOT, HERMES_PYTHON

    env = {**os.environ, AGAIN_ENV: "1", "PYTHONPATH": CONTROL_ROOT}
    os.execve(HERMES_PYTHON, [HERMES_PYTHON, "-m", "control.live.seat_cmd", *sys.argv[1:]], env)


def main(argv: list[str]) -> int:
    if os.geteuid() != 0 and not os.environ.get(live.HOME_ENV):
        print(SENTINEL + json.dumps({"ok": False, "error": "root_only"}))
        return 2
    _in_the_seats_python()
    try:
        got = answer(argv[0] if argv else "", sys.stdin.buffer)
    except Exception as exc:  # noqa: BLE001 - its words may be a client's; its name is enough
        got = {"ok": False, "error": "control_failed", "what": getattr(exc, "code", type(exc).__name__)}
    if argv[:1] == [LOOK]:
        from control.live.look import said

        got = said(got)
    print(SENTINEL + json.dumps(got, separators=(",", ":")), flush=True)
    return 0 if got.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))


__all__ = ["LOOK", "READY", "SENTINEL", "VERBS", "answer", "main"]
