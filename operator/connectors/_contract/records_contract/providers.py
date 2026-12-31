"""How a medical chronology names a provider: one copy, for the old route and the firm's workspace.

The old route's grouping (``tasks/stages/group.py``) decides which provider each records file is, and so which
exhibit it goes in: the firm's own alias table first (``providers.aliases`` in its chronology settings: a
system's other names, its locations, its spellings), clinicians stripped to the facility, an all-capitals name
in title case, the firm's status suffix taken off, and a file's provider voted from what its records name (a
listed brand beats a bare clinician, a real name beats a placeholder, the most-voted wins, a tie to the first
seen). The workspace's exhibits (``packs/law_ca/chronology/exhibits.py``) group by the same rules: its first cut
grouped by the provider string as each visit wrote it and made 12 exhibits where the firm's standard gives 7
(2026-12-10).

Stdlib only, by rule (README.md).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# Nurse, therapy and allied credentials are credentials too: "Jane Roe, MSN,
# RN" once read "MSN" as a name and the provider lost both.
CRED = (
    r"M\.?D|D\.?O|D\.?C|P\.?T|N\.?P|PA-?C|LCSW|Au\.?D|R\.?N|M\.?A|D\.?P\.?M|O\.?D|Ph\.?D|"
    r"MSN|BSN|L\.?V\.?N|L\.?P\.?N|C\.?N\.?A|APRN|FNP(?:-C)?|CRNA|DNP|RD|MSW|LMFT|OTR(?:/L)?|DPT"
)
CLINICIAN = re.compile(rf"\s*\([^()]*?\b(?:{CRED})\b[^()]*\)", re.I)
# The name atom takes a star, not a plus: a middle initial otherwise fails the
# whole pattern and every clinician-bearing variant survives as its own provider.
NAME = r"[A-Z][A-Za-z.'-]*(?:\s+[A-Z][A-Za-z.'-]*){0,3}"
CRED_SEG = re.compile(rf"^\s*(?:{CRED})\.?\s*$", re.I)
NAME_CRED = re.compile(rf"^\s*{NAME},?\s*(?:{CRED})\.?\s*$", re.I)
BARE_NAME = re.compile(rf"^\s*{NAME}\s*$")
# A capitalised trailing segment is not automatically a person: a department
# name carrying a facility word stays.
FACILITY_WORD = re.compile(
    r"(?i)\b(department|dept|center|centre|clinic|hospital|medicine|medical|imaging|radiology|lab|laboratory|"
    r"therapy|surgery|surgical|health|orthoped|neurolog|chiropractic|emergency|urgent|care|associates|group|"
    r"institute|services|pharmacy|periop|oncology|cancer)\b"
)
CORP = re.compile(r"(?i)^(inc|llc|l\.l\.c|pc|p\.c|apc|a\.p\.c|corp|ltd|co)\.?$")
#: The label of the files no rule could attribute, when the firm sets none.
UNRESOLVED = "(unattributed - resolve before exhibits)"


class Canon:
    """A provider's name as the exhibits group it, under the firm's own settings: ``aliases`` (each
    ``{match, label}``, a regex and the name it stands for), ``unresolved`` (the label of a file no rule
    attributes) and ``suffix`` (a regex of the status words the firm appends to folder names)."""

    def __init__(self, aliases: Iterable[Any] = (), unresolved: str = "", suffix: str = "") -> None:
        self.aliases = [
            (re.compile(str(a["match"]), re.I), str(a["label"]))
            for a in aliases or []
            if isinstance(a, dict) and a.get("match") and a.get("label")
        ]
        self.unresolved = str(unresolved or UNRESOLVED)
        self.suffix = re.compile(str(suffix or r"(?!x)x"))

    def brand(self, text: str) -> str | None:
        for rx, label in self.aliases:
            if rx.search(text or ""):
                return label
        return None

    def __call__(self, name: str) -> str:
        """Collapse clinician variants, preserve facility identity."""
        raw = (name or "").strip()
        hit = self.brand(raw)
        if hit:
            return hit
        n = CLINICIAN.sub("", raw).strip()
        segs = [s.strip() for s in n.split(",")]
        keep: list[str] = []
        i = 0
        dropped = False  # the segment before was a clinician this collapse removed
        while i < len(segs):
            s = segs[i]
            # A credential trailing a removed clinician goes with them: "Jane A.
            # Roe, M.D., Ph.D." once kept "Ph.D." as the provider's whole label. A
            # credential after a kept segment stays: "..., RD and Aaron T.
            # Young, MD, ..." lost its "MD" when every credential went.
            if CRED_SEG.match(s) and dropped:
                i += 1
                continue
            if NAME_CRED.match(s):
                i, dropped = i + 1, True
                continue
            if BARE_NAME.match(s) and not FACILITY_WORD.search(s) and i + 1 < len(segs) and CRED_SEG.match(segs[i + 1]):
                i, dropped = i + 2, True
                continue
            dropped = False
            # A trailing bare name is a clinician; a trailing credential is not one ("Jane Roe, MSN, RN").
            trailing = len(segs) > 1 and i == len(segs) - 1 and keep and not CRED_SEG.match(s)
            if BARE_NAME.match(s) and not FACILITY_WORD.search(s) and trailing:
                i += 1
                continue
            keep.append(s)
            i += 1
        stripped = ", ".join(x for x in keep if x).strip(" -,")
        # A solo practice IS the clinician's name; if stripping leaves nothing
        # a reader could identify, keep the original.
        if not stripped or CORP.match(stripped) or len(stripped) < 4:
            stripped = CLINICIAN.sub("", raw).strip(" -,")
        hit = self.brand(stripped)
        if hit:
            return hit
        n = self.suffix.sub("", stripped).strip(" -,")
        n = re.sub(r"\s+", " ", n)
        return n.title() if n.isupper() else n


# The composer's own "I could not tell" phrasings. A provider cell reading like
# this is a statement about the chunk, not a name; it must never title an
# exhibit (live 2026-09-16: "Exhibit 18 - Provider not identified in this
# chunk (per client letter)" on a delivered package, from a two-row tie).
PLACEHOLDER = re.compile(r"(?i)not identified|not stated|unknown provider|unattributed|illegible|not legible")


#: The share of a file's named rows a listed brand needs to name the file over
#: an unlisted FACILITY that outvotes it (``lane_name``).
BRAND_FLOOR = 0.25


def facility_stem(label: str) -> str:
    """The facility a variant label names, without what the row said about it.

    WHY (2026-11-06). One hospital's rows came back as name variants: the name
    followed by a lowercase staff descriptor ("... nursing and respiratory care
    staff") and the name followed by a placeholder parenthetical ("... (provider
    not stated in the record)"). Each variant voted alone, so the exhibit was
    titled after whichever descriptor held the most rows. The stem drops a
    placeholder parenthetical and a trailing run of lowercase words, and is
    kept only when what is left still carries a facility word."""
    s = re.sub(r"\s*\(([^()]*)\)", lambda m: "" if PLACEHOLDER.search(m.group(1)) else m.group(0), label).strip()
    words = s.split()
    while words and words[-1][:1].islower():
        words.pop()
    stem = " ".join(words).strip(" -,")
    return stem if stem and FACILITY_WORD.search(stem) else label


def _dominant_facility(named: list[str], branded: list[str], canon: Canon) -> list[str]:
    """The unlisted facility, one entry per row it holds, when it, not the
    brand, is the file.

    WHY (2026-10-29). A 400-page hospital records set carried a few ambulance
    run-sheet rows; the ambulance company is on the firm's brand list and the
    hospital is not, so "a brand beats any unlisted name" titled the hospital's
    exhibit after the ambulance. A brand still beats a bare clinician (the
    reason for the rule: a hospital file's rows mostly name doctors), so only an
    unlisted name carrying a facility word, outvoting the brand while the brand
    holds under ``BRAND_FLOOR`` of the named rows, takes the file. Its variants
    vote together under their ``facility_stem``, and the stem is what is
    returned, so a staff descriptor never titles the exhibit. [] otherwise."""
    if not branded or len(branded) >= BRAND_FLOOR * len(named):
        return []
    votes: dict[str, int] = {}
    for p in named:
        if canon.brand(p):
            continue
        c = canon(p)
        if FACILITY_WORD.search(c):
            stem = facility_stem(c)
            votes[stem] = votes.get(stem, 0) + 1
    if not votes:
        return []
    top = max(votes, key=lambda k: votes[k])  # dict order is first-seen: a tie keeps the earlier
    return [top] * votes[top] if votes[top] > len(branded) else []


def lane_name(provs: list[str], canon: Canon) -> str:
    """The provider a file's INDEX rows name. A facility brand beats a bare
    clinician (unless an unlisted facility dominates the file,
    ``_dominant_facility``), a real name beats a placeholder, the most-voted
    wins, and a tie goes to the row seen FIRST (document order), never to set
    iteration."""
    named = [p for p in provs if not PLACEHOLDER.search(p)] or provs
    branded = [p for p in named if canon.brand(p)]
    pool = _dominant_facility(named, branded, canon) or branded or named
    first = {p: i for i, p in reversed(list(enumerate(pool)))}
    return max(first, key=lambda p: (pool.count(p), -first[p]))


__all__ = [
    "BARE_NAME",
    "BRAND_FLOOR",
    "CLINICIAN",
    "CORP",
    "CRED",
    "CRED_SEG",
    "FACILITY_WORD",
    "NAME",
    "NAME_CRED",
    "PLACEHOLDER",
    "UNRESOLVED",
    "Canon",
    "facility_stem",
    "lane_name",
]
