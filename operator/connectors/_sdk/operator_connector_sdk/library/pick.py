"""Which of a firm's accepted examples (or bases) a document is drafted from and held to, for its attorney.

One rule for both routes that draft a firm's documents (2026-12-10): the seat's drafting lane
(runners/jobs/jobs/drafting/library_examples.py) and the client workspace's (workrunner_adapters/
library_choice.py, which lays out the files its drafter reads and its format checks compare with).

THE RULE. A document of one kind of set (or of none, for a kind with no set types) is the attorney's: the
matter's responsible attorney, or one the request names (resolver.choose_signer). Its tiers, best first:

1. ``attorney``: that attorney's own accepted files of this kind of set;
2. ``firm``: the firm's own (accepted for no attorney) of this kind of set.

Never another kind of set's file, and never an untyped file for a typed document. The firm's documents differ
by attorney (measured on the first firm, 2026-12-10: formatting differs by attorney in every kind of set it
holds), so the files a document is held to are one tier's (``chosen``): the attorney's own where there are any,
else the firm's. ``tiers`` gives both, in that order, for a drafter that reads the firm's beside the
attorney's. STANDARD LIBRARY ONLY.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TypeVar

T = TypeVar("T")
ATTORNEY, FIRM = "attorney", "firm"
#: An item's (kind of set, attorney key): None for a file of no kind of set, None for the firm's own.
Key = Callable[[T], tuple[str | None, str | None]]


def tiers(items: Iterable[T], set_type: str | None, attorney: str | None, key: Key) -> list[tuple[str, list[T]]]:
    """Each tier's files for a document of ``set_type`` and ``attorney`` (a key), best first, in their order."""
    items = list(items)
    out = []
    for tier, who in ((ATTORNEY, attorney), (FIRM, None)):
        if tier == ATTORNEY and not attorney:
            continue
        out.append((tier, [x for x in items if key(x) == (set_type, who)]))
    return out


def chosen(items: Iterable[T], set_type: str | None, attorney: str | None, key: Key) -> tuple[str | None, list[T]]:
    """The one tier a document is drafted from and held to: the attorney's own, else the firm's; (None, [])
    when neither holds a file of its kind of set."""
    return next(((tier, found) for tier, found in tiers(items, set_type, attorney, key) if found), (None, []))


__all__ = ["ATTORNEY", "FIRM", "chosen", "tiers"]
