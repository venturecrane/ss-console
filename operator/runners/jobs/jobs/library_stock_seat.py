"""Root's half of stocking one example into a firm's Document Library, run on the seat (2026-12-21).

    python -m jobs.library_stock_seat submit --dir DIR [--source-matter-id ID] [--wait SECONDS]
    python -m jobs.library_stock_seat ledger

WHY. A root command the firm's ops workspace sends runs from an empty environment
(``seat_bound.seat_command``), so it holds no R2 keys and cannot run the hand
tool ``establish_intake/library_stock.py``. This speaks to the broker's socket
instead (``daemon.SOCKET_ENV``, as ``handover_seat`` does): the broker checks the
example and spools it for the intake's root writer
(``workspace_broker/library_stock_verbs.py``), which runs every check a firm's
own acceptance gets and writes the vault.

* ``submit``: reads the pair ``jobs/library_setup/stock.write`` left in DIR
  (``library-file.docx`` and ``library-file.json``; the sidecar's optional
  ``source_matter_id``, which ``--source-matter-id`` adds or overrides), sends
  ``library_stock_submit``, then reads ``library_stock_status`` every
  :data:`POLL_SECONDS` until the intake answers or ``--wait`` (default
  :data:`WAIT_SECONDS`) passes. Prints one JSON line ``{"status", "reasons",
  "run_id"}``; exits 0 on ``installed`` or ``accepted_pending_install``, 1
  otherwise. Statuses of its own: ``refused`` (the broker spooled nothing; the
  reason's code is first in ``reasons``), ``timeout`` (spooled, no answer in
  time; the run still completes), ``broker_unreachable``, ``unreadable``.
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
import sys
import time
from pathlib import Path
from typing import Any, Callable

from .broker_client import BrokerClient, BrokerError
from .daemon import SOCKET_ENV
from .library_setup.stock import MADE, SIDECAR
from .seat_layout import SPECS

#: The intake waits up to 90 s for the applier; this waits longer (``library_setup_handoff.WAIT_SECONDS``).
WAIT_SECONDS = 240.0
POLL_SECONDS = 5.0
#: The answers that mean the library holds the example.
ACCEPTED = ("installed", "accepted_pending_install")
#: One broker answer's bound (``handover_seat.BROKER_TIMEOUT_S``).
BROKER_TIMEOUT_S = 120.0

Request = Callable[[dict[str, Any]], dict[str, Any]]


def read_pair(directory: Path, source_matter_id: str | None) -> tuple[dict[str, Any], bytes] | str:
    """(the submit request without its action, the bytes), or why the pair cannot be sent."""
    try:
        side = json.loads((directory / SIDECAR).read_text("utf-8"))
        data = (directory / MADE).read_bytes()
    except (OSError, ValueError) as exc:
        return f"the made file cannot be read ({type(exc).__name__})"
    if not isinstance(side, dict) or side.get("contract") != "example":
        return "only an example is stocked this way"
    matter = source_matter_id or side.get("source_matter_id") or None
    request = {
        "kind": side.get("kind"),
        "attorney": side.get("attorney") or None,
        "set_type": side.get("set_type") or None,
        "source_file_id": side.get("source_file_id"),
        "source_version": side.get("source_version") or "filed",
        "source_matter_id": matter,
        "sha256": hashlib.sha256(data).hexdigest(),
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
        if got.get("state") == "complete":
            return _answer(str(got.get("status") or "error"), [str(r) for r in got.get("reasons") or []], run_id)
        if clock() >= deadline:
            return _answer("timeout", ["the intake did not answer in time; the run still completes"], run_id)
        sleep(POLL_SECONDS)


def submit(
    request: Request,
    directory: Path,
    source_matter_id: str | None = None,
    seconds: float = WAIT_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    pair = read_pair(directory, source_matter_id)
    if isinstance(pair, str):
        return _answer("unreadable", [pair])
    body, _data = pair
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
    ap = argparse.ArgumentParser(prog="python -m jobs.library_stock_seat")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit", help="stock the example jobs.library_setup.stock wrote")
    s.add_argument("--dir", required=True, type=Path)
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
        out = submit(ask, args.dir, args.source_matter_id, args.wait)
    print(json.dumps(out, sort_keys=True))
    return 0 if out["status"] in ACCEPTED else 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["ACCEPTED", "WAIT_SECONDS", "ledger", "main", "read_pair", "submit", "wait"]
