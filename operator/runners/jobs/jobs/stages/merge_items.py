"""Lists, read as lists: the collapse drops a list only onto an identical
list, and never a sentence onto a list (`merge_collapse._list_safe`).

WHY (2026-12-02, chron-visit-once-2). A list differs from a longer one by an
item, and a sentence contained in a list ("Lumbar strain." in "Lumbar strain,
cervical strain, concussion.") would cite its page for the other items. A
split of two lists into shared and remaining items was built and REMOVED the
same day (second review): it detached a dose from its drug ("Norco 5/325,
one tab q6h") and a side from its finding ("fracture, left distal radius").

The parse (`parse`) reads `label: value` rows and comma or semicolon lists
with no head word. It is UNSURE (the sentence stays whole) when the sentence
has except, but, other than or however; when an item names a head word or a
negation (a second head: "Denies fever, reports cough"); when an item is over
three content words or holds a verb or a preposition ("cough productive of
yellow sputum"); when an item has no word of its own (it starts with a digit,
or is only dose, route and frequency words: "1 tablet", "twice daily"); or
when the list joins by "or". Fails toward whole: an UNSURE list is one
sentence, under the sentence tiers.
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
