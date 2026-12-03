"""Lists stated once item by item: the collapse's third tier (S2).

WHY (2026-12-02, chron-visit-once-2). A medication list or vitals row read
in two windows differs by one item as often as not (one window wrote the
whole list, the other stopped early), so the two sentences differ in numbers
and the sentence tiers keep both whole. Here a list is parsed into items, and
two lists of one block share their common leading items:

    Home medications: metoprolol 25 mg, lisinopril 10 mg, atorvastatin 40 mg. (Ex 1)
    Home medications: metoprolol 25 mg, lisinopril 10 mg. (Ex 2)
  becomes
    Home medications: metoprolol 25 mg, lisinopril 10 mg. (Ex 1) (Ex 2)
    Home medications: atorvastatin 40 mg. (Ex 1)

The parse (`parse`) reads `label: value` rows and comma or semicolon lists
with no head word. It is UNSURE (the sentence stays whole) when the sentence
has except, but, other than or however; when an item names a head word or a
negation (a second head: "Denies fever, reports cough"); when an item is over
three content words or holds a verb or a preposition ("cough productive of
yellow sputum"); when an item has no word of its own (it starts with a digit,
or is only dose, route and frequency words: "1 tablet", "twice daily"); or
when the list joins by "or". Fails toward whole.

The split (`split`) needs the two sentences' cited pages to overlap or the
two to sit in one matched block (`merge_block`); two lists from different
pages stay whole unless they are equal item for item. A shared item with a
dose, vital or lab needs the same as a sentence would (`restates_tier`, per
item). Negated lists are never split.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import merge_falsify as mf, merge_words as W

UNSURE = re.compile(r"\b(?:except|but|other than|however)\b", re.I)
LABEL = re.compile(r"^([A-Za-z][A-Za-z0-9 /&()'-]{0,40}?):\s+(\S.*)$")
HEAD_WORDS = frozenset(
    "denies deny denied denying reports reported endorses endorsed complains states stated notes noted "
    "positive negative no not never without".split()
)
PREPS = frozenset(
    "of in on at to for with by from after before over under into within during per via since through about "
    "upon onto toward towards".split()
)
VERBS = frozenset(
    "is was were are be been has had have does did shows showed reveals revealed takes taking take prescribed "
    "recommended continue continued start started stop stopped given administered seen".split()
)
DOSE = frozenset(
    (
        "mg mcg g gm ml cc l tablet tablets tab tabs capsule capsules cap caps daily twice once three four times "
        "bid tid qid qd qod qhs qam qpm prn po iv im sq sc subq sl nightly weekly hourly every day days hours "
        "as needed by mouth oral topical dose doses unit units puff puffs drop drops q4h q6h q8h q12h q24h"
    ).split()
)


@dataclass(frozen=True)
class Parsed:
    head_text: str
    head: str
    items: tuple[str, ...]
    keys: tuple[str, ...]


def _key(s: str) -> str:
    return W.canon(mf.norm_text(s))[0]


def _item_ok(item: str) -> bool:
    toks = mf.WORD.findall(item.lower())
    if not toks or item[:1].isdigit() or all(t in DOSE or t.isdigit() for t in toks):
        return False
    if any(t in HEAD_WORDS or t in PREPS or t in VERBS for t in toks):
        return False
    if any(len(t) >= 5 and t.endswith("ed") for t in toks):
        return False
    return len([t for t in toks if t not in mf.FUNCTION_WORDS]) <= 3


def parse(prose: str) -> Parsed | None:
    """The list `prose` states, or None (not a list, or UNSURE)."""
    p = prose.strip().rstrip(".").strip()
    if UNSURE.search(p) or W.negation_counts(mf.norm_text(p)):
        return None
    m = LABEL.match(p)
    head_text, body = (m.group(1).strip() + ":", m.group(2)) if m else ("", p)
    if m and any(t in HEAD_WORDS for t in mf.WORD.findall(m.group(1).lower())):
        return None
    sep = ";" if ";" in body else ","
    items = [x.strip() for x in body.split(sep)]
    if len(items) < (1 if head_text else 2) or any(re.search(r"\b(?:or|nor)\b", x, re.I) for x in items):
        return None
    items[-1] = re.sub(r"^and\s+", "", items[-1], flags=re.I)
    if not all(_item_ok(x) for x in items):
        return None
    return Parsed(head_text, _key(head_text), tuple(items), tuple(_key(x) for x in items))


def _text(head_text: str, items: tuple[str, ...]) -> str:
    body = ", ".join(items)
    if not head_text:
        body = body[:1].upper() + body[1:]
    return f"{head_text} {body}.".strip()


def shares(pb: Parsed, pa: Parsed, same_source: bool, block: bool) -> int:
    """How many leading items `b`'s list and `a`'s state alike (0: none, or a
    shared item with a dose, vital or lab and no copy or block)."""
    if pb.head != pa.head:
        return 0
    n = 0
    for (ib, kb), (ia, ka) in zip(zip(pb.items, pb.keys), zip(pa.items, pa.keys)):
        if kb != ka:
            break
        t = mf.restates_tier(ib, ia, same_source, across=True, block=block)
        if t not in ("equal", mf.TIER_TWO):
            break
        n += 1
    return n


def split(pb: Parsed, pa: Parsed, n: int, b_cites: list[str], a_cites: list[str]) -> tuple[str, str]:
    """(a's text, b's text) after the split: the `n` shared items carry both
    citations, each remainder keeps its own; "" when nothing remains of b."""
    both = " ".join(dict.fromkeys(a_cites + b_cites))
    a_text = f"{_text(pa.head_text, pa.items[:n])} {both}"
    if pa.items[n:]:
        a_text += f" {_text(pa.head_text, pa.items[n:])} {' '.join(a_cites)}"
    b_text = f"{_text(pb.head_text, pb.items[n:])} {' '.join(b_cites)}" if pb.items[n:] else ""
    return a_text, b_text
