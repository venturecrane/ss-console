"""Every write to a firm's Smokeball is recorded in the seat's audit ledger first.

WHY (A&P, found 2026-09-26). The ledger recorded the Operator's own tool calls,
but writes made by any OTHER process went nowhere: on 2026-09-25 SMD filed 52
scanned documents on 31 of the firm's matters by hand, in folders named "by A&P
Operator Agent", and on 2026-09-08 a chronology was filed the same way. Both used
this client from a script run over seat-probe, and neither left a row. The
Operator's own Smokeball writes left a row that named the tool but not the task,
event or file it changed.

THE RULE. Before any request that is not a read, this module appends a
``SMOKEBALL_WRITE`` row through the broker (``smokeball_write_append``) naming
WHO is writing, the method and path, the matter, and a digest of the body. If
that row cannot be written, the request is refused and nothing reaches
Smokeball. After the response, a second row records the status and the id the
vendor returned. A result row that fails to write cannot undo the write, so it
is reported on stderr instead of raised. The workspace is told from these rows
what the Operator did on a request (``workspace_broker/seat_writes.py``), so a
file's row names its folder. A third kind of row, ``would_refuse``,
records a gated write the matter-resolution gate would have refused while it
runs in observe mode (``record_resolution_observation``).

A PAUSED SEAT. While the client has the Operator paused, a write by anyone
named below is refused before it starts (``refuse_paused_write``). So is one on
a seat whose limit does not allow it, or whose limit cannot be read.

WHO IS WRITING. Decided from the process, never from anything the model sends:

* the Operator: this process's parent is the running gateway, read from
  ``/proc`` (its command line is ``... gateway run``). Not from the environment:
  Hermes starts MCP servers with none of the ``SMD_*`` variables. At boot the
  gateway's PID still runs ``bootstrap.sh``, which does not pass;
* anyone else: ``SMD_DIRECT_WRITE_ACTOR`` must name them. ``seat-probe.sh``
  sets it for every script it runs, and the boot/connect webhook reconciler sets
  its own. A process with neither is refused;
* the task runner is exempt when BOTH hold: it runs as the ``tasks``
  uid AND the daemon stamped ``TASKS_DAEMON_TASK_ID`` on the task. It cannot
  reach the broker socket by design, and its daemon records each task as
  ``MEDCHRON_TASK_*`` rows (a delivery names the folder and every file). A person
  running as tasks by hand has no marker and is treated like anyone else.

OFF A SEAT (no ``SMD_AUDIT_BROKER_SOCKET`` and no socket at the seat's fixed
path: tests, local development) nothing is recorded and nothing is refused. The firm's credentials live only on the seat's
volume (ADR 0010), so a real write can only happen where the socket exists.
"""

from __future__ import annotations

import hashlib
import json
import os
import pwd
import re
import sys
import uuid
from typing import Any
from . import broker_socket

SOCKET_ENV = "SMD_AUDIT_BROKER_SOCKET"
#: operator/templates/fly.toml.template: the one broker socket on every seat.
DEFAULT_SOCKET = "/run/smd-workspace-broker/broker.sock"
_GATEWAY_MARK = "gateway run"
ACTOR_ENV = "SMD_DIRECT_WRITE_ACTOR"
VERB = "smokeball_write_append"
ACTION_TYPE = "SMOKEBALL_WRITE"
#: The chronology runner's own uid, exempt ONLY when the daemon launched this
#: task (it stamps JOBS_JOB_MARKER_ENV in the task's filtered environment,
#: operator/runners/tasks/tasks/daemon.py). A person running as tasks by
#: hand has no marker and must name themselves like anyone else.
EXEMPT_USER = "tasks"
TASKS_TASK_MARKER_ENV = "TASKS_DAEMON_TASK_ID"
_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
#: Above the broker's 5 s sqlite busy timeout (workspace_broker/audit_ledger.py),
#: so a slow lock is waited out rather than refused after the row landed.
_TIMEOUT_SECONDS = 10.0


class WriteNotRecorded(RuntimeError):
    """The audit row for this write could not be written, so the write was not sent."""


#: Set by the tasks daemon on a PROOF RUN's child only (runners/tasks/
#: tasks/proof_mode.py): the kind's real pipeline on a real matter, which
#: must reach no firm record. Checked here, below every runner, so a runner
#: that forgets its own stop still cannot write.
PROOF_RUN_ENV = "TASKS_PROOF_RUN"


class ProofRunWriteRefused(WriteNotRecorded):
    """A write attempted during a proof run. Nothing was sent."""


def refuse_proof_run_write(method: str, path: str) -> None:
    """Raise when this process is a proof run and ``method`` is not a read."""
    if method.upper() in _READ_METHODS or os.environ.get(PROOF_RUN_ENV, "").strip() != "1":
        return
    raise ProofRunWriteRefused(
        f"refused: {method.upper()} {path[:120]} during a proof run; a proof run writes nothing "
        "to the firm's Smokeball. Nothing was sent."
    )


#: How a refusal by the pause is told apart by a caller that sees only a
#: process's output (document_deliverables/seat/wire/workspace_seat.py). First in the
#: message, so an error cut short still carries it.
SEAT_PAUSED_TOKEN = "@@SMD-SEAT-PAUSED@@"


class SeatPaused(WriteNotRecorded):
    """A new write while the client has the Operator paused. Nothing was sent."""


class SeatNotPermitted(SeatPaused):
    """A new write the seat's limit does not allow. A ``SeatPaused``, so whoever holds a write for a pause holds this
    one, and no client's person is told it was turned down for good. Nothing was sent."""


class SeatLimitUnread(SeatPaused):
    """A new write on a seat whose limit cannot be read. Held as ``SeatNotPermitted`` is. Nothing was sent."""


def refuse_paused_write(method: str, path: str) -> None:
    """Raise when a named writer would start a write on a paused seat, on one whose limit does not allow it, or on one
    whose stop file or limit cannot be read.

    Asked once for each save, before its first request, and never again within it: a file whose record is made still
    gets its bytes, so a pause leaves no empty record and no second file. Only a writer named by ``ACTOR_ENV`` is
    asked (the firm's workspace, a person on the seat, the webhook reconciler). The Operator's own turns are held in
    the gateway, and a seat task's child by its daemon before it starts, whose uid cannot read the stop file."""
    if method.upper() in _READ_METHODS or not os.environ.get(ACTOR_ENV, "").strip():
        return
    if _exempt() or _is_operator():
        return
    # Here, not at the top: the SDK package loads the MCP server base, which no read and no Operator call needs.
    from operator_connector_sdk import seat_limit, seat_stop

    why = seat_stop.held()
    if why:
        raise SeatPaused(
            f"{SEAT_PAUSED_TOKEN} refused ({why}): {method.upper()} {path[:120]} while the Operator is paused on this "
            "seat. Nothing was sent."
        )
    why = seat_limit.refused("internal_write")
    if why:
        raise (SeatLimitUnread if why == seat_limit.UNREAD else SeatNotPermitted)(
            f"{SEAT_PAUSED_TOKEN} refused ({why}): {method.upper()} {path[:120]} under this seat's limit for saves. "
            "Nothing was sent."
        )


def _proc_cmdline(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return f.read().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return ""


def _is_operator() -> bool:
    """True when this process is a child of the running gateway.

    Read from /proc, not the environment: Hermes starts MCP servers with a
    trimmed environment that carries NONE of the SMD_* variables (probed on
    pilot-smokeball 2026-09-26: the smokeball-mcp process, parent 654 = the
    gateway, held no SMD_ key at all). At boot the gateway's PID still runs
    bootstrap.sh, whose command line is not the gateway's, so a boot-time child
    does not pass as the Operator.
    """
    return _GATEWAY_MARK in _proc_cmdline(os.getppid())


def socket_path() -> str:
    """The broker socket: the environment's, else the seat's fixed path when it
    exists (the MCP server's environment lacks the variable), else ''."""
    configured = os.environ.get(SOCKET_ENV, "").strip()
    if configured:
        return configured
    return DEFAULT_SOCKET if os.path.exists(DEFAULT_SOCKET) else ""


def _user() -> str:
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return str(os.getuid())


def _exempt() -> bool:
    return _user() == EXEMPT_USER and bool(os.environ.get(TASKS_TASK_MARKER_ENV, "").strip())


def resolve_actor() -> str | None:
    """Who is making this write, or None when nobody has said."""
    if _is_operator():
        return "operator"
    named = os.environ.get(ACTOR_ENV, "").strip()
    return named[:200] if named else None


def _send(socket_path: str, row: dict[str, Any]) -> None:
    payload = broker_socket.encode({"action": VERB, "row": row}, sort_keys=True, separators=(",", ":"))
    buf = broker_socket.send_frame(socket_path, payload, timeout=_TIMEOUT_SECONDS)
    reply = json.loads(buf)
    if not isinstance(reply, dict) or reply.get("ok") is not True:
        message = reply.get("message") or reply.get("error") if isinstance(reply, dict) else None
        raise WriteNotRecorded(f"audit broker refused the row: {str(message or 'unknown error')[:160]}")


def body_digest(json_body: Any) -> str | None:
    if json_body is None:
        return None
    blob = json.dumps(json_body, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(blob).hexdigest()


def _returned_id(result: Any) -> str | None:
    """The id Smokeball gave the thing written. A file POST answers ``fileId``, a
    folder create can answer ``folderId`` (the 52 hand-filed documents were both)."""
    if isinstance(result, dict):
        for key in ("id", "Id", "fileId", "folderId", "documentId"):
            value = result.get(key)
            if isinstance(value, str) and value:
                return value[:80]
    return None


def _body_id(json_body: Any, key: str) -> str | None:
    """An id the body carries: the matter of a task or event (its path names none), the folder a file goes to."""
    value = json_body.get(key) if isinstance(json_body, dict) else None
    return value[:80] if isinstance(value, str) and value else None


#: What a write's intent is, for :meth:`WriteRecord.state` and :meth:`WriteRecord.resume`.
_INTENT_KEYS = ("action_type", "write_id", "method", "path", "matter_id", "body_sha256")
_WRITE_ID = re.compile(r"[0-9a-f]{32}")
_SHA = re.compile(r"[0-9a-f]{64}")


class WriteRecord:
    """One write's two rows. ``begin`` before the request, ``finish`` after it."""

    def __init__(
        self,
        method: str,
        path: str,
        matter_id: str | None,
        json_body: Any,
        *,
        body_sha256: str | None = None,
    ) -> None:
        self.socket_path = socket_path()
        self.active = bool(self.socket_path) and method.upper() not in _READ_METHODS and not _exempt()
        self.base = {
            "action_type": ACTION_TYPE,
            "write_id": uuid.uuid4().hex,
            "method": method.upper(),
            "path": path[:300],
            "matter_id": matter_id or _body_id(json_body, "matterId"),
            "folder_id": _body_id(json_body, "folderId"),
            "body_sha256": body_sha256 or body_digest(json_body),
        }

    def begin(self) -> None:
        """Record the intent, or refuse the write."""
        if not self.active:
            return
        actor = resolve_actor()
        if actor is None:
            raise WriteNotRecorded(
                f"refused: this process is not the Operator and {ACTOR_ENV} does not name who is "
                "writing to the firm's Smokeball. Run it through operator/bin/seat-probe.sh, which "
                "sets it. Nothing was sent."
            )
        self.base["actor"] = actor
        try:
            _send(self.socket_path, {**self.base, "phase": "intent"})
        except WriteNotRecorded as exc:
            raise WriteNotRecorded(f"{exc}. Nothing was sent to Smokeball.") from exc
        except (OSError, ValueError) as exc:
            # The exception TYPE only, never its text: an OS socket message ("timed
            # out", "Connection refused") is on the overlay's connection-class list
            # (shared/connector_signatures.py), so it would page "Smokeball down" and
            # open the MCP circuit for reads too, over an audit-broker problem.
            raise WriteNotRecorded(
                f"refused: audit broker unreachable ({type(exc).__name__}); the row for this "
                "write could not be written. Nothing was sent to Smokeball."
            ) from exc

    def state(self) -> dict[str, Any]:
        """This write's intent (its ``write_id``, method, path, matter and digest), for :meth:`resume` in another
        process: an upload begun on the seat and ended after its bytes went elsewhere."""
        return {k: self.base[k] for k in _INTENT_KEYS}

    @classmethod
    def resume(cls, state: Any) -> WriteRecord:
        """The write :meth:`state` described, ready to :meth:`finish` on its own ``write_id``: one pair, never a
        second intent. Only an intent's keys are kept, each checked; the writer is this process's own
        (:func:`resolve_actor`), as for any write, never one the state carries. Raises ``ValueError`` on a state
        that is missing or malformed, and ``WriteNotRecorded`` when this process names no writer."""
        if not isinstance(state, dict) or set(state) - set(_INTENT_KEYS) - {"actor"}:
            raise ValueError("not a write's intent")
        intent = {k: state.get(k) for k in _INTENT_KEYS}
        if (
            intent["action_type"] != ACTION_TYPE
            or not isinstance(intent["write_id"], str)
            or not _WRITE_ID.fullmatch(intent["write_id"])
            or intent["method"] not in ("PUT", "POST", "PATCH", "DELETE")
            or not isinstance(intent["path"], str)
            or not intent["path"].startswith("/")
            or not (intent["matter_id"] is None or isinstance(intent["matter_id"], str))
            or not (intent["body_sha256"] is None or _SHA.fullmatch(str(intent["body_sha256"])))
        ):
            raise ValueError("not a write's intent")
        record = cls.__new__(cls)
        record.socket_path = socket_path()
        record.active = bool(record.socket_path) and not _exempt()
        record.base = intent
        if record.active:
            actor = resolve_actor()
            if actor is None:
                raise WriteNotRecorded(f"refused: {ACTOR_ENV} does not name who is ending this write")
            record.base["actor"] = actor
        return record

    def finish(self, status: int | None, result: Any = None, error: str | None = None) -> bool:
        """Record the outcome. Never raises: the write has already happened. False when the row did not land."""
        if not self.active or "actor" not in self.base:
            return True
        row = {**self.base, "phase": "result", "status": status, "returned_id": _returned_id(result)}
        if error:
            row["error"] = error[:300]
        try:
            _send(self.socket_path, row)
        except Exception as exc:  # noqa: BLE001 - the write is done; say so loudly and go on
            print(
                f"[smokeball] WARNING: write {self.base['write_id']} was sent but its result row "
                f"was not recorded: {exc}",
                file=sys.stderr,
            )
            return False
        return True


#: The third phase of a SMOKEBALL_WRITE row: a gated write the matter-resolution
#: gate would have refused, recorded in observe mode and dispatched anyway
#: (``resolution_gate``). It names the tool, the matter and the reason code; never
#: the token or any argument's text.
PHASE_WOULD_REFUSE = "would_refuse"


def record_resolution_observation(tool: str, matter_id: str | None, reason: str) -> None:
    """Append one ``would_refuse`` row. Off a seat (no broker socket) nothing is
    recorded, exactly as for a write. Raises ``WriteNotRecorded`` when the row
    could not land; the gate logs that and lets the observed call proceed."""
    path = socket_path()
    if not path or _exempt():
        return
    actor = resolve_actor()
    if actor is None:
        raise WriteNotRecorded(f"refused: {ACTOR_ENV} does not name who is writing; the observation was not recorded")
    row = {
        "action_type": ACTION_TYPE,
        "phase": PHASE_WOULD_REFUSE,
        "write_id": uuid.uuid4().hex,
        "actor": actor,
        "tool": tool[:80],
        "reason": reason[:40],
        "matter_id": matter_id,
    }
    try:
        _send(path, row)
    except (OSError, ValueError) as exc:
        raise WriteNotRecorded(f"audit broker unreachable ({type(exc).__name__})") from exc


__all__ = [
    "ACTION_TYPE",
    "PHASE_WOULD_REFUSE",
    "SEAT_PAUSED_TOKEN",
    "SeatLimitUnread",
    "SeatNotPermitted",
    "SeatPaused",
    "VERB",
    "WriteNotRecorded",
    "WriteRecord",
    "body_digest",
    "record_resolution_observation",
    "refuse_paused_write",
    "resolve_actor",
]
