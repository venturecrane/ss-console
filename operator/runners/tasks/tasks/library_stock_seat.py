"""Root's half of stocking one example into a firm's Document Library, run on the seat (2026-12-21).

    python -m tasks.library_stock_seat submit --dir DIR --sha256 SHA [--source-matter-id ID] [--wait SECONDS]
    python -m tasks.library_stock_seat ledger

WHY. A root command the firm's ops workspace sends runs from an empty environment
(``seat_bound.seat_command``), so it holds no R2 keys and cannot run the hand
tool ``establish_intake/library_stock.py``. This speaks to the broker's socket
instead (``daemon.SOCKET_ENV``, as ``handed_seat`` does): the broker checks the
example and spools it for the intake's root writer
(``core/knowledge_base/library_stock_verbs.py``), which runs every check a firm's
own acceptance gets and writes the vault.

* ``submit``: reads the pair ``tasks/library_setup/stock.write`` left in DIR
  (``library-file.docx`` and ``library-file.json``; the sidecar's optional
  ``source_matter_id``, which ``--source-matter-id`` adds or overrides), sends
  ``library_stock_submit``, then reads ``library_stock_status`` every
  :data:`POLL_SECONDS` until the intake answers or ``--wait`` (default
  :data:`WAIT_SECONDS`) passes. Prints one JSON line ``{"status", "reasons",
  "run_id"}``; exits 0 on ``installed`` or ``accepted_pending_install``, 1
  otherwise. Statuses of its own: ``refused`` (the broker spooled nothing; the
  reason's code is first in ``reasons``), ``timeout`` (spooled, no answer in
  time; the run still completes), ``unknown_run`` (the broker holds no such
  run: polling stops), ``broker_unreachable``, ``unreadable`` (a link, a file
  that is not regular, not JSON, not an example), ``sha_mismatch`` (the bytes
  are not ``--sha256``, the sha the caller computed of what it made), and
  ``too_large`` (over the applier's copy ceiling). DIR is the agent user's and
  this runs as root, so every file is opened without following a link.
* ``ledger``: the seat's installed ledger, read through the SDK's one reader
  (``operator_connector_sdk.library.ledger.read_installed``), one JSON line
  ``{"state", "why", "examples": [...], "superseded": [...]}``: each example's
  ``file_id``, ``sha256``, ``kind``, ``attorney``, ``set_type``,
  ``accepted_at``, ``source_matter_id`` and ``size`` (the installed copy's
  bytes, null when it is not there), and each superseded entry's ``file_id``,
  ``sha256`` and ``retired``. Exits 0 when the ledger is ``ok`` or ``empty``.

Ids, codes and counts only; never a document's words.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import stat
import sys
import time
from pathlib import Path
from typing import Any, Callable

from document_deliverables.seat.wire.broker_client import BrokerClient, BrokerError
from .daemon import SOCKET_ENV
from .library_setup.stock import MADE, SIDECAR
from .seat_layout import SPECS

#: The intake waits up to 90 s for the applier; this waits longer (``library_setup_handoff.WAIT_SECONDS``).
WAIT_SECONDS = 240.0
POLL_SECONDS = 5.0
#: The answers that mean the library holds the example.
ACCEPTED = ("installed", "accepted_pending_install")
#: The spec applier's ceiling on one library copy (``spec_applier/library.MAX_COPY_BYTES``); the
#: tasks venv cannot import the overlay, and ``tests/test_library_stock_seat.py`` pins the value.
MAX_COPY_BYTES = 4 * 1024 * 1024
MAX_SIDECAR_BYTES = 256 * 1024
#: One broker answer's bound (``handed_seat.BROKER_TIMEOUT_S``).
BROKER_TIMEOUT_S = 120.0

Request = Callable[[dict[str, Any]], dict[str, Any]]


class Refused(ValueError):
    """The pair cannot be sent: ``status`` is the answer's, ``str()`` its reason."""

    def __init__(self, status: str, reason: str) -> None:
        super().__init__(reason)
        self.status = status


def _read(dfd: int, name: str, limit: int) -> bytes:
    """One file of the folder, never through a link, a regular file, at most ``limit`` bytes."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
    except OSError as exc:
        raise Refused("unreadable", f"{name} cannot be opened ({type(exc).__name__})") from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused("unreadable", f"{name} is not a regular file")
        with os.fdopen(os.dup(fd), "rb") as fh:
            data = fh.read(limit + 1)
    finally:
        os.close(fd)
    if len(data) > limit:
        raise Refused("too_large", f"{name} is over the {limit}-byte ceiling")
    return data


def read_folder(directory: Path) -> tuple[dict[str, Any], bytes]:
    """The sidecar and the made bytes. The folder is the agent user's, read by root: a folder
    or file that is a link, or a file that is not a regular one, is refused."""
    try:
        if stat.S_ISLNK(os.lstat(directory).st_mode):
            raise Refused("unreadable", "the folder is a link")
        dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise Refused("unreadable", f"the folder cannot be opened ({type(exc).__name__})") from exc
    try:
        data = _read(dfd, MADE, MAX_COPY_BYTES)
        raw = _read(dfd, SIDECAR, MAX_SIDECAR_BYTES)
    finally:
        os.close(dfd)
    try:
        side = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise Refused("unreadable", f"{SIDECAR} is not JSON") from exc
    return side, data


def read_pair(directory: Path, sha256: str, source_matter_id: str | None) -> tuple[dict[str, Any], bytes]:
    """(the submit request without its action, the bytes). Raises :class:`Refused`."""
    side, data = read_folder(directory)
    if not isinstance(side, dict) or side.get("contract") != "example":
        raise Refused("unreadable", "only an example is stocked this way")
    digest = hashlib.sha256(data).hexdigest()
    if digest != sha256:
        raise Refused("sha_mismatch", "the made file is not the bytes the caller made")
    request = {
        "kind": side.get("kind"),
        "attorney": side.get("attorney") or None,
        "set_type": side.get("set_type") or None,
        "source_file_id": side.get("source_file_id"),
        "source_version": side.get("source_version") or "filed",
        "source_matter_id": source_matter_id or side.get("source_matter_id") or None,
        "sha256": digest,
        "fixed_strings": [str(s) for s in side.get("fixed_strings") or []],
        "data_b64": base64.b64encode(data).decode("ascii"),
    }
    return request, data


def _answer(status: str, reasons: list[str], run_id: str | None = None) -> dict[str, Any]:
    return {"status": status, "reasons": reasons, "run_id": run_id}


def wait(
    request: Request, run_id: str, seconds: float, clock: Callable[[], float], sleep: Callable[[float], None]
) -> dict[str, Any]:
    """The intake's answer for the run, or ``timeout``."""
    deadline = clock() + seconds
    while True:
        try:
            got = request({"action": "library_stock_status", "run_id": run_id})
        except BrokerError:
            got = {}
        if got.get("state") == "unknown_run":
            return _answer("unknown_run", ["the broker holds no such run"], run_id)
        if got.get("state") == "complete":
            return _answer(str(got.get("status") or "error"), [str(r) for r in got.get("reasons") or []], run_id)
        if clock() >= deadline:
            return _answer("timeout", ["the intake did not answer in time; the run still completes"], run_id)
        sleep(POLL_SECONDS)


def submit(
    request: Request,
    directory: Path,
    sha256: str,
    source_matter_id: str | None = None,
    seconds: float = WAIT_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    try:
        body, _data = read_pair(directory, sha256, source_matter_id)
    except Refused as exc:
        return _answer(exc.status, [str(exc)])
    try:
        got = request({"action": "library_stock_submit", **body})
    except BrokerError as exc:
        return _answer("broker_unreachable", [str(exc).split(":", 1)[0]])
    if not got.get("spooled") or not got.get("run_id"):
        return _answer("refused", [str(got.get("code") or "refused"), str(got.get("reason") or "")])
    return wait(request, str(got["run_id"]), seconds, clock, sleep)


def ledger(spec_dir: str | Path = SPECS) -> dict[str, Any]:
    """The installed ledger's rows without bytes (module doc)."""
    from operator_connector_sdk.library import copies
    from operator_connector_sdk.library import ledger as L

    read = L.read_installed(spec_dir)
    out: dict[str, Any] = {"state": read.status, "why": read.reason or "", "examples": [], "superseded": []}
    if read.ledger is None:
        return out
    files = Path(spec_dir) / copies.COPIES_REL

    def size(sha: str) -> int | None:
        try:
            return (files / f"{sha}{copies.SUFFIX}").stat().st_size
        except OSError:
            return None

    out["examples"] = [
        {"file_id": e.file_id, "sha256": e.sha256, "kind": e.kind, "attorney": e.attorney, "set_type": e.set_type,
         "accepted_at": e.accepted_at, "source_matter_id": e.source_matter_id, "size": size(e.sha256)}
        for e in read.ledger.entries if e.is_example
    ]  # fmt: skip
    out["superseded"] = [
        {"file_id": e.file_id, "sha256": e.sha256, "retired": e.retired is not None} for e in read.ledger.superseded
    ]
    return out


def _client_request(socket_path: str) -> Request:
    client = BrokerClient(socket_path, timeout=BROKER_TIMEOUT_S)
    return client._request


def main(argv: list[str] | None = None, *, euid: Callable[[], int] = os.geteuid, request: Request | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tasks.library_stock_seat")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit", help="stock the example tasks.library_setup.stock wrote")
    s.add_argument("--dir", required=True, type=Path)
    s.add_argument("--sha256", required=True, help="the sha256 of the made bytes, as the caller computed it")
    s.add_argument("--source-matter-id", default=None)
    s.add_argument("--wait", type=float, default=WAIT_SECONDS)
    sub.add_parser("ledger", help="the installed ledger's examples, without bytes")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if args.cmd == "ledger":
        out = ledger()
        print(json.dumps(out, sort_keys=True))
        return 0 if out["state"] in ("ok", "empty") else 1
    if euid() != 0:
        out = _answer("refused", ["not_root"])
    elif request is None and not os.environ.get(SOCKET_ENV, "").strip():
        out = _answer("broker_unreachable", ["no_broker_socket"])
    else:
        ask = request or _client_request(os.environ[SOCKET_ENV].strip())
        out = submit(ask, args.dir, args.sha256, args.source_matter_id, args.wait)
    print(json.dumps(out, sort_keys=True))
    return 0 if out["status"] in ACCEPTED else 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["ACCEPTED", "MAX_COPY_BYTES", "WAIT_SECONDS", "Refused", "ledger", "main", "read_pair", "submit", "wait"]
