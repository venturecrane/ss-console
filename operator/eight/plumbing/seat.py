"""The real seat: ``call(op, **args)`` reaches the client's Operator from its workspace. The contract is ``__init__.py``.

Three ways in, ``WAYS`` says which each call takes: root over ssh, for the broker's own command (``jobs.handover_seat``)
and the firm's files; the connector's Python as the agent user, through ``bin/seat-probe.sh``; and the jobs runner's own
ssh seat, for listings and downloads. Every one carries the workspace's mark, so a release waits for it, and is stopped
on the seat before we stop waiting here (jobs.seat_bound).

A READ is asked again when the connection fails, and waits out a restart. A WRITE is asked once: an answer that never
came is its own code, never "nothing happened". Only an op's name and its code are ever logged.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import httpx
from jobs import case_turn, seat_bound
from jobs.seat import SeatError, SshSeat

from eight.plumbing import END_CODES, OPS, reads
from eight.plumbing.reads import SHORT_S, SeatUnreachable
from eight.plumbing.scripts import PROGRAMS

Answer = dict[str, Any]
MARK, WAIT_S = "@@SEAT@@", 900
TRIES, PAUSE_S = 3, 10.0
#: A read that reached nothing waits a restarting seat out: these pauses, no try begun past RESTART_S after the first.
RESTART_PAUSES, RESTART_S = (10.0, 20.0, 30.0, 60.0, 60.0, 60.0, 60.0), 330.0
CAUGHT = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)
CONNECTOR = "/opt/connectors/smokeball/.venv/bin/python3"
ROW_ID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")
CRASHED = b"Traceback (most recent call last)"

#: op -> its way in, the broker's verb or the program in ``scripts.py``, and the arguments it takes, in order. An op not
#: here is a function of ``reads.py``, but for the reply and the bytes sent to the store (``RealSeat._ask``).
WAYS: dict[str, tuple[str, str, str]] = {
    "handover_row": ("broker", "row", "owed_id"),
    "handover_mail": ("broker", "mail", "owed_id"),
    "handover_answered": ("broker", "answered", "owed_id reclaim"),
    "handover_stage": ("broker", "stage", "owed_id"),
    "handover_end": ("broker", "end", "owed_id code"),
    "answer_thread": ("broker", "answers", "request_ref since"),
    "handover_matter": ("record", "matter", "owed_id number id"),
    "handover_prefer": ("record", "prefer", "owed_id quote kind signer about"),
    "cases": ("connector", "cases", "words"),
    "make_folder": ("connector", "make_folder", "matter_id name parent_id"),
    "begin_file": ("connector", "begin_file", "matter_id folder_id folder_name name sha256"),
    "begin_version": ("connector", "begin_version", "matter_id file_id version folder_id name sha256"),
    "end_upload": ("connector", "end_upload", "write error"),
    "send_file": ("sent", "send_file", "matter_id folder_id folder_name path name"),
    "send_version": ("sent", "send_version", "matter_id file_id version folder_id name path"),
}


def error_code(exc: BaseException) -> str:
    """The failure as a code: its type, and for our own two the words before the first colon. No other message is
    kept: it may hold a command line, a path or a file's name."""
    kind = re.sub(r"(?<!^)(?=[A-Z])", "_", type(exc).__name__).lower()
    own = isinstance(exc, SeatError | SeatUnreachable)
    cause = re.sub(r"[^a-z0-9]+", "_", str(exc).split(":", 1)[0].lower()).strip("_")[:60] if own else ""
    return f"{kind}:{cause}" if cause else kind


def _said(done: subprocess.CompletedProcess[bytes]) -> Answer:
    """The one answer a program or the broker's command printed. None, with no sign that it ran there and broke, is
    the seat out of reach; so is one cut in the middle, and a broker that was not up."""
    _before, mark, text = done.stdout.decode("utf-8", "replace").partition(MARK)
    if not mark:
        ran = done.returncode in (0, 126, 127) or CRASHED in done.stdout + (done.stderr or b"")
        if ran:
            return {"ok": False, "error": "no_payload"}
        raise SeatUnreachable("no answer from the seat")
    try:
        got = json.loads(text.strip().partition("\n")[0])
    except ValueError as exc:
        raise SeatUnreachable("half an answer from the seat") from exc
    if not isinstance(got, dict) or got.get("error") == "broker_unreachable":
        raise SeatUnreachable("no answer from the broker")
    return got


def open_seat(seat_app: str, repo: Path, home: Path) -> RealSeat:
    """The seat for one request. An agent's shell is kept without the seat token, so its command reads it here. A
    rehearsal never reaches a live seat."""
    marked = [p for at in (home.resolve(), Path.cwd()) for p in (at, *at.parents) if (p / "REHEARSAL").is_file()]
    if marked or os.environ.get("OPS_REHEARSAL_CASE"):
        raise RuntimeError("a rehearsal: no live seat is opened")
    kept = Path.home() / ".ops-secrets"
    if not os.environ.get("FLY_API_TOKEN") and kept.is_file():
        read = ["/bin/bash", "-c", '. "$1" >/dev/null 2>&1; printf %s "${FLY_API_TOKEN:-}"', "_", str(kept)]
        got = subprocess.run(read, capture_output=True, text=True, timeout=10, env={})  # noqa: S603 - bash reads the workspace's own secrets file, a fixed path
        os.environ["FLY_API_TOKEN"] = got.stdout
    return RealSeat(seat_app, repo)


class RealSeat:
    def __init__(self, seat_app: str, repo: Path, log: Callable[[str], None] | None = None) -> None:
        if not seat_app.startswith("hermes-"):
            raise ValueError("the seat app is hermes-<slug>")
        self.app, self.slug = seat_app, seat_app.removeprefix("hermes-")
        self.log = log or (lambda line: print(line, file=sys.stderr))
        self.probe = repo / "operator" / "bin" / "seat-probe.sh"
        lines = (repo / "operator" / "templates" / "_seat-layout.generated.sh").read_text(encoding="utf-8")
        self.layout = dict(re.findall(r"^SMD_LAYOUT_(\w+)='(.*)'$", lines, re.M))

    # -- one call, and its tries ---------------------------------------------------------------------------------------

    def call(self, op: str, **args: Any) -> Answer:
        words = OPS[op].args.split()
        wrong = set(args) - {w.rstrip("?") for w in words} | {w for w in words if "?" not in w and w not in args}
        if wrong:
            raise TypeError(f"{op}: {sorted(wrong)}")
        record = args.get("record") or args
        if "owed_id" in words or op == "handover_deliver":
            if (
                not ROW_ID.fullmatch(str(record.get("owed_id") or ""))
                or record.get("code", "work_not_finished") not in END_CODES
            ):
                return {"ok": False, "error": "bad_id"}
        since, waits, n = None, iter(RESTART_PAUSES), 0
        while True:
            n, began, before = n + 1, time.monotonic(), case_turn.waited()
            try:
                out, lost = self._ask(op, args), False
            except CAUGHT as exc:
                out = {"ok": False, "error": error_code(exc)}
                late = isinstance(exc, subprocess.TimeoutExpired | TimeoutError)
                lost = late or isinstance(exc, SeatError | SeatUnreachable | ConnectionError)
                queued = case_turn.waited() - before  # a listing's wait for its turn is no part of a restart's
                if since is not None or (lost and not late):
                    since = (began if since is None else since) + queued
            pause = PAUSE_S if n < TRIES and (lost or out.get("error") == "no_payload") else None
            if lost and since is not None:
                longer = next(waits, None)
                pause = longer if longer and time.monotonic() + longer - since < RESTART_S else pause
            self.log(f"seat {op}: {'ok' if out.get('ok') else out.get('error')}")
            if not OPS[op].read or pause is None:
                return out
            time.sleep(pause)

    def _ask(self, op: str, args: Answer) -> Answer:
        if op == "handover_deliver":
            return self._record("deliver", args["record"])
        if op == "put_bytes":
            return self._put_bytes(**args)
        if op not in WAYS:
            return getattr(reads, op)(self, **args)
        way, name, takes = WAYS[op]
        held = {k: args.get(k, "") for k in takes.split()}
        if way == "broker":
            if not held.get("since", "-") or not held.get("request_ref", "-"):
                return {"ok": False, "error": "bad_ref"}
            return self.broker(name, *("reclaim" if v is True else v for v in held.values() if v))
        if way == "record":
            return self._record(name, {k: v or "wording" if k == "about" else v for k, v in held.items()})
        if op == "cases":
            held = {"words": " ".join(str(args["words"]).split())}
            if not 0 < len(held["words"]) <= 120:
                return {"ok": False, "error": "bad_words"}
        if held.get("folder_id") == "" and op in ("send_file", "begin_file"):
            return {"ok": False, "error": "no_folder"}  # the client's system would make one, new every time
        if op == "end_upload":
            held = {k: json.dumps(v) for k, v in held.items()}
        if way == "connector":
            return self.connector(name, *held.values())
        data = Path(args["path"]).read_bytes()
        held["path"] = f"/tmp/smd-workrunner-{hashlib.sha256(data).hexdigest()[:16]}"
        with self._placed(held["path"], data, "hermes") as placed:
            return self.connector(name, *held.values()) if placed else {"ok": False, "error": "spool_failed"}

    # -- the ways in ---------------------------------------------------------------------------------------------------

    def root(self, argv: list[str], stdin: bytes = b"", wait: int = WAIT_S) -> subprocess.CompletedProcess[bytes]:
        command = seat_bound.seat_command(argv, wait, seat_bound.WORKSPACE_MARK)
        line = ["fly", "ssh", "console", "-a", self.app, "--pty=false", "-C", command]
        return seat_bound.run_call(line, wait, run=subprocess.run, sleep=time.sleep, input=stdin, capture_output=True)

    def program(self, name: str, *args: str, python: str = "python3", wait: int = WAIT_S) -> Answer:
        return _said(self.root([python, "-I", "-c", PROGRAMS[name], *args], wait=wait))

    def connector(self, name: str, *args: str) -> Answer:
        words = ",".join(json.dumps(a) for a in args)
        code = f"import sys;sys.argv=['seat',{words}];exec({PROGRAMS[name]!r})"
        env = {**os.environ, "SMD_ACTOR": "workrunner", **seat_bound.probe_env(WAIT_S, seat_bound.WORKSPACE_MARK)}
        line = [str(self.probe), self.slug, CONNECTOR, "-c", code]
        return _said(
            seat_bound.run_call(line, WAIT_S, run=subprocess.run, sleep=time.sleep, capture_output=True, env=env)
        )

    def broker(self, verb: str, *args: str, wait: int = WAIT_S) -> Answer:
        socket = f"SMD_WORKSPACE_BROKER_SOCKET={self.layout['BROKER_SOCKET']}"
        argv = ["env", socket, self.layout["JOBS_PYTHON"], "-m", "jobs.handover_seat", verb, *args]
        return _said(self.root(argv, wait=wait))

    @contextmanager
    def _placed(self, path: str, data: bytes, owner: str = "", wait: int = WAIT_S) -> Iterator[bool]:
        """A file in the seat's /tmp for one command. Whatever keeps it from landing, nothing was sent; taking it away
        again never hides that command's answer."""
        give = f" && chown {owner} {path}" if owner else ""
        put = f"umask 077; {{ cat > {path}{give}; }} || {{ echo {MARK}NOT_PLACED; exit 1; }}"
        try:
            try:
                done = self.root(["sh", "-c", put], data, wait)
                if done.returncode and MARK.encode() not in done.stdout:
                    raise SeatUnreachable("nothing placed")
            except CAUGHT as exc:
                raise SeatUnreachable("nothing placed") from exc
            yield done.returncode == 0
        finally:
            if not (self._gone(path, wait) or self._gone(path, wait)):  # root's own, read by nobody else there
                self.log("seat: a file placed for one command is left in its /tmp")

    def _gone(self, path: str, wait: int) -> bool:
        with suppress(*CAUGHT):
            return self.root(["rm", "-f", path], wait=wait).returncode == 0
        return False

    def _record(self, verb: str, record: Answer) -> Answer:
        name = {"deliver": "", "prefer": "prefer-"}.get(verb, "matter-") + record["owed_id"]
        path = f"/tmp/workrunner-handover-{name}{'-' + secrets.token_hex(4) if verb == 'prefer' else ''}.json"
        wait = SHORT_S if verb == "prefer" else WAIT_S
        with self._placed(path, json.dumps(record).encode(), wait=wait) as placed:
            return self.broker(verb, path, wait=wait) if placed else {"ok": False, "error": "record_not_placed"}

    def ssh(self) -> SshSeat:
        seat = SshSeat(self.slug, probe=str(self.probe))
        seat.mark = seat_bound.WORKSPACE_MARK
        return seat

    def _put_bytes(self, url: str, path: str) -> Answer:
        """To the store, from this disk. Answered no, or never reached: nothing is there. Anything else may be."""
        head = {"Content-Type": "", "Content-Length": str(Path(path).stat().st_size)}
        if not url.startswith("https://"):
            return {"ok": False, "error": "upload_refused"}
        try:
            with open(path, "rb") as body:
                refused = httpx.put(url, content=body, headers=head, timeout=120.0).status_code >= 400
        except (httpx.HTTPError, OSError) as exc:
            code = "upload_refused" if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout) else "upload_failed"
            return {"ok": False, "error": code}
        return {"ok": False, "error": "upload_refused"} if refused else {"ok": True}
