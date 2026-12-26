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
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import httpx
from jobs import case_turn, seat_bound, seat_layout
from jobs.seat import SeatError, SshSeat
from jobs.seat_env import SOCKET_ENV
from jobs.workspace_seat import WorkspaceSeat

from eight.plumbing import OPS, reads
from eight.plumbing.reads import SeatUnreachable
from eight.plumbing.scripts import PROGRAMS

Answer = dict[str, Any]
MARK, WAIT_S = "@@SEAT@@", 900
TRIES, PAUSE_S = 3, 10.0
PUT_S = 120.0  # each read or write of a large file's put may wait this long
#: A read that reached nothing waits a restarting seat out: these pauses, no try begun past RESTART_S after the first.
RESTART_PAUSES, RESTART_S = (10.0, 20.0, 30.0, 60.0, 60.0, 60.0, 60.0), 330.0
CAUGHT = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)
CONNECTOR = "/opt/connectors/smokeball/.venv/bin/python3"
ROW_ID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")
SEAT_TOKEN = "FLY_API_TOKEN"  # kept from the agents (agents.py): only a seat call of ours holds it
#: More than this never goes in one piece (smokeball_connector/client.py ``_MAX_DOWNLOAD_BYTES``).
MOST_BYTES = 25 * 1024 * 1024
CRASHED = b"Traceback (most recent call last)"

#: op -> its way in, the broker's verb or the program in ``scripts.py``, and the arguments it takes, in order. An op not
#: here is a function of ``reads.py``.
WAYS: dict[str, tuple[str, str, str]] = {
    "handover_row": ("broker", "row", "owed_id"),
    "handover_mail": ("broker", "mail", "owed_id"),
    "answer_thread": ("broker", "answers", "request_ref since"),
    "handover_matter": ("record", "matter", "owed_id number id"),
    "handover_answered": ("broker", "answered", "owed_id reclaim"),
    "handover_stage": ("broker", "stage", "owed_id tasks"),
    "handover_attach": ("record", "attach", "owed_id attach"),
    "handover_deliver": ("record", "deliver", "record"),
    "handover_prefer": ("record", "prefer", "owed_id quote kind signer about"),
    "cases": ("connector", "cases", "words"),
    "make_folder": ("write", "make_folder", "matter_id name parent_id"),
    "send_file": ("write", "send_file", "matter_id folder_id folder_name path name"),
    "send_version": ("write", "send_version", "matter_id file_id version folder_id name path"),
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
    if not isinstance(got, dict) or got.get("error") in ("broker_unreachable", "row_broker_unreachable"):
        raise SeatUnreachable("no answer from the broker")
    return got


def seat_token(secrets: Path) -> None:
    """The seat token from the workspace's tool secrets, when this process was given none."""
    if os.environ.get(SEAT_TOKEN) or not secrets.is_file():
        return
    script = f'. "$1" >/dev/null 2>&1; printf %s "${{{SEAT_TOKEN}:-}}"'
    got = subprocess.run(["/bin/bash", "-c", script, "_", str(secrets)], capture_output=True, text=True, timeout=10,  # noqa: S603 - bash reads the secrets file as the shells do
                         env={}, check=False)  # fmt: skip
    if got.stdout:
        os.environ[SEAT_TOKEN] = got.stdout


def open_seat(seat_app: str, repo: Path, home: Path) -> RealSeat:
    """The seat for one request. An agent's shell is kept without the seat token, so its command reads it here. A
    rehearsal never reaches a live seat."""
    marked = [p for at in (home.resolve(), Path.cwd()) for p in (at, *at.parents) if (p / "REHEARSAL").is_file()]
    if marked or os.environ.get("OPS_REHEARSAL_CASE"):
        raise RuntimeError("a rehearsal: no live seat is opened")
    seat_token(Path.home() / ".ops-secrets")
    return RealSeat(seat_app, repo)


class RealSeat:
    def __init__(self, seat_app: str, repo: Path, log: Callable[[str], None] | None = None) -> None:
        if not seat_app.startswith("hermes-"):
            raise ValueError("the seat app is hermes-<slug>")
        self.app, self.slug = seat_app, seat_app.removeprefix("hermes-")
        self.log = log or (lambda line: print(line, file=sys.stderr))
        self.probe = repo / "operator" / "bin" / "seat-probe.sh"

    # -- one call, and its tries ---------------------------------------------------------------------------------------

    def call(self, op: str, **args: Any) -> Answer:
        words = OPS[op].args.split()
        wrong = set(args) - {w.rstrip("?") for w in words} | {w for w in words if "?" not in w and w not in args}
        if wrong:
            raise TypeError(f"{op}: {sorted(wrong)}")
        row = args.get("record", args)  # a delivery's row is named in its record
        if {"owed_id", "record"} & set(words) and not ROW_ID.fullmatch(str(row.get("owed_id") or "")):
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
        if op not in WAYS:
            return getattr(reads, op)(self, **args)
        way, name, takes = WAYS[op]
        held = {k: args[k] for k in takes.split() if k in args}
        if way == "record":
            return self._record(name, held.get("record", held))
        if way == "broker":
            held |= {"reclaim": "reclaim"} if held.get("reclaim") else {}
            asked = [v for k, v in held.items() if v or k != "reclaim"]
            asked += asked.pop() if "tasks" in held else []
            return self.broker(name, *asked) if all(asked) else {"ok": False, "error": "bad_ref"}
        if way == "write":
            held |= {"parent_id": held.get("parent_id", "")} if name == "make_folder" else {}
            return self._write(name, held)
        words = " ".join(str(held["words"]).split())
        return self.connector(name, words) if 0 < len(words) <= 120 else {"ok": False, "error": "bad_words"}

    # -- the ways in ---------------------------------------------------------------------------------------------------

    def root(self, argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        command = seat_bound.seat_command(argv, WAIT_S, seat_bound.WORKSPACE_MARK)
        line = ["fly", "ssh", "console", "-a", self.app, "--pty=false", "-C", command]
        return seat_bound.run_call(line, WAIT_S, run=subprocess.run, sleep=time.sleep, input=stdin, capture_output=True)

    def program(self, name: str, *args: str, python: str = "python3") -> Answer:
        return _said(self.root([python, "-I", "-c", PROGRAMS[name], *args]))

    def connector(self, name: str, *args: str) -> Answer:
        words = ",".join(json.dumps(a) for a in args)
        code = f"import sys;sys.argv=['seat',{words}];exec({PROGRAMS[name]!r})"
        env = os.environ | seat_bound.probe_env(WAIT_S, seat_bound.WORKSPACE_MARK)  # it only reads: no writer named
        line = [str(self.probe), self.slug, CONNECTOR, "-c", code]
        done = seat_bound.run_call(line, WAIT_S, run=subprocess.run, sleep=time.sleep, capture_output=True, env=env)
        return _said(done)

    def broker(self, verb: str, *args: str) -> Answer:
        socket = f"{SOCKET_ENV}={seat_layout.BROKER_SOCKET}"
        return _said(self.root(["env", socket, seat_layout.JOBS_PYTHON, "-m", "jobs.handover_seat", verb, *args]))

    @contextmanager
    def _placed(self, path: str, data: bytes, owner: str = "") -> Iterator[bool]:
        """A file in the seat's /tmp for one command. Whatever keeps it from landing, nothing was sent; taking it away
        again never hides that command's answer. ``owner``: who may read it there, when that is not root."""
        give = f" && chown {owner} {path}" if owner else ""
        put = f"umask 077; {{ cat > {path}{give}; }} || {{ echo {MARK}NOT_PLACED; exit 1; }}"
        try:
            try:
                done = self.root(["sh", "-c", put], data)
                if done.returncode and MARK.encode() not in done.stdout:
                    raise SeatUnreachable("nothing placed")
            except CAUGHT as exc:
                raise SeatUnreachable("nothing placed") from exc
            yield done.returncode == 0
        finally:
            if not (self._gone(path) or self._gone(path)):  # root's own, read by nobody else there
                self.log("seat: a file placed for one command is left in its /tmp")

    def _gone(self, path: str) -> bool:
        with suppress(*CAUGHT):
            return self.root(["rm", "-f", path]).returncode == 0
        return False

    def _record(self, verb: str, record: Answer) -> Answer:
        path = f"/tmp/workrunner-handover-{verb}-{record['owed_id']}.json"
        with self._placed(path, json.dumps(record).encode()) as placed:
            return self.broker(verb, path) if placed else {"ok": False, "error": "record_not_placed"}

    def _write(self, name: str, held: Answer) -> Answer:
        """A program that writes to the client's system. A file goes to the seat first, for the agent user to read: until
        the whole of it is there, nothing is asked. A new file with no folder would make one of its own every time."""
        if name == "send_file" and not held["folder_id"]:
            return {"ok": False, "error": "no_folder"}
        writer = WorkspaceSeat(self.slug, probe=str(self.probe))  # it names the workspace as who writes, as today
        writer.mark = seat_bound.WORKSPACE_MARK
        if "path" not in held:
            return writer.connector(PROGRAMS[name], *held.values())
        data = Path(held["path"]).read_bytes()
        sha256 = hashlib.sha256(data).hexdigest()
        if len(data) > MOST_BYTES:
            return self._large(writer, name, held, data, sha256)
        path = f"/tmp/smd-workrunner-{sha256[:16]}"
        with self._placed(path, data, "hermes") as placed:
            if not placed:
                return {"ok": False, "error": "record_not_placed"}
            return writer.connector(PROGRAMS[name], *(held | {"path": path}).values())

    def _large(self, writer: WorkspaceSeat, name: str, held: Answer, data: bytes, sha256: str) -> Answer:
        """A large file: begun on the seat, its bytes put from here straight to the store, and ended on the seat. It is one
        send like any other: once begun, whatever breaks says it may have gone. Only a put that stored nothing, refused or
        never connected, is made again, to the same address of the same file: one that timed out may have landed. The
        address is a credential: it is held here and nowhere else, not in an error either."""
        begun = writer.connector(PROGRAMS[f"begin_{name}"], *(v for k, v in held.items() if k != "path"), sha256)
        if not begun.get("ok"):
            return begun
        for n in range(TRIES):
            time.sleep(PAUSE_S if n else 0)
            try:
                if not begun["url"].startswith("https://"):
                    raise httpx.InvalidURL("")
                said = httpx.put(begun["url"], content=data, headers={"Content-Type": ""}, timeout=PUT_S)  # signed so
                broke = f"put_http_{said.status_code}" if said.status_code >= 300 else None
            except (httpx.HTTPError, httpx.InvalidURL, OSError) as exc:
                broke = f"put_{type(exc).__name__}"
                if not isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
                    break
            if not broke:
                break
        with suppress(*CAUGHT):  # the seat's own note of the send: one it did not take changes nothing about the file
            writer.connector(PROGRAMS["end_upload"], json.dumps(begun["write"]), json.dumps(broke))
        if broke:
            raise SeatUnreachable(broke)
        return {"ok": True, "folder_id": held["folder_id"]}

    def ssh(self) -> SshSeat:
        seat = SshSeat(self.slug, probe=str(self.probe))
        seat.mark = seat_bound.WORKSPACE_MARK
        return seat
