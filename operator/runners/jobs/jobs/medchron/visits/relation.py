"""Each visit's relation to the accident in the request: TREATMENT or HISTORY. $0, no model.

A personal-injury firm loses most when injury care lands in "history", so
every doubt goes to TREATMENT. Code decides, rule by rule, in this order:

R1  A kept page prints the incident date on a loss, injury or accident line
    (``labels.LOSS_LINE``): TREATMENT. First, so a visit dated wrongly never
    becomes history.
R3  The claim's regions are the body regions its injury words name
    (``regions.REGIONS`` over ``job.injuries``, often empty) plus those the
    diagnosis lines of the R1 visits affirm. A claim with no region from
    either is not split at all: every visit is TREATMENT, counted "no claim
    regions" (a refusal, not a failure).
R4  TREATMENT when a reason line of the visit (``regions.reason_lines``)
    affirms a claim region (a negated mention, "denies neck pain", is none:
    ``affirm``) or is about a known sequela (``regions.sequela_hits``); or the
    visit is within WITHIN_DAYS days after the incident; or it is at the same
    named facility as an R1 visit or a region-matched visit within the firm's
    ``treatment_gap_days`` (only those visits seed this rule; it is not
    transitive; a visit with no facility never matches).
R5  HISTORY only when no R4 holds and a reason line names a reason on the
    closed unrelated list (``regions.UNRELATED``). A visit before the
    incident follows R4 and R5 too, unless the firm itemizes all pre-incident
    history (``pre_incident_history: itemize_all``): then it is TREATMENT.
R6  Anything else is TREATMENT, counted "undecided".

``runs/<unit>/relation.json`` records, per visit, its date, facility key,
relation, rule and the evidence line (file, page, line); its ``key`` hashes
the claim's injuries, the incident date, ``treatment_gap_days``,
``pre_incident_history`` and the tables' version, so a change to any of them
re-decides. A HISTORY visit is written by code as a short entry
(``short_entry``) and is never sent to the writer (``packets.build``).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date as _date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import labels as L, regions as RG, signals as S

if TYPE_CHECKING:
    from .cut import Cut, Visit

TREATMENT, HISTORY = "treatment", "history"
R1, NO_REGIONS, ITEMIZED = "R1 incident date", "no claim regions", "pre-incident itemized"
R4_REGION, R4_SEQUELA, R4_DAYS, R4_FACILITY = "R4 region", "R4 sequela", "R4 30 days", "R4 facility"
R5, R6 = "R5 unrelated", "undecided"
RULES = (R1, NO_REGIONS, ITEMIZED, R4_REGION, R4_SEQUELA, R4_DAYS, R4_FACILITY, R5, R6)
#: A visit at most this many days after the incident is the accident's treatment.
WITHIN_DAYS = 30
#: A short entry quotes at most this many words of its reason line.
REASON_WORDS = 20
NAME = "relation.json"
#: A section's kind as a short entry names the visit (``sections``, ``signals.opening``).
KIND = {"study": "Study", "session": "Therapy session", "discharge": "Hospital stay"}


@dataclass(frozen=True)
class Claim:
    """What the request claims: injury words, incident date (ISO), the firm's gap and pre-incident form."""

    injuries: str
    incident: str
    gap_days: int = 45
    pre_incident_history: str = ""

    @property
    def itemize_all(self) -> bool:
        return self.pre_incident_history == "itemize_all"

    def key(self) -> str:
        blob = json.dumps([self.injuries, self.incident, self.gap_days, self.pre_incident_history,
                           RG.table_version()])  # fmt: skip
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


@dataclass
class Decision:
    vid: str
    date: str
    facility: str
    relation: str
    rule: str
    evidence: RG.Reason | None = None
    detail: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        ev = self.evidence
        return {"vid": self.vid, "date": self.date, "facility_key": S.facility_key(self.facility),
                "relation": self.relation, "rule": self.rule, "detail": self.detail,
                "evidence": None if ev is None else {"kind": ev.kind, "file_id": ev.file_id, "file": ev.file,
                                                     "page": ev.page, "line": ev.line + 1}}  # fmt: skip


def reasons(v: Visit) -> list[RG.Reason]:
    return [r for s in v.prints.kept for r in RG.reason_lines(s.lines, s.file_id, s.name)]


def incident_line(v: Visit, incident: str) -> RG.Reason | None:
    """A kept line of `v` naming the date of loss, injury or accident that prints `incident`."""
    for s in v.prints.kept:
        for p, n, t in s.lines:
            if incident and L.LOSS_LINE.search(t) and incident in S.dates_in(t):
                return RG.Reason("loss", t.strip(), s.file_id, s.name, p, n)
    return None


def _days(a: str, b: str) -> int | None:
    try:
        return (_date.fromisoformat(a) - _date.fromisoformat(b)).days
    except ValueError:
        return None


def _hit(rs: list[RG.Reason], test: Any) -> tuple[RG.Reason, list[str]] | None:
    for r in rs:
        got = sorted(test(r))
        if got:
            return r, got
    return None


def decide(c: Cut, claim: Claim) -> dict[str, Decision]:
    """vid -> its decision (the module's rules, in order)."""
    visits = list(c.visits.values())
    rs = {v.vid: reasons(v) for v in visits}
    out: dict[str, Decision] = {}
    for v in visits:
        if (ev := incident_line(v, claim.incident)) is not None:
            out[v.vid] = Decision(v.vid, v.date, v.facility, TREATMENT, R1, ev)
    claimed = RG.regions_in(claim.injuries)
    claimed |= {g for vid in out for r in rs[vid] if r.kind == "dx" for g in RG.region_hits(r.text)}
    rest = [v for v in visits if v.vid not in out]
    if not claimed:
        out.update({v.vid: Decision(v.vid, v.date, v.facility, TREATMENT, NO_REGIONS) for v in rest})
        return out
    region = {v.vid: _hit(rs[v.vid], lambda r: RG.region_hits(r.text) & claimed) for v in visits}
    seeds = [(v.vid, v.date, S.facility_key(v.facility)) for v in visits if v.vid in out or region[v.vid]]
    for v in rest:
        out[v.vid] = _one(v, rs[v.vid], region[v.vid], seeds, claim)
    return out


def _one(
    v: Visit, rs: list[RG.Reason], region: tuple[RG.Reason, list[str]] | None, seeds: list, claim: Claim
) -> Decision:
    """R4 to R6 for one visit (R1 and the claim's regions already settled)."""
    d = Decision(v.vid, v.date, v.facility, TREATMENT, R6)
    after = _days(v.date, claim.incident) if claim.incident else None
    if after is not None and after < 0 and claim.itemize_all:
        d.rule = ITEMIZED
        return d
    if region is not None:
        d.rule, d.evidence, d.detail = R4_REGION, region[0], region[1]
        return d
    if (seq := _hit(rs, lambda r: RG.sequela_hits(r.text, r.kind))) is not None:
        d.rule, d.evidence, d.detail = R4_SEQUELA, seq[0], seq[1]
        return d
    if after is not None and 0 <= after <= WITHIN_DAYS:
        d.rule, d.detail = R4_DAYS, [f"{after} days after the incident"]
        return d
    fk = S.facility_key(v.facility)
    for vid, when, sk in seeds:
        gap = _days(v.date, when)
        if fk and sk == fk and vid != v.vid and gap is not None and abs(gap) <= claim.gap_days:
            d.rule, d.detail = R4_FACILITY, [f"same facility as {vid}, {abs(gap)} days apart"]
            return d
    if (un := _hit(rs, lambda r: RG.unrelated_hits(r.text))) is not None:
        d.relation, d.rule, d.evidence, d.detail = HISTORY, R5, un[0], un[1]
    return d


def _ranges(pages: list[int]) -> str:
    out: list[str] = []
    for p in sorted(set(pages)):
        if out and int(out[-1].split("-")[-1]) == p - 1:
            out[-1] = f"{out[-1].split('-')[0]}-{p}"
        else:
            out.append(str(p))
    return ", ".join(out)


def short_entry(v: Visit, d: Decision) -> str:
    """A HISTORY visit's entry, written by code: its kind, its reason line
    verbatim (at most REASON_WORDS words) with its page, and every page of the visit."""
    ev = d.evidence
    kind = KIND.get(v.prints.kept[0].kind if v.prints.kept else "", "Visit")
    files: dict[str, list[int]] = {}
    for s in v.prints.kept:
        files.setdefault(s.name, []).extend(s.pages)
    pages = "; ".join(f"(FILE: {name}, p. {_ranges(ps)})" for name, ps in files.items())
    if ev is None:
        return f"{kind}. Pages of this visit: {pages}"
    reason = " ".join(ev.text.split()[:REASON_WORDS])
    return f"{kind} for {reason} (FILE: {ev.file}, p. {ev.page}). Pages of this visit: {pages}"


def history(decisions: dict[str, Decision]) -> set[str]:
    return {vid for vid, d in decisions.items() if d.relation == HISTORY}


def counts(decisions: dict[str, Decision]) -> dict[str, int]:
    n = Counter(d.rule for d in decisions.values())
    return {rule: n[rule] for rule in RULES if n[rule]}


def write(run_dir: Path, c: Cut, claim: Claim, decisions: dict[str, Decision]) -> dict[str, Any]:
    """``relation.json``: the key, the counts, each visit's decision and each HISTORY visit's short entry."""
    rows = []
    for v in c.visits.values():
        d = decisions[v.vid]
        rows.append({**d.as_json(), **({"entry": short_entry(v, d)} if d.relation == HISTORY else {})})
    rec = {"key": claim.key(), "tables": RG.table_version(), "counts": counts(decisions), "visits": rows}
    tmp = Path(run_dir) / (NAME + ".tmp")
    tmp.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    tmp.replace(Path(run_dir) / NAME)
    return rec
