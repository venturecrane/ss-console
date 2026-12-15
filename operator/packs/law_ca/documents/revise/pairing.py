"""Which response each new exhibit is attached to, and its letter: read by code from the request's own words.

A new exhibit change carries ``thing``, the request's own words naming what it attaches ("the scene
photos"), and ``responses``, the item numbers the propose run read for it. Code never takes the run's
pairing on trust (review 2026-12-07, fourth read: an exhibit listed first was cut as A and attached to the
first response, whatever the request said):

- ``thing`` must stand once, as a run of words, in its change's quote;
- the exhibits sharing a quote are ordered by where their things start in it, and that is the order their
  letters follow (the first thing the request names gets the earlier letter);
- each is paired with responses the quote names: one exhibit with every one of them; things and responses
  every exhibit with the one response a quote names; things and responses interleaved ("the photos to
  RFP 3 and the report to RFP 5", "to RFP 3 the photos, and to RFP 5 the report") each with the response
  nearest it, after it or, when a response comes first, before it;
  otherwise as many things as responses, k-th with k-th ("... to RFP 3 and RFP 5, respectively");
- the run's ``responses`` must equal code's pairing; a mismatch is re-asked once (``Refused.reask``);
- a file named for another thing the request names, and not for its own, is a swap code can see (the
  records work's name relation, records_contract.relate); whether a file IS the thing is the checker's to
  judge from its pages (flow.py), never a file name's.

What code cannot read (things overlapping or standing twice, counts that differ with no interleaving, a
response the request does not name, a visible swap) holds: nothing filed.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

from records_contract import relate

from packs.law_ca.discovery import exhibits as labelling
from packs.law_ca.documents.revise import named


class Unpaired(ValueError):
    """The request's words do not pair the exhibits with responses; ``reask``: the run may correct it."""

    def __init__(self, why: str, *, reask: bool = False) -> None:
        super().__init__(why)
        self.why, self.reask = why, reask


def is_new(raw: dict[str, Any]) -> bool:
    return not raw.get("exhibit")


def _key(p: Any) -> tuple[str, str]:
    return (p.file, " ".join(named._words(p.quote)))


def _start(p: Any) -> tuple[int, int]:
    """Where the change's thing stands in its quote (character span); Unpaired unless exactly once."""
    thing = str(p.raw.get("thing") or "")
    if not named._words(thing):
        raise Unpaired(f"change {p.n}: a new exhibit gives the request's own words for what it attaches", reask=True)
    found = named.spans(thing, p.quote)
    if not found:
        raise Unpaired(f"change {p.n}: {thing!r} is not words of its quote", reask=True)
    if len(found) > 1:
        raise Unpaired(f"change {p.n}: {thing!r} stands more than once in its quote; which is meant cannot be read")
    return found[0]


def _items(p: Any, docs: dict[str, Any]) -> list[tuple[int, str]]:
    """The response numbers the quote names in the change's own document, in order: (position, number)."""
    units = docs.get(p.file)
    have = {u.number for u in units.items()} if units is not None else set()
    out: list[tuple[int, str]] = []
    for s, _e, nums in named.mentions(p.quote, frozenset(have)):
        out += [(s, n) for n in nums if n in have and n not in {x for _, x in out}]
    return out


def _nearest(
    placed: list[tuple[tuple[int, int], Any]], items: list[tuple[int, str]], after: bool
) -> dict[int, list[str]] | None:
    """Each thing with the response named nearest after it (or before it); None unless every thing gets one
    and every response is taken."""
    out: dict[int, list[str]] = {}
    for span, p in placed:
        near = [n for at, n in items if at > span[1]] if after else [n for at, n in items if at < span[0]][::-1]
        if not near:
            return None
        out[p.n] = [near[0]]
    return out if {n for v in out.values() for n in v} == {n for _, n in items} else None


def _group(group: list[Any], docs: dict[str, Any]) -> dict[int, list[str]]:
    """One quote's exhibits paired with its responses (module docstring)."""
    placed = sorted(((_start(p), p) for p in group), key=lambda x: x[0])
    for (a, _), (b, _) in zip(placed, placed[1:]):
        if b[0] < a[1]:
            raise Unpaired("two exhibits' words overlap in the request; which is which cannot be read")
    items = _items(group[0], docs)
    if not items:
        raise Unpaired(f"change {group[0].n}: its quote names no response of {group[0].file} to attach it to")
    if len(placed) == 1 or len(items) == 1:  # one exhibit to every response, or every exhibit to the one
        return {p.n: [n for _, n in items] for _span, p in placed}
    first, last = placed[0][0][0], placed[-1][0][0]
    if any(first < at < last for at, _ in items):
        ways = (False, True) if items[0][0] < first else (True, False)
        for after in ways:  # the responses named before the things they take, or after them
            got = _nearest(placed, items, after)
            if got is not None:
                return got
        raise Unpaired("the request names exhibits and responses in an order that does not pair them")
    if len(items) != len(placed):
        raise Unpaired(f"{len(placed)} exhibits and {len(items)} responses, and the request does not pair them")
    return {p.n: [n] for (_span, p), (_at, n) in zip(placed, items)}


def pairing(new: list[Any], docs: dict[str, Any]) -> dict[int, list[str]]:
    """Each new exhibit change's response numbers, read from the request (module docstring); Unpaired."""
    groups: dict[tuple[str, str], list[Any]] = {}
    for p in new:
        groups.setdefault(_key(p), []).append(p)
    out: dict[int, list[str]] = {}
    for group in groups.values():
        out |= _group(group, docs)
    return out


def ordered(new: list[Any], request: str) -> list[Any]:
    """New exhibit changes in the order the request names their things: their letters follow it."""

    def at(p: Any) -> tuple[int, int]:
        where = named.spans(p.quote, request)
        found = named.spans(str(p.raw.get("thing") or ""), p.quote)
        return (where[0][0] if where else 0, found[0][0] if found else 0)

    return sorted(new, key=at)


def _relates(p: Any, thing: str) -> bool:
    source = p.raw.get("source") or {}
    path = PurePosixPath(str(source.get("file") or ""))
    return relate.relates(labelling.shown(path.name), str(path.parent), thing)


def swapped(p: Any, new: list[Any]) -> str | None:
    """Another new exhibit's thing that the file is named for, when it is not named for its own: the one
    swap code can see (the police report attached as "the scene photos" when the request names both). A
    file named for nothing the request names is no hold here: the checker opens it (flow.py)."""
    own = str(p.raw.get("thing") or "")
    if _relates(p, own):
        return None
    for q in new:
        other = str(q.raw.get("thing") or "")
        if q is not p and named._words(other) != named._words(own) and _relates(p, other):
            return other
    return None


def check(new: list[Any], docs: dict[str, Any]) -> None:
    """Every new exhibit change paired as code reads the request, and its file related to its thing; or
    Unpaired (module docstring)."""
    code = pairing(new, docs)
    for p in new:
        said = sorted(str(x) for x in p.raw.get("responses") or [])
        if said != sorted(code[p.n]):
            raise Unpaired(
                f"change {p.n}: it attaches {p.raw.get('thing')!r} to No. {', '.join(said) or 'none'}, and the "
                f"request attaches it to No. {', '.join(code[p.n])}",
                reask=True,
            )
        other = swapped(p, new)
        if other is not None:
            shown = labelling.shown(str((p.raw.get("source") or {}).get("file")))
            raise Unpaired(f"change {p.n}: it attaches {shown!r} as {p.raw.get('thing')!r}, a file named for {other!r}")


__all__ = ["Unpaired", "check", "is_new", "ordered", "pairing", "swapped"]
