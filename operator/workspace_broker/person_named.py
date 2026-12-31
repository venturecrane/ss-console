"""One person's address taken out of a row that is not theirs and only names them (stdlib only, no database here).

``person_purge`` deletes what is a person's. A delivered document's row, and an item SMD was given, stay when the person
goes: this answers what such a row's column reads with their address gone. The value it was given means it held none.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

#: The keys of one delivered file that may hold a person's address.
_WHOSE = ("person", "attorney")


def loaded(raw: object) -> Any:
    """``raw`` as JSON, or None when it is not."""
    try:
        return json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        return None


def without(table: str, raw: object, address: str, bare: Callable[[object], str | None]) -> object:
    """``raw``, the column of ``table`` that may name ``address``, without it. ``bare``: an address as it is compared."""
    if table == "smd_owed":
        whole = rf"(?<![\w.+'-]){re.escape(address)}(?![\w-]|\.\w)"
        return re.sub(whole, "(removed)", raw, flags=re.IGNORECASE) if isinstance(raw, str) else raw
    files = loaded(raw)
    if not isinstance(files, list):
        return raw
    kept = [
        {k: v for k, v in f.items() if k not in _WHOSE or bare(v) != address} if isinstance(f, dict) else f
        for f in files
    ]
    return raw if kept == files else json.dumps(kept)


__all__ = ["loaded", "without"]
