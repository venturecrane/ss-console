"""One provider under several names in one matter, merged by rules code checks against the pages, never by
likeness alone, and with no list of names kept by hand.

The rehearsal of 2026-12-10 split providers by name variant: one system under two names, one provider under
location, capitals and spelling variants. The firm's alias table named one of three, and a table kept by hand
grows on every matter (the Captain, 2026-12-10: no hand-added aliases; the merge must work on providers no list
has seen). Two provider names of one matter are merged when:

* ``same_name``: they differ only in capitals and punctuation; or they are the same once a location or site
  suffix (after " - ", " at " or "("), a "dba" (either side), "of"/"the" and a company suffix (Inc, LLC,
  PC...) are taken off, AND that name is printed on the pages of both providers' files.
* ``same_evidence``: the names are related (one's words all in the other's; or they share a distinctive word,
  a system's name, not a word like "clinic" or "medical"; or their words match but for a letter or two dropped
  or swapped in one word), AND the pages of both providers' files print the same phone number, the same street
  address or the same treating physician. A sub-brand of a system, a location written without a separator and a
  misspelling merge this way, each on evidence read from the pages. Initials against the name spelled out are
  related too ("ANC - Mesa" and "Arizona Neurology Center"), and one name printed in full on the other's pages
  is evidence of its own.

A phone number printed on a third provider's pages too is a system line and joins nothing. Names merely alike,
with nothing printed in common, stay apart. Every merge is recorded with its rule and the
evidence it rests on.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

from records_contract import providers as PR

_SITE = re.compile(r"\s+(?:-|–|at)\s+.*$|\s*\(.*$", re.I)
_DROP = {"of", "the", "inc", "llc", "pc", "apc", "corp", "ltd", "co", "pllc", "lp", "pa", "and"}
_PHONE = re.compile(r"\(?\b(\d{3})\)?[\s.-]*(\d{3})[\s.-]*(\d{4})\b")
_STREET = re.compile(
    r"\b(\d{2,6})\s+((?:[NSEW]\.?\s+)?[A-Za-z][A-Za-z.']*(?:\s+[A-Za-z][A-Za-z.']*){0,3})\s+"
    r"(st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|way|ln|lane|pkwy|parkway|ct|court|pl|place|hwy|highway)\b\.?",
    re.I,
)
_CRED = r"M\.?D\.?|D\.?O\.?|D\.?C\.?|PA-?C|N\.?P\.?|DPT|P\.?T\.?|FNP(?:-C)?|APRN"
_DOCTOR = re.compile(
    rf"\bDr\.?\s+([A-Z][a-z]+(?:\s+[A-Z]\.?)?\s+[A-Z][a-z]+)|\b([A-Z][a-z]+(?:\s+[A-Z]\.?)?\s+[A-Z][a-z]+),?\s+(?:{_CRED})\b"
)
#: The most letters one word may differ by, dropped, added, changed or two swapped, for ``same_evidence``.
SPELLING = 2


def _words(text: str) -> tuple[str, ...]:
    return tuple(w for w in re.findall(r"[a-z0-9]+", text.casefold()) if w not in _DROP)


def keys(name: str) -> set[tuple[str, ...]]:
    """The names a provider name stands for, each as its words with the site suffix and the filler taken off:
    both sides of a "dba"."""
    out: set[tuple[str, ...]] = set()
    for part in re.split(r"\bd/?b/?a\b\.?", name, flags=re.I):
        got = _words(_SITE.sub("", part.strip())) or _words(part)
        if got:
            out.add(got)
    return out


def contacts(text: str) -> set[str]:
    """The phone numbers, street addresses and treating physicians printed in ``text``, each in one spelling."""
    found = {f"phone:{a}{b}{c}" for a, b, c in _PHONE.findall(text)}
    for num, street, kind in _STREET.findall(text):
        found.add(f"address:{num} {' '.join(_words(street))} {kind.casefold()[:2]}")
    for a, b in _DOCTOR.findall(text):
        name = [w for w in _words(a or b) if len(w) > 1]
        if len(name) >= 2:
            found.add(f"physician:{name[0]} {name[-1]}")
    return found


def _edits(a: str, b: str) -> int:
    """Letters dropped, added or changed, a swap of two neighbours counting one (optimal string alignment)."""
    d = [[i + j if i * j == 0 else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def _spelled_alike(x: tuple[str, ...], y: tuple[str, ...]) -> bool:
    """The same words but for one, which differs by at most SPELLING letters and is at least five long."""
    if len(x) != len(y):
        return False
    off = [(a, b) for a, b in zip(x, y, strict=True) if a != b]
    return len(off) == 1 and min(map(len, off[0])) >= 5 and _edits(*off[0]) <= SPELLING


def _distinctive(words: tuple[str, ...]) -> set[str]:
    return {w for w in words if len(w) >= 4 and not w.isdigit() and not PR.FACILITY_WORD.search(w)}


def _initials_of(x: tuple[str, ...], y: tuple[str, ...]) -> bool:
    """One of ``x``'s words is the initials of ``y``'s words ("ANC Mesa" and "Arizona Neurology Center")."""
    full = [w for w in y if not w.isdigit()]
    return len(full) >= 2 and "".join(w[0] for w in full) in {w for w in x if w.isalpha() and 2 <= len(w) <= 6}


def related(a: str, b: str) -> bool:
    """Whether two names may be one provider, to be decided by what their pages print (never alone)."""
    for x in keys(a):
        for y in keys(b):
            if set(x) <= set(y) or set(y) <= set(x) or _distinctive(x) & _distinctive(y) or _spelled_alike(x, y):
                return True
            if _initials_of(x, y) or _initials_of(y, x):
                return True
    return False


class _Merger:
    """The names of one matter being merged: who each joins (``root``), what each prints, and the merges made."""

    def __init__(self, order: list[str], files_of: dict[str, list[str]], text_of: Callable[[str], str] | None) -> None:
        self.order, self.files_of, self.text_of = order, files_of, text_of
        self.parent = {n: n for n in order}
        self.found: list[dict[str, Any]] = []
        self.texts: dict[str, str] = {}  # each name's files' printed words, read once
        self.found_on: dict[str, set[str]] = {}

    def root(self, n: str) -> str:
        while self.parent[n] != n:
            n = self.parent[n]
        return n

    def join(self, a: str, b: str, rule: str, evidence: str) -> None:
        ra, rb = self.root(a), self.root(b)
        if ra != rb:
            self.parent[rb] = ra
            self.found.append({"names": [a, b], "rule": rule, "evidence": evidence})

    def text(self, n: str) -> str:
        if n not in self.texts:
            read = self.text_of
            got = "\n".join(read(f) or "" for f in self.files_of.get(n, [])) if read else ""
            self.texts[n] = " ".join(_words(got))
        return self.texts[n]

    def named_on(self, name: str, other: str) -> bool:
        """``name`` (its words in order) printed on the pages of ``other``'s files."""
        want = " ".join(_words(name))  # the whole name, its site too: a site suffix taken off proves nothing
        return len(want) >= 6 and f" {want} " in f" {self.text(other)} "

    def printed(self, n: str) -> set[str]:
        if n not in self.found_on:
            read = self.text_of
            self.found_on[n] = (
                set().union(*(contacts(read(f) or "") for f in self.files_of.get(n, []))) if read else set()
            )
        return self.found_on[n]

    def pair(self, a: str, b: str) -> bool:
        """Join ``a`` and ``b`` when a rule allows; whether they were joined."""
        if _words(a) == _words(b):
            self.join(a, b, "same_name", " ".join(_words(a)))
            return True
        same = [k for k in sorted(keys(a) & keys(b))
                if f" {' '.join(k)} " in f" {self.text(a)} " and f" {' '.join(k)} " in f" {self.text(b)} "]  # fmt: skip
        if same:
            self.join(a, b, "same_name", " ".join(same[0]) + " (printed on both)")
            return True
        shared = sorted(self.printed(a) & self.printed(b)) if related(a, b) else []
        # A phone printed on a third provider's pages is a system line (a health system's main number on a
        # hospital's and a pediatric clinic's pages, 2026-12-10): it joins nothing. A provider already joined
        # to either side is not a third provider. An address or a physician still joins.
        others = [n for n in self.order if self.root(n) not in (self.root(a), self.root(b))]
        shared = [x for x in shared if not x.startswith("phone:") or not any(x in self.printed(n) for n in others)]
        if shared:
            self.join(a, b, "same_evidence", shared[0])
            return True
        if related(a, b) and (self.named_on(b, a) or self.named_on(a, b)):
            # One name printed in full on the other's pages: initials and the name spelled out, a sub-brand
            # and its system's name on its own letterhead.
            self.join(a, b, "same_evidence", f"name:{' '.join(_words(b if self.named_on(b, a) else a))}")
            return True
        return False


def merges(
    names: Iterable[str], files_of: dict[str, list[str]], text_of: Callable[[str], str] | None = None
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Each name to the name it merges into (itself when it stays), and the merges with their rule and evidence.

    ``files_of``: each name's files; ``text_of``: a file's printed text (its pages' text layers), read only for
    a pair the names relate. The name kept for a merged provider is the one with the most files, then the first
    given."""
    order = list(dict.fromkeys(names))
    m = _Merger(order, files_of, text_of)
    # Until nothing more joins: a pair refused on a phone its own group's other members print is retried once
    # those members are joined to one side (201143, 2026-12-10).
    joined = True
    while joined:
        joined = False
        for i, a in enumerate(order):
            for b in order[i + 1 :]:
                if m.root(a) != m.root(b) and m.pair(a, b):
                    joined = True
    groups: dict[str, list[str]] = {}
    for n in order:
        groups.setdefault(m.root(n), []).append(n)
    into: dict[str, str] = {}
    for members in groups.values():
        keep = max(members, key=lambda n: (len(files_of.get(n, [])), -order.index(n)))
        into |= {n: keep for n in members}
    for merged in m.found:
        merged["into"] = into[merged["names"][0]]
    return into, m.found


__all__ = ["SPELLING", "contacts", "keys", "merges", "related"]
