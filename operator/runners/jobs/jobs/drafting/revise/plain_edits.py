"""The attorney's plain word edit to a response, made by code: a pure function,
NOT wired into any job yet (the one-path changer, 2026-12-02, decides where it
runs; until then nothing calls it but its tests).

WHY (2026-12-02). Failed changes replayed against every lane fix still would
not have delivered what was asked (REPLAY-4292): "change 'March 3' to 'March
5' in No. 4" needs no judgment about legal substance, since the old words and
the new are both his, so code makes the edit, never a model.

An edit ``{"kind": "replace_words", "unit", "number", "old", "new", "quote"}``
is kept only when ``quote`` is in his email (words compared,
``checklist._quoted``) and ``old`` and ``new`` are both inside that quote, old
first. ``old`` becomes ``new`` in response ``number`` only when ``old`` occurs
there exactly once as whole words (never inside a longer word or number).
Anything else is ``EditRefused``. No ``edits`` key: nothing changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..paper import target as tg
from .checklist import _quoted

KINDS = ("replace_words",)
KEY = "edits"
MAX_TEXT = 300
_FIELDS = ("kind", "unit", "number", "old", "new", "quote")


class EditRefused(ValueError):
    pass


@dataclass(frozen=True)
class Edit:
    kind: str
    unit: str
    number: str
    old: str
    new: str
    quote: str


def load(raw: Any, email: str) -> tuple[Edit, ...]:
    """The checked edits of an instructions record; raises ``EditRefused``."""
    items = raw.get(KEY) if isinstance(raw, dict) else None
    if not items:
        return ()
    if not isinstance(items, list):
        raise EditRefused(f"{KEY} is not a list")
    return tuple(_one(it, email, f"edit {n}") for n, it in enumerate(items, 1))


def _one(it: Any, email: str, where: str) -> Edit:
    raw = [it.get(k) for k in _FIELDS] if isinstance(it, dict) else []
    vals = [v for v in raw if isinstance(v, str)]
    if len(vals) != len(_FIELDS):
        raise EditRefused(f"{where}: kind, unit, number, old, new and quote are each text")
    e = Edit(*vals)
    if e.kind not in KINDS:
        raise EditRefused(f"{where}: kind is one of {list(KINDS)}")
    if not e.number.strip() or not e.old.strip() or e.old == e.new or max(len(e.old), len(e.new)) > MAX_TEXT:
        raise EditRefused(f"{where}: one response number, and old and new differ, 1 to {MAX_TEXT} characters each")
    if not e.quote.strip() or not _quoted(e.quote, email):
        raise EditRefused(f"{where}: its quote is not in the email")
    at = e.quote.find(e.old)
    if at < 0 or e.quote.find(e.new, at + len(e.old)) < 0:
        raise EditRefused(f"{where}: old and new are not both in his quoted instruction, old first")
    if e.old not in email or e.new not in email:
        raise EditRefused(f"{where}: old and new are not his words character for character")
    return e


def unmade(edits: tuple[Edit, ...], made: dict[str, list[dict[str, str]]]) -> list[Edit]:
    """The edits no unit made (``made``: each unit's ``in_responses`` result):
    the caller fails each by name, never skips it (review, 2026-12-02)."""
    done = {(u, d["number"], d["old"], d["new"]) for u, rows in made.items() for d in rows}
    return [e for e in edits if (e.unit, e.number, e.old, e.new) not in done]


def _word(old: str) -> re.Pattern[str]:
    """``old`` as whole words: not inside a longer word or number."""
    return re.compile(rf"(?<![\w]){re.escape(old)}(?![\w])")


def in_responses(
    doc: tg.Document, edits: tuple[Edit, ...], unit: str, bodies: dict[str, list[str]], why: dict[str, list[str]]
) -> list[dict[str, str]]:
    """Each edit of this unit made in ``bodies``; what was done."""
    by, done = doc.by_number(), []
    for e in edits:
        if e.unit != unit:
            continue
        r = by.get(e.number)
        if r is None:
            raise EditRefused(f"response {e.number} is not in this document")
        cur = bodies.get(e.number) or [doc.blocks[i] for i in r.editable]
        pat = _word(e.old)
        if sum(len(pat.findall(b)) for b in cur) != 1:
            raise EditRefused(f"response {e.number} does not hold {e.old!r} exactly once as whole words")
        bodies[e.number] = [pat.sub(lambda _m, new=e.new: new, b) for b in cur]
        why.setdefault(e.number, []).append("email")
        done.append({"number": e.number, "old": e.old, "new": e.new})
    return done


__all__ = ["KEY", "KINDS", "Edit", "EditRefused", "in_responses", "load", "unmade"]
