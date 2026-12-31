"""What was hidden in a PDF, as :mod:`.hide` wrote it down, and the way to it. Nothing that opens a PDF is imported until
one is: this module is read on every request."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

FOLDER = "hidden"  # in the request's home: the files made, their records and their close-ups


def record_of(home: Path, data: bytes) -> dict[str, Any] | None:
    """What :mod:`.hide` wrote of these very bytes when it made them."""
    at = home / FOLDER / f"{hashlib.sha256(data).hexdigest()}.json"
    return json.loads(at.read_text()) if at.is_file() else None


def redact(home: Path, source: Path, places: Path, say: Callable[[str], object]) -> bool:
    """:func:`.hide.hide`, the one way a detail is hidden."""
    from .hide import hide

    return hide(home, source, places, say)


def look(home: Path, source: Path, places: Path, say: Callable[[str], object]) -> bool:
    """:func:`.close_up.look`: named places of any PDF, as it prints and as the file holds them."""
    from .close_up import look as looked

    return looked(home, source, places, say)


def listed(home: Path, path: Path) -> list[str]:
    """Each place hidden in a file handed back, for the Checker: its page, its reason and its two close-ups."""
    out = []
    for n, page in ((record_of(home, path.read_bytes()) or {}).get("pages") or {}).items():
        for p in page["places"]:
            cuts = f" Its edge cuts {p['cuts']}." if p.get("cuts") else ""
            out.append(
                f"HIDDEN in {path}: page {n}: {p['why'].rstrip('.')}.{cuts} As it prints: {p['printed']} "
                f"What the file holds: {p['close_up']}"
            )
    return out
