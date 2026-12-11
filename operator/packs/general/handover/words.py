"""A words revision of a delivered file, written and proven by code (the hand-over design, section 3).

The agent reads the email and returns each change with the email's own words it answers (``quote``).
Code checks every quote is in the email word for word (whitespace aside), writes the changes into the
firm's own file with the firm's pack (``packs.<pack>.documents.revise``: ``apply`` and ``prove``) and proves
nothing outside the units those changes name moved. All or none: one change that fails and no file is
written. Which units the attorney meant is the agent's reading, judged by the second read
(``second_read.py``: ``not_what_was_asked``, ``left_undone``); nothing here decides it by pattern.

The engine is found by the pack's name in an allow-list (:data:`ENGINES`), the one place a pack is named.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from types import ModuleType
from typing import Any

from packs.general.handover.result import CONFORM, Change


class Refused(ValueError):
    """Nothing is written; ``code`` says which proof failed."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


#: The kinds the pack's apply writes in place. ``exhibit_add`` cuts pages into a new exhibit, a path of the
#: pack's own revision flow that this kind does not run: refused, never approximated.
APPLIED = ("replace", "shorten", "add_sentence", "caption_field", "append_item")


def _norm(text: str) -> str:
    return " ".join(text.replace("’", "'").replace("“", '"').replace("”", '"').split())


def quote_in(email: str, quote: str) -> bool:
    """The quote is in the email, word for word, whitespace and curly quotes aside."""
    q = _norm(quote)
    return bool(q) and q in _norm(email)


def _law_ca() -> tuple[ModuleType, ModuleType]:
    from packs.law_ca.documents.revise import apply, prove

    return apply, prove


#: Each pack that holds a revision engine, by name: an allow-list, never an import of a name the inputs give.
ENGINES = {"law_ca": _law_ca}


def engine(pack: str) -> tuple[ModuleType, ModuleType]:
    """The firm's pack's revision ``apply`` and ``prove`` modules."""
    found = ENGINES.get(pack)
    if found is None:
        raise Refused("no_engine", f"the pack {pack!r} has no revision engine")
    return found()


def revise(email: str, delivered: Mapping[str, bytes], changes: Sequence[Change], pack: str) -> dict[str, bytes]:
    """Each named delivered file with its changes written and proven, or Refused (nothing written)."""
    words = [c for c in changes if c.kind != CONFORM]
    if not words:
        return {}
    for c in words:
        if not quote_in(email, c.quote):
            raise Refused("quote_not_in_email", f"a change to {c.file} quotes words the email does not hold")
        if c.file not in delivered:
            raise Refused("file_not_delivered", f"{c.file} is not a document the hand-over was given")
        if c.kind not in APPLIED:
            raise Refused("kind_not_applied", f"{c.kind} is not written by this kind")
    apply_mod, prove_mod = engine(pack)
    by_file: dict[str, list[Any]] = defaultdict(list)
    for c in words:
        by_file[c.file].append(apply_mod.Change(target=c.target, part=c.part, kind=c.kind, text=c.text))
    out: dict[str, bytes] = {}
    for file, made in by_file.items():
        try:
            after = apply_mod.apply(delivered[file], made)
        except apply_mod.ApplyError as exc:
            raise Refused(f"apply_{exc.code}", exc.why) from exc
        try:
            prove_mod.prove(delivered[file], after, made)
        except prove_mod.Unproven as exc:
            raise Refused(f"prove_{exc.code}", exc.why) from exc
        out[file] = after
    return out


__all__ = ["APPLIED", "Refused", "engine", "quote_in", "revise"]
