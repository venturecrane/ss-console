"""A propounded discovery set read from its Word file by code: its kind, its labelled requests, its declaration.

The made count is read from the file itself, never from a drafter's own count. A set of special interrogatories
or requests for admission with more than 35 requests carries a declaration for additional discovery (Code Civ.
Proc. sections 2030.050 and 2033.050); whether it is there, and the counts it states, are read here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


SROGS, RFAS, RFPS = "special_interrogatories", "requests_for_admission", "requests_for_production"


# -- the sets made ---------------------------------------------------------------------------------------

_LABEL_WORDS = {
    SROGS: r"(?:SPECIAL\s+)?INTERROGATOR(?:Y|IES)",
    RFAS: r"REQUESTS?\s+FOR\s+ADMISSIONS?",
    RFPS: (
        r"REQUESTS?\s+FOR\s+(?:THE\s+)?PRODUCTION(?:\s+OF\s+DOCUMENTS)?|DEMANDS?\s+FOR\s+(?:INSPECTION|PRODUCTION)"
        r"|CATEGORY"
    ),
}
#: A request's label paragraph: its words, its number, then nothing or a mark before its text. A sentence
#: that only begins with them ("Special Interrogatory No. 41 asked the date") is not a label.
_LABELS = {
    k: re.compile(rf"^\W*(?:{w})\s+NO\.?\s*(\d+)\s*(?:[:.)\-–]\s*(.*)|$)", re.I) for k, w in _LABEL_WORDS.items()
}
_DECLARATION = re.compile(r"^\W*DECLARATION\b.*(?:ADDITIONAL\s+DISCOVERY|20(?:30|33)\.050)", re.I)
#: A count a declaration states: "40 specially prepared interrogatories", "forty (40) interrogatories",
#: "a total of 45 requests for admission". Never a section number (2030.050).
_STATED = re.compile(r"(?<![\d.])(\d{1,4})\)?\s+(?:[a-z-]+\s+){0,3}?(?:interrogator|requests?\b|admissions?\b)", re.I)


@dataclass(frozen=True)
class Made:
    """One made set as code reads it from its Word file.

    ``labels`` is every request label's number in the order the file has them, repeats included: the set's
    count is how many there are, never how many distinct numbers (a set numbered 1 to 30 and again 1 to 10
    is 40 requests, review 1, 2026-12-07). ``stated``: the counts its declaration states.
    """

    kind: str
    requests: dict[int, str]  # number -> the request's text (the first of a repeated number)
    declared: bool
    labels: tuple[int, ...] = ()
    stated: tuple[int, ...] = ()

    @property
    def count(self) -> int:
        return len(self.labels)

    @property
    def in_order(self) -> bool:
        """Numbered one after another with no gap or repeat (a later set may start past 1)."""
        return list(self.labels) == list(range(self.labels[0], self.labels[0] + len(self.labels)))

    @property
    def running(self) -> int:
        """The requests of this kind served so far: a later set numbered on from the earlier counts them all."""
        return self.labels[-1] if self.labels and self.in_order else self.count


def _read_labels(paras: list[str], label: re.Pattern[str]) -> tuple[list[int], dict[int, str]]:
    numbers: list[int] = []
    requests: dict[int, str] = {}
    for i, p in enumerate(paras):
        m = label.match(p.strip())
        if m is None:
            continue
        text = (m.group(2) or "").strip()
        if not text:  # the label stands alone: its text is the next paragraph that is not a label
            text = next((q.strip() for q in paras[i + 1 :] if q.strip()), "")
            text = "" if any(lb.match(text) for lb in _LABELS.values()) else text
        numbers.append(int(m.group(1)))
        requests.setdefault(int(m.group(1)), text)
    return numbers, requests


def _declaration(paras: list[str]) -> tuple[bool, tuple[int, ...]]:
    """Whether the file carries a declaration for additional discovery, and every count it states."""
    at = next((i for i, p in enumerate(paras) if _DECLARATION.match(p.strip())), None)
    if at is None:
        return False, ()
    return True, tuple(int(m.group(1)) for p in paras[at + 1 :] for m in _STATED.finditer(p))


def made(paras: list[str]) -> Made | None:
    """The set a Word file holds (the kind with the most labelled requests), or None when it holds none."""
    best: tuple[str, list[int], dict[int, str]] | None = None
    for kind, label in _LABELS.items():
        numbers, requests = _read_labels(paras, label)
        if numbers and (best is None or len(numbers) > len(best[1])):
            best = (kind, numbers, requests)
    if best is None:
        return None
    declared, stated = _declaration(paras)
    return Made(best[0], best[2], declared, tuple(best[1]), stated)
