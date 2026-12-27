"""The one kind of set a title or a file name names (records_contract/set_names.py's grammar)."""

from __future__ import annotations

from records_contract import set_names


def set_type_in(text: str) -> str | None:
    """The one set type ``text`` (a title, a file name) names; None when it names none or more than one."""
    hit = set_names.filed(text or "")
    return hit[0] if len(hit) == 1 else None


__all__ = ["set_type_in"]
