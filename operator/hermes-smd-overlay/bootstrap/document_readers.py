"""The on-box rule for ``document_readers``: who the client's documents are written to.
Absent means a law firm's readers (``core/knowledge_base/wording_rules_store.py`` ``READERS``). The console's half is
``sections-document-readers.ts``; the parity cases hold the two together."""

from __future__ import annotations

from typing import Any

from core.knowledge_base.wording_rules_store import READERS_SETTING, readers_of


def errors_for(cfg: dict[str, Any]) -> list[str]:
    """Why the seat's list cannot be used: it is refused unless the reader takes every name on it."""
    if READERS_SETTING not in cfg:
        return []
    raw = cfg[READERS_SETTING]
    if isinstance(raw, list) and raw and list(readers_of(cfg)) == raw:
        return []
    return [
        f"{READERS_SETTING}: must list one or more different names in lower case, digits and underscores"
    ]


__all__ = ["errors_for"]
