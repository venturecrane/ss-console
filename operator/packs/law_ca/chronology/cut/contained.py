"""Whether the kept prints of a visit hold everything another print of it says. $0.

A copy of the old route's containment test (``tasks.medchron.update.contained`` with the value readers of
``tasks.medchron.update.values`` it uses), unchanged. A print is held when, read with its print and export
stamps aside (``stamps``):

* every date and every clinical value it states is in the kept prints;
* EVERY token of it, each word and each number in one spelling, counted with its repeats, is in their
  tokens: no word may be missing;
* WORD ORDER: every run of RUN consecutive tokens of it (across line breaks, never across a stamp) is a
  run of RUN consecutive tokens of the kept prints. A print with no such run is never held.

When in doubt a print is kept: one judged held is never read.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from packs.law_ca.chronology.cut.stamps import stamp_lines, strip_stamps

RUN = 4
_TOKEN = re.compile(r"[a-z]+|\d+(?:[.,/:]\d+)*")
_DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})(?![\d/])")
#: An exhibit citation a written chronology carries: pages are not values.
CITE = re.compile(r"\(Exhibit (\d+)\s*(?:-\s*p\.\s*([0-9,\s\-]+?))?\s*(?:,\s*machine transcription)?\)")
_UNIT = r"mg/dl|mmol/l|g/dl|meq/l|u/l|mg|mcg|ug|meq|ml|cc|units?|iu|mmhg|bpm|kg|lbs?|cm|mm|%|°\s?[fc]"
_WITH_UNIT = re.compile(rf"(?<![\d.])(\d+(?:\.\d+)?)\s*({_UNIT})(?![a-z])", re.I)
_BP = re.compile(r"(?<![\d/])(\d{3})\s*/\s*(\d{2,3})(?![\d/])")
_BP_NAMED = re.compile(r"\b(?:bp|blood pressure)\b\D{0,12}?(\d{2,3})\s*/\s*(\d{2,3})(?![\d/])", re.I)
_NAMED = re.compile(
    r"\b(pulse|heart rate|hr|temp(?:erature)?|resp(?:iratory rate|irations)?|rr|spo2|o2 sat(?:uration)?|"
    r"weight|wt|height|bmi|glucose|a1c|hgb|hemoglobin|wbc|platelets?|creatinine|inr|pain)\b"
    r"[^\d\n]{0,15}?(\d+(?:\.\d+)?)",
    re.I,
)


def norm_number(tok: str) -> str:
    """One spelling of a number: 209.0 = 209, 97.10 = 97.1, 02 = 2, 02/03/25 = 2/3/2025."""
    if re.fullmatch(r"\d+\.\d+", tok):
        whole, frac = tok.split(".")
        frac = frac.rstrip("0")
        return str(int(whole)) + ("." + frac if frac else "")
    parts = re.split(r"([/:,.])", tok)
    nums, seps = parts[0::2], parts[1::2]
    if not all(p.isdigit() for p in nums):
        return tok
    vals = [str(int(p)) for p in nums]
    if len(vals) == 3 and seps == ["/", "/"] and len(nums[2]) == 2:
        vals[2] = str(2000 + int(nums[2]))  # m/d/yy -> m/d/yyyy
    return "".join(v + (seps[i] if i < len(seps) else "") for i, v in enumerate(vals))


def clinical_values(text: str | None) -> set[str]:
    """The labs, vitals and doses `text` states, one spelling each."""
    t = CITE.sub("", text or "")
    out = {f"{norm_number(n)} {u.lower().replace(' ', '')}" for n, u in _WITH_UNIT.findall(t)}
    out |= {f"bp {a}/{b}" for a, b in _BP.findall(t) + _BP_NAMED.findall(t)}
    out |= {f"{k.lower()[:4]} {norm_number(n)}" for k, n in _NAMED.findall(t)}
    return out


def dates_of(text: str) -> frozenset[str]:
    out = set()
    for m, d, y in _DATE.findall(text):
        out.add(f"{int(m)}/{int(d)}/{(2000 + int(y)) if len(y) == 2 else int(y)}")
    return frozenset(out)


def _tok(t: str) -> str:
    return t if t[0].isalpha() else "#" + norm_number(t)


def stream_of(text: str) -> tuple[str | None, ...]:
    """The page's tokens in order, with None where a stripped stamp line was."""
    out: list[str | None] = []
    for ln, stamp in stamp_lines(text):
        if stamp:
            out.append(None)
        else:
            out.extend(_tok(t) for t in _TOKEN.findall(CITE.sub(" ", ln).lower()))
    while out and out[0] is None:  # a header or footer stamp is the page break itself, not inside the text
        out.pop(0)
    while out and out[-1] is None:
        out.pop()
    return tuple(out)


def runs_of(stream: tuple[str | None, ...]) -> list[tuple[str | None, ...]]:
    """Every run of RUN consecutive tokens that crosses no stamp."""
    return [r for i in range(len(stream) - RUN + 1) if None not in (r := stream[i : i + RUN])]


@dataclass(frozen=True)
class Facts:
    doc: int
    dates: frozenset[str]
    values: frozenset[str]
    bag: tuple[tuple[str, int], ...]
    stream: tuple[str | None, ...] = ()


def facts(doc: int, text: str) -> Facts:
    """What a print says, its stamps aside."""
    body = strip_stamps(text)
    stream = stream_of(text)
    return Facts(
        doc,
        dates_of(body),
        frozenset(clinical_values(body)),
        tuple(sorted(Counter(t for t in stream if t is not None).items())),
        stream,
    )


def runs_absent(me: Facts, window: list[Facts]) -> int:
    """How many of `me`'s runs of RUN tokens the window's stream never says."""
    have = set(runs_of(tuple(t for w in window for t in w.stream)))
    return sum(1 for r in runs_of(me.stream) if r not in have)


def absent(me: Facts, window: list[Facts]) -> int:
    """How many of `me`'s dates, clinical values and tokens (with repeats) the window lacks."""
    dates = frozenset().union(*(w.dates for w in window)) if window else frozenset()
    found = frozenset().union(*(w.values for w in window)) if window else frozenset()
    have: Counter[str] = Counter()
    for w in window:
        have.update(dict(w.bag))
    return len(me.dates - dates) + len(me.values - found) + sum((Counter(dict(me.bag)) - have).values())


def holds(me: Facts, window: list[Facts]) -> bool:
    """Whether the window holds everything `me` says: nothing absent, and every run of its words in order."""
    if not (window and me.bag and runs_of(me.stream)):
        return False
    return absent(me, window) == 0 and runs_absent(me, window) == 0
