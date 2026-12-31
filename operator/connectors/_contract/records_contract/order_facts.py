"""The one quote check: whether words are printed on the page they cite, whitespace and case aside. Stdlib only."""

from __future__ import annotations

from typing import Any

from records_contract import set_names


# -- names ------------------------------------------------------------------------------------------------


def flat(text: str) -> str:
    """Words as every quote check compares them (records_contract.set_names ``norm``)."""
    return set_names.norm(text)


# -- the facts code read itself ------------------------------------------------------------------------------


def on_page(pages: list[str] | None, page: Any, quote: Any) -> bool:
    """Whether ``quote`` is printed (whitespace and case aside) on page ``page`` (from 1) of a file whose text
    code read itself, ``pages`` split at form feeds. The one quote check (document_deliverables/support/result_cites.py)."""
    if pages is None or type(page) is not int or not 1 <= page <= len(pages) or not isinstance(quote, str):
        return False
    return bool(flat(quote)) and flat(quote) in flat(pages[page - 1])


__all__ = [
    "flat",
    "on_page",
]
