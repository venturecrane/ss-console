"""Which of a firm's accepted examples (or bases) a document is drafted from and held to, for its attorney.

One rule for both routes that draft a firm's documents (2026-12-10): the seat's drafting kind
(runners/tasks/tasks/drafting/library_examples.py) and the client workspace's (document_deliverables/support/
library_choice.py, which lays out the files its drafter reads, and the pack's format code, which holds a
document to them).

THE FALLING ORDER, for a document of one kind of set (or of none, for a kind with no set types) and its
attorney (the matter's responsible attorney, or one the request names: resolver.choose_signer):

1. ``attorney``: that attorney's own accepted files of this kind of set;
2. ``firm``: the firm's own (accepted for no attorney) of this kind of set;
3. ``attorney_any_set``: that attorney's own files that name no kind of set;
4. ``firm_any_set``: the firm's own files that name no kind of set;
5. ``other_set_type``: the firm's own files of one other kind of set (the first by name), for the format
   checks only.

Tiers 3 and 4 are reached only when the library holds no file of the document's kind of set for the attorney
or the firm (2026-12-10, proof 4 of #4523: a firm whose one response example names no set type had every
response draft unscored). Tier 5 only when it holds none of those either (proof 5: the firm's one response
example was of a set type no draft shared, and every response draft was held): the format checks compare
formatting, never a label's words, and a held task is worse. A drafter never reads another kind's
(``drafted_from``): a response to requests for admission is never written from a response to requests for
production.

The firm's documents differ by attorney (measured on the first firm, 2026-12-10: formatting differs by
attorney in every kind of set it holds), so the files a document is held to are one tier's (``chosen``): the
first that holds any. ``drafted_from`` gives a drafter the tiers of the first kind-of-set level that holds
any, the attorney's beside the firm's. STANDARD LIBRARY ONLY.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TypeVar

T = TypeVar("T")
ATTORNEY, FIRM = "attorney", "firm"
ATTORNEY_ANY_SET, FIRM_ANY_SET = "attorney_any_set", "firm_any_set"
OTHER_SET_TYPE = "other_set_type"
#: An item's (kind of set, attorney key): None for a file of no kind of set, None for the firm's own.
Key = Callable[[T], tuple[str | None, str | None]]


def _level(
    items: list[T], set_type: str | None, attorney: str | None, key: Key, names: tuple[str, str]
) -> list[tuple[str, list[T]]]:
    out = [] if not attorney else [(names[0], [x for x in items if key(x) == (set_type, attorney)])]
    return out + [(names[1], [x for x in items if key(x) == (set_type, None)])]


def tiers(items: Iterable[T], set_type: str | None, attorney: str | None, key: Key) -> list[tuple[str, list[T]]]:
    """Every tier's files for a document of ``set_type`` and ``attorney`` (a key), in the falling order."""
    items = list(items)
    typed = _level(items, set_type, attorney, key, (ATTORNEY, FIRM)) if set_type is not None else []
    others = sorted({key(x)[0] for x in items if key(x)[1] is None and key(x)[0] not in (None, set_type)})
    other = [(OTHER_SET_TYPE, [x for x in items if key(x) == (others[0], None)])] if others else []
    return typed + _level(items, None, attorney, key, (ATTORNEY_ANY_SET, FIRM_ANY_SET)) + other


def chosen(items: Iterable[T], set_type: str | None, attorney: str | None, key: Key) -> tuple[str | None, list[T]]:
    """The one tier a document is held to: the first in the falling order that holds any file; (None, [])
    when none does."""
    return next(((tier, found) for tier, found in tiers(items, set_type, attorney, key) if found), (None, []))


def drafted_from(items: Iterable[T], set_type: str | None, attorney: str | None, key: Key) -> list[tuple[str, list[T]]]:
    """The tiers a drafter reads: the attorney's and the firm's of the document's kind of set, or, where neither
    holds any, of no kind of set."""
    all_tiers = tiers(items, set_type, attorney, key)
    typed = [t for t in all_tiers if t[0] in (ATTORNEY, FIRM)]
    if any(found for _t, found in typed):
        return typed
    return [t for t in all_tiers if t[0] in (ATTORNEY_ANY_SET, FIRM_ANY_SET)]


__all__ = ["ATTORNEY", "ATTORNEY_ANY_SET", "FIRM", "FIRM_ANY_SET", "OTHER_SET_TYPE", "chosen", "drafted_from", "tiers"]
