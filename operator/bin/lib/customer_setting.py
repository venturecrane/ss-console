"""What the laptop's shell scripts ask of a client's customer.yaml, through the shared reader.

``operator/bin/customer-setting <question> <customer.yaml> [words]`` prints the answer, one value a line. A question
that cannot be answered prints nothing and exits non-zero, naming the file and the reason: these scripts are run by
hand, and a guessed address or link could reach a client.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

from bin.lib import seat_config


def _guest(size: str) -> tuple[str, int]:
    """(cpu_kind, cpus) that a Fly size name says. A size Fly does not sell is refused, never read as one CPU: a
    template that fixed the count at one put seats authored at two on one (ss#2612)."""
    found = re.fullmatch(r"(shared-cpu|performance)-(1|2|4|6|8|16)x", size)
    if not found:
        raise ValueError(f"machine.size {size!r} is not a Fly guest (shared-cpu-Nx or performance-Nx, N 1 to 16)")
    return found[1].removesuffix("-cpu"), int(found[2])


def machine(path: str | Path) -> list[Any]:
    """What fly.toml is rendered from: customer_id, fly_region, size, memory_mb, cpu_kind, cpus."""
    doc = seat_config.load(path, encoding="utf-8", on_missing="raise") or {}
    authored = doc.get("machine") or {}
    size, memory = authored.get("size", "shared-cpu-2x"), authored.get("memory_mb", 2048)
    return [doc["customer_id"], doc["fly_region"], size, memory, *_guest(str(size))]


def authored_guest(path: str | Path) -> tuple[str, int, int]:
    """(cpu_kind, cpus, memory_mb) the seat authors, to hold against the guest Fly reports. Nothing is assumed."""
    doc = seat_config.load(path, encoding="utf-8", on_missing="raise") or {}
    authored = doc.get("machine") or {}
    memory = int(authored.get("memory_mb") or 0)
    if memory <= 0:
        raise ValueError(f"{path}: machine.memory_mb {memory} is not a Fly guest")
    return (*_guest(str(authored.get("size") or "")), memory)


def _connectors(path: str | Path) -> list[dict[str, Any]]:
    doc = seat_config.load(path, encoding="utf-8", on_missing="raise") or {}
    return [c for c in (doc.get("connectors") or {}).values() if isinstance(c, dict)]


def channels(path: str | Path) -> list[str]:
    """Each connector's adapter, backend and webhook_url as ``key=value``: what a provisioning gate matches."""
    keys = ("adapter", "backend", "webhook_url")
    return [f"{k}={v}" for c in _connectors(path) for k in keys if (v := str(c.get(k) or "").strip())]


def connector(path: str | Path, which: str, *fields: str) -> list[str]:
    """``fields`` of the first connector that ``which`` names (``backend=mcp:ga4``); each is "" when none does.

    A field is a name, dotted for one inside a block. ``name=default`` is a choice from a fixed set: in lower case,
    and the default when the connector does not say."""
    key, _, value = which.partition("=")
    chosen = next((c for c in _connectors(path) if str(c.get(key, "")) == value), {})
    out = []
    for field in fields:
        name, is_choice, default = field.partition("=")
        *blocks, last = name.split(".")
        block = chosen
        for step in blocks:
            block = block.get(step) or {}
        out.append(
            str(block.get(last, default)).strip().lower() or default
            if is_choice
            else str(block.get(last) or "").strip()
        )
    return out


def administrator(path: str | Path) -> list[str]:
    """The email address of the first administrator who has one."""
    doc = seat_config.load(path, encoding="utf-8", on_missing="raise") or {}
    users = [u for u in doc.get("users") or [] if isinstance(u, dict)]
    return [str(u["email"]).strip() for u in users if u.get("role") == "principal" and u.get("email")][:1]


QUESTIONS = {"machine": machine, "guest": authored_guest, "channels": channels}
QUESTIONS |= {"connector": connector, "administrator": administrator}

if __name__ == "__main__":
    question, file, *words = sys.argv[1:]
    try:
        answer = QUESTIONS[question](file, *words)
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with the file is the reason the script stops with
        sys.exit(f"customer-setting: {question}: {file}: {type(exc).__name__}: {exc}")
    print(*answer, sep="\n")
