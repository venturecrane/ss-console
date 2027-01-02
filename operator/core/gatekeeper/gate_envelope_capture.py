"""Keeps what a vendor's delivery really carried, on SMD's own proving rig, for working out a vendor's envelope.

The gate's logs and the Record never hold a body, so a delivery the gate held back leaves no trace of what was in it.
Two things must both be true before one is kept: ``SMD_GATE_ENVELOPE_CAPTURE_DIR`` is set, and the live settings say
``seat.kind: proving``. Here anything unreadable means no: the fault to avoid is a client's words written to a new
place. Only a verified body gets here, the files are capped in number, a cut body says it was cut, and nothing raises
into the gate."""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
from typing import Any

from shared import customer_config

logger = logging.getLogger(__name__)

CAPTURE_DIR_ENV = "SMD_GATE_ENVELOPE_CAPTURE_DIR"
MAX_FILES_ENV = "SMD_GATE_ENVELOPE_CAPTURE_MAX_FILES"
MAX_BYTES_ENV = "SMD_GATE_ENVELOPE_CAPTURE_MAX_BYTES"

_DEFAULT_MAX_FILES = 50
_DEFAULT_MAX_BYTES = 65_536

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _int_env(name: str, default: int) -> int:
    """Read a positive int from the environment; any surprise yields the default."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw.strip())
    except (AttributeError, TypeError, ValueError):
        return default
    return value if value > 0 else default


def _safe(token: object, fallback: str) -> str:
    text = _UNSAFE.sub("-", str(token or "")).strip("-")
    return text[:64] or fallback


def seat_is_proving(config: Any) -> bool:
    """Whether the seat says it is a proving rig. Anything else, or nothing, is no."""
    seat = config.get("seat") if isinstance(config, dict) else None
    kind = seat.get("kind") if isinstance(seat, dict) else None
    return isinstance(kind, str) and kind.strip().lower() == "proving"


def _live_seat_is_proving() -> bool:
    try:
        return seat_is_proving(customer_config.CustomerConfig.from_volume()._data)
    except Exception:  # noqa: BLE001 - unreadable settings keep nothing
        logger.warning("envelope-capture: live config read failed; not capturing", exc_info=True)
        return False


def build_record(*, route: str, request_id: str, body: bytes, max_bytes: int, now: float) -> dict[str, Any]:
    """The record: the body as text, or base64 where it is not UTF-8, and whether it was cut."""
    truncated = len(body) > max_bytes
    kept = body[:max_bytes] if truncated else body
    record: dict[str, Any] = {
        "captured_at": now,
        "route": route,
        "request_id": request_id,
        "body_bytes": len(body),
        "truncated": truncated,
    }
    try:
        record["body"] = kept.decode("utf-8")
        record["body_encoding"] = "utf-8"
    except UnicodeDecodeError:
        record["body"] = base64.b64encode(kept).decode("ascii")
        record["body_encoding"] = "base64"
    return record


def capture(*, route: str, request_id: str, body: bytes, now: float | None = None) -> str | None:
    """Keep one envelope and return its path, or do nothing and return None."""
    try:
        directory = os.environ.get(CAPTURE_DIR_ENV)
        if not directory or not directory.strip():
            return None
        if not _live_seat_is_proving():
            return None

        directory = directory.strip()
        os.makedirs(directory, mode=0o700, exist_ok=True)

        max_files = _int_env(MAX_FILES_ENV, _DEFAULT_MAX_FILES)
        existing = [n for n in os.listdir(directory) if n.endswith(".json")]
        if len(existing) >= max_files:
            logger.info(
                "envelope-capture: cap reached (%d files); not capturing %s/%s",
                max_files,
                route,
                request_id,
            )
            return None

        reference = time.time() if now is None else now
        record = build_record(
            route=route,
            request_id=request_id,
            body=body,
            max_bytes=_int_env(MAX_BYTES_ENV, _DEFAULT_MAX_BYTES),
            now=reference,
        )

        name = f"{reference:.6f}-{_safe(route, 'route')}-{_safe(request_id, 'req')}.json"
        path = os.path.join(directory, name)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, json.dumps(record, sort_keys=True).encode("utf-8"))
        finally:
            os.close(fd)
        logger.info("envelope-capture: wrote %s (%d bytes)", name, record["body_bytes"])
        return path
    except Exception:  # noqa: BLE001 — it must never break the gate
        logger.warning("envelope-capture: failed; continuing", exc_info=True)
        return None
