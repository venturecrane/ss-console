"""The ledger the chart is poured from: every checked pleading in filed order,
one party per true name per role, and each party's counsel now.

* **One party per true name.** Two spellings are one party only by the caption
  reader's rules (``caption_rules.same_name`` or ``is_misspelling``); the merge
  is recorded for SMD. Anything else stays two rows.
* **Doe amendments.** An amendment naming a true name for a fictitious one
  ("Roe Corp" as "Doe 1") links the two (:func:`alias`): the true name is a
  party "named by Doe amendment", and a paper naming the fictitious one is
  read as naming the true one. The Doe range a complaint sues ("Does 1 to 20")
  is never a party of its own.
* **Counsel is the newest dated paper only** (:func:`counsel_now`): no history
  is kept. An undated paper (a substitution with no date on its page) is not
  usable and is recorded for SMD. Two papers of the same date that disagree
  settle nothing: the party's counsel is not found, and SMD is told why.

Every value here came through ``check.py``: nothing a model said is in the
ledger unless its cited page carries it.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from ..caption_rules import is_misspelling, same_name, tokens
from .check import CROSS, DOE_AMENDMENT, FICTITIOUS, Checked, Counsel, Pleading

PLAINTIFF, DEFENDANT = "Plaintiff", "Defendant"
CROSS_COMPLAINANT, CROSS_DEFENDANT = "Cross-Complainant", "Cross-Defendant"
#: The order the parties table lists roles in.
ROLES = (PLAINTIFF, DEFENDANT, CROSS_COMPLAINANT, CROSS_DEFENDANT)
#: When two papers of the same date name counsel, the later kind of paper wins.
PAPER_RANK = {"substitution": 5, "notice_of_appearance": 4, "answer": 3, "pleading": 2, "proof_of_service": 1}
NAMED_BY_DOE = "named by Doe amendment"


@dataclass
class Party:
    name: str
    role: str
    #: How the party came into the case, "" for a named party.
    how: str = ""
    firm: str | None = None
    attorney: str | None = None


@dataclass
class Ledger:
    pleadings: list[Pleading]
    parties: list[Party]
    #: What the chart could not find, each once, in closed words: the list under the tables.
    missing: list[str] = field(default_factory=list)
    #: SMD's notes: merges, refusals, unusable papers. Never the firm's.
    notes: list[str] = field(default_factory=list)


def fictitious(name: str) -> bool:
    return bool(FICTITIOUS.match(name))


def _key(name: str) -> str:
    return " ".join(tokens(name))


def alias(pleadings: list[Pleading]) -> dict[str, str]:
    """Each fictitious name a Doe amendment gave a true name to: its true name."""
    return {_key(p.doe[0]): p.doe[1] for p in pleadings if p.kind == DOE_AMENDMENT and p.doe}


class _Names:
    """The ledger's true names: a new spelling joins one only by the caption rules."""

    def __init__(self, aliases: dict[str, str], notes: list[str]) -> None:
        self.aliases, self.notes = aliases, notes
        self.names: list[str] = []

    def find(self, name: str) -> str | None:
        name = self.aliases.get(_key(name), name)
        for have in self.names:
            if same_name(have, name):
                return have
            if is_misspelling(have, name) or is_misspelling(name, have):
                self.notes.append(f'"{name}" read as "{have}" (the caption close-name rule)')
                return have
        return None

    def add(self, name: str) -> str:
        found = self.find(name)
        if found is not None:
            return found
        name = self.aliases.get(_key(name), name)
        self.names.append(name)
        return name


def _roles(p: Pleading) -> tuple[str, str]:
    if p.family == CROSS:
        return CROSS_COMPLAINANT, CROSS_DEFENDANT
    return PLAINTIFF, DEFENDANT


def necessary(p: Pleading, aliases: dict[str, str]) -> list[str]:
    """The named parties a pleading is against: a Doe range dropped, a
    fictitious name a Doe amendment named replaced by its true name."""
    out: list[str] = []
    for name in p.against:
        true = aliases.get(_key(name))
        if true is None and fictitious(name):
            continue
        out.append(true or name)
    return out


def _parties(pleadings: list[Pleading], names: _Names) -> list[Party]:
    rows: dict[tuple[str, str], Party] = {}
    aliases = names.aliases
    for p in pleadings:
        by, against = _roles(p)
        if p.kind == DOE_AMENDMENT:
            if p.doe:
                true = names.add(p.doe[1])
                rows.setdefault((true, against), Party(true, against, f"{NAMED_BY_DOE} ({p.doe[0]})"))
            continue
        for name in p.filed_by:
            if not fictitious(name):
                n = names.add(name)
                rows.setdefault((n, by), Party(n, by))
        for name in necessary(p, aliases):
            n = names.add(name)
            rows.setdefault((n, against), Party(n, against))
    return sorted(rows.values(), key=lambda r: (ROLES.index(r.role), names.names.index(r.name)))


def counsel_now(rows: list[Counsel]) -> tuple[Counsel | None, str]:
    """(the counsel the newest dated paper names, or None; SMD's reason when none settles)."""
    dated = [c for c in rows if c.date is not None and (c.firm or c.attorney)]
    if not dated:
        return None, ""
    newest = max(c.date for c in dated if c.date)
    top = [c for c in dated if c.date == newest]
    best = max(PAPER_RANK.get(c.paper, 0) for c in top)
    top = [c for c in top if PAPER_RANK.get(c.paper, 0) == best]
    if len({(_key(c.firm or ""), _key(c.attorney or "")) for c in top}) > 1:
        return None, f"two papers dated {newest.isoformat()} name different counsel"
    return top[0], ""


def _counsel(parties: list[Party], counsel: list[Counsel], names: _Names, notes: list[str]) -> None:
    by_party: dict[str, list[Counsel]] = {}
    for c in counsel:
        who = names.find(c.party)
        if who is None:
            notes.append(f"counsel paper (doc {c.doc}) names {c.party!r}, who is no party of a pleading: not used")
            continue
        if c.date is None:
            notes.append(f"undated {c.paper.replace('_', ' ')} for {who} (doc {c.doc}): not usable")
            continue
        by_party.setdefault(who, []).append(c)
    for party in parties:
        now, why = counsel_now(by_party.get(party.name, []))
        if why:
            notes.append(f"counsel for {party.name}: {why}")
        if now is not None:
            party.firm, party.attorney = now.firm, now.attorney


def _missing(pleadings: list[Pleading], parties: list[Party]) -> list[str]:
    out: list[str] = []
    for p in pleadings:
        if p.filed is None:
            out.append(f"{p.title}: filed date")
        if not p.filed_by:
            out.append(f"{p.title}: filed by")
        if p.kind == DOE_AMENDMENT:
            if p.doe is None:
                out.append(f"{p.title}: the party it names")
            continue
        if not p.against:
            out.append(f"{p.title}: against whom")
        if p.causes is None:
            out.append(f"{p.title}: causes of action")
    for party in parties:
        if party.firm is None:
            out.append(f"{party.name}: counsel firm")
        if party.attorney is None:
            out.append(f"{party.name}: attorney")
    return list(dict.fromkeys(out))


def build(checked: Checked) -> Ledger:
    """The chart's ledger from what stood on its cited pages."""
    notes = [f"not printed: {what} ({why})" for what, why in checked.dropped] + list(checked.merged)
    names = _Names(alias(checked.pleadings), notes)
    parties = _parties(checked.pleadings, names)
    _counsel(parties, checked.counsel, names, notes)
    return Ledger(checked.pleadings, parties, _missing(checked.pleadings, parties), notes)


def us_date(d: dt.date | None) -> str | None:
    """A date as the firm's chart writes one: 3/4/2025."""
    return f"{d.month}/{d.day}/{d.year}" if d else None


__all__ = [
    "CROSS_COMPLAINANT",
    "CROSS_DEFENDANT",
    "DEFENDANT",
    "NAMED_BY_DOE",
    "PLAINTIFF",
    "ROLES",
    "Ledger",
    "Party",
    "alias",
    "build",
    "counsel_now",
    "fictitious",
    "necessary",
    "us_date",
]
