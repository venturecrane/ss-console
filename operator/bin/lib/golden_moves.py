"""How a golden that keeps a map of rows, one per function, compares when a row changes its name.

A function moved or renamed, or two folded into one, is one row gone and one new. Compared key by key, allowing both
paths would also allow whatever the new one answers. So a change that takes a row away and adds one names the PAIR:

  <map>.<old> -> <new>        the old row's answers are now the new row's. An answer that differs is its own path,
                              ``<map>.<old> -> <new>.<path>``, and needs its own entry: it names the old row it
                              excuses, so of two rows folded into one each is excused on its own.
  <map>.<old> -> <none> (nearest <new>: <every path that differs>)
                              no new row answers as the old one did. Written when no pair is named, or when the named
                              new row somewhere answers like NONE of the old rows folded into it, so an entry for a
                              row that is truly gone says which new row came closest and all of how it differs.

A change that only takes rows away, or only adds them, is compared as ``golden_diff`` compares anything.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from bin.lib import golden_diff as gd

TO = " -> "
NONE = "<none>"
#: What a row says of where its function is and how it is written. A move changes these; every other field is an answer.
PLACE = ("tree", "kind", "calls", "bind")

Compare = Callable[[Any, Any, str], list[str]]


def _answers(row: Any) -> Any:
    return {k: v for k, v in row.items() if k not in PLACE} if isinstance(row, dict) else row


def _apart(old: Any, new: Any) -> list[str]:
    return gd.diffs(_answers(old), _answers(new))


def _function(name: str) -> str:
    return name.rsplit("::", 1)[-1].rsplit(".", 1)[-1]


def _unpaired(name: str, row: Any, added: dict[str, Any]) -> str:
    """The path for a row that went while others came, with no pair named."""
    ranked = sorted((len(_apart(row, r)), _function(n) != _function(name), n) for n, r in added.items())
    count, _, nearest = ranked[0]
    if not count:
        return f"{name}{TO}{nearest}"
    return f"{name}{TO}{NONE} (nearest {nearest}: {', '.join(_apart(row, added[nearest]))})"


def _like_none(olds: list[Any], new: Any) -> bool:
    """Whether ``new`` has an answer that is no old row's: a path (or one above or below it) apart from every one."""
    first, *rest = ([f"{p}." for p in _apart(old, new)] for old in olds)
    return bool(rest) and any(
        all(any(p.startswith(q) or q.startswith(p) for q in other) for other in rest) for p in first
    )


def _pairs(old: dict[str, Any], new: dict[str, Any], path: str, named: set[str]) -> dict[str, str]:
    """The pairs this change names, old row to new, less any new row that answers like none of its old ones."""
    into = {o: n for o in sorted(old) if o not in new for n in sorted(new) if f"{path}.{o}{TO}{n}" in named}
    olds = {n: [old[o] for o, to in into.items() if to == n] + ([old[n]] if n in old else []) for n in into.values()}
    return {o: n for o, n in into.items() if not _like_none(olds[n], new[n])}


def _rows(old: dict[str, Any], new: dict[str, Any], path: str, named: set[str], compare: Compare) -> list[str]:
    gone = {n: r for n, r in old.items() if n not in new}
    added = {n: r for n, r in new.items() if n not in old}
    out = compare({n: r for n, r in old.items() if n in new}, {n: r for n, r in new.items() if n in old}, path)
    pairs = _pairs(old, new, path, named)
    for name, row in sorted(gone.items()):
        if name in pairs:
            pair = f"{path}.{name}{TO}{pairs[name]}"
            out += [pair, *compare(_answers(row), _answers(new[pairs[name]]), pair)]
        else:
            out.append(f"{path}.{_unpaired(name, row, added)}" if added else f"{path}.{name}")
    fresh = {n: r for n, r in added.items() if n not in pairs.values()}
    return list(dict.fromkeys(out + compare({}, fresh, path)))


def row_diffs(old: Any, new: Any, key: str, named: list[str], *, only_losses: bool = False) -> list[str]:
    """``golden_diff.diffs`` (or ``losses``) from ``old`` to ``new``, with every map called ``key`` compared as rows;
    ``named`` is what this change's own entries say, where a pair is read from."""
    compare = gd.losses if only_losses else gd.diffs
    return _walk(old, new, key, "", set(named), compare)


def _walk(old: Any, new: Any, key: str, path: str, named: set[str], compare: Compare) -> list[str]:
    if not (isinstance(old, dict) and isinstance(new, dict)):
        return compare(old, new, path)
    out: list[str] = []
    for k in sorted(set(old) | set(new), key=str):
        sub = f"{path}.{k}" if path else str(k)
        if k not in old or k not in new:
            out += compare({k: old[k]} if k in old else {}, {k: new[k]} if k in new else {}, path)
        elif k == key and isinstance(old[k], dict) and isinstance(new[k], dict):
            out += _rows(old[k], new[k], sub, named, compare)
        else:
            out += _walk(old[k], new[k], key, sub, named, compare)
    return out


__all__ = ["NONE", "PLACE", "TO", "row_diffs"]
