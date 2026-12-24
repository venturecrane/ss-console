"""Code's own search: which of many texts are about the same thing as one. Free, and the same every time.

A text scores for each rare word it shares, and twice for each value (an amount, a date, a number, a code). Two
rankings are joined, with and without the values: the page that gives the same thing with ANOTHER value shares only
the words, and it is the one a wrong fact is wrong against.
"""

from __future__ import annotations

import functools
import math
import re
from collections import Counter
from collections.abc import Hashable, Mapping
from typing import Generic, TypeVar

from workrunner_adapters import verify_statements as vs

K = TypeVar("K", bound=Hashable)
#: A word on more than this share of the texts says nothing of which one, once there are a few.
COMMON_SHARE, FEW = 0.5, 6
_WORD = re.compile(r"[a-z][a-z'’-]{2,}")
#: A value's kinds as verify_statements names them; its names are words here.
_VALUES = frozenset("cdnt")


@functools.lru_cache(maxsize=8192)  # as page_keys is: the flow runs from the top every tick, over the same pages
def words(text: str) -> frozenset[str]:
    """The words of three letters or more, a plural or a possessive as its own word."""
    return frozenset(re.sub(r"(?:['’]s|s)$", "", w) for w in _WORD.findall(text.lower()))


@functools.lru_cache(maxsize=8192)
def values(text: str) -> frozenset[tuple[str, str]]:
    return frozenset(k for k in vs.page_keys(text) if k[0] in _VALUES)


class Index(Generic[K]):
    def __init__(self, texts: Mapping[K, str]) -> None:
        self._order = {k: i for i, k in enumerate(texts)}
        self._words = {k: words(t) for k, t in texts.items()}
        self._values = {k: values(t) for k, t in texts.items()}
        self._on: Counter[Hashable] = Counter(x for of in (self._words, self._values) for s in of.values() for x in s)

    def _weight(self, x: Hashable) -> float:
        n = len(self._order)
        if n >= FEW and self._on[x] > COMMON_SHARE * n:
            return 0.0
        return math.log(1 + n / self._on[x])

    def _ranked(self, score: Mapping[K, float], most: int) -> list[K]:
        found = [k for k, s in score.items() if s > 0]
        return sorted(found, key=lambda k: (-round(score[k], 6), self._order[k]))[:most]

    def find(self, text: str, most: int) -> list[K]:
        """The nearest texts, best first: at most ``most`` of each ranking."""
        said, given = words(text), values(text)
        near = {k: sum(self._weight(w) for w in sorted(said & have)) for k, have in self._words.items()}
        full = {k: s + 2 * sum(self._weight(v) for v in sorted(given & self._values[k])) for k, s in near.items()}
        return list(dict.fromkeys([*self._ranked(full, most), *self._ranked(near, most)]))


__all__ = ["Index", "values", "words"]
