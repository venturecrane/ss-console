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
R5  HISTORY only when no R4 holds and the complaint, reason or first
    diagnosis line names a reason on the closed unrelated list
    (``regions.UNRELATED``). Never for a therapy session, nor at a facility
    with TREATING_VISITS or more R1 / R4 region / R4 sequela visits: those
    are TREATMENT, "R4 treating facility". A visit before the
    incident follows R4 and R5 too, unless the firm itemizes all pre-incident
    history (``pre_incident_history: itemize_all``): then it is TREATMENT.
R6  Anything else is TREATMENT, counted "undecided".

A request covering two accidents (``job.incident.dates``) uses every date:
R1 takes a loss line printing any of them, WITHIN_DAYS and the clot window
run from the latest incident on or before the visit, "before the incident"
means before the earliest, and the regions come from the R1 visits of each.

``runs/<unit>/relation.json`` records, per visit, its date, facility key,
relation, rule and the evidence line (file, page, line); its ``key`` hashes
the claim's injuries, the incident dates, ``treatment_gap_days``,
``pre_incident_history`` and the tables' version, so a change to any of them
re-decides. A HISTORY visit is written by code as a short entry
(``entry``) and is never sent to the writer (``packets.build``); the
document prints it under Other Medical History (``layout``).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date as _date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import labels as L, regions as RG, signals as S, switches as SW

if TYPE_CHECKING:
    from .cut import Cut, Visit

TREATMENT, HISTORY = "treatment", "history"
R1, NO_REGIONS, ITEMIZED = "R1 incident date", "no claim regions", "pre-incident itemized"
R4_REGION, R4_SEQUELA, R4_DAYS, R4_FACILITY = "R4 region", "R4 sequela", "R4 30 days", "R4 facility"
R5, R5P, R6 = "R5 unrelated", "R5p primary unrelated", "undecided"
#: A therapy session, or a visit at a facility with TREATING_VISITS or more R1 / R4 region / R4 sequela visits.
R4_TREATING, TREATING_VISITS = "R4 treating facility", 3
#: The history split switched off (``switches.history_split``): every visit is TREATMENT.
SPLIT_OFF = "history split off"
RULES = (R1, NO_REGIONS, ITEMIZED, R4_REGION, R4_SEQUELA, R4_DAYS, R4_FACILITY, R4_TREATING, R5P, R5, R6, SPLIT_OFF)
#: A visit at most this many days after the incident is the accident's treatment.
WITHIN_DAYS = 30
#: A clot is the accident's sequela only within CLOT_DAYS of the incident, or
#: within CLOT_AFTER_SURGERY days after a TREATMENT surgery (a 3-year-later
#: leg-swelling stay is no sequela of the collision).
CLOT_DAYS, CLOT_AFTER_SURGERY = 180, 90
#: A short entry quotes at most this many words of its reason line.
REASON_WORDS = 20
NAME = "relation.json"
#: A section's kind as a short entry names the visit (``sections``, ``signals.opening``).
KIND = {"study": "Study", "session": "Therapy session", "discharge": "Hospital stay"}
#: The provider line of a HISTORY visit whose pages name no facility.
NO_PROVIDER = "Provider not named in the records"


@dataclass(frozen=True)
class Claim:
    """What the request claims: injury words, incident date (ISO), the firm's gap and pre-incident form."""

    injuries: str
    incident: str
    gap_days: int = 45
    pre_incident_history: str = ""
    #: A request covering two accidents: the other incident dates (ISO).
    others: tuple[str, ...] = ()

    @property
    def itemize_all(self) -> bool:
        return self.pre_incident_history == "itemize_all"

    @property
    def dates(self) -> list[str]:
        """Every incident date, sorted."""
        return sorted({self.incident, *self.others} - {""})

    def key(self) -> str:
        blob = json.dumps([self.injuries, self.incident, self.gap_days, self.pre_incident_history,
                           RG.table_version()] + ([self.dates] if self.others else []))  # fmt: skip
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


def _after(date: str, claim: Claim) -> int | None:
    """Days from the latest incident on or before `date`; negative only before the earliest."""
    gaps = [g for i in claim.dates if (g := _days(date, i)) is not None]
    on = [g for g in gaps if g >= 0]
    return min(on) if on else max(gaps, default=None)


def _hit(rs: list[RG.Reason], test: Any) -> tuple[RG.Reason, list[str]] | None:
    for r in rs:
        got = sorted(test(r))
        if got:
            return r, got
    return None


def decide(c: Cut, claim: Claim) -> dict[str, Decision]:
    """vid -> its decision (the module's rules, in order). The cut's switches
    (``switches``) can turn the split off (every visit TREATMENT, SPLIT_OFF)
    or R5 / R5p off (such a visit is undecided, R6, TREATMENT)."""
    sw = getattr(c, "switches", None)
    if sw is not None and not sw.history_split:
        return {v.vid: Decision(v.vid, v.date, v.facility, TREATMENT, SPLIT_OFF) for v in c.visits.values()}
    out = _decide(c, claim)
    for vid, d in out.items():
        if sw is not None and ((d.rule == R5 and not sw.r5_unrelated) or (d.rule == R5P and not sw.r5p_primary)):
            out[vid] = Decision(d.vid, d.date, d.facility, TREATMENT, R6, None, [f"{d.rule} switched off"])
    return out


def _decide(c: Cut, claim: Claim) -> dict[str, Decision]:
    visits = list(c.visits.values())
    rs = {v.vid: reasons(v) for v in visits}
    out: dict[str, Decision] = {}
    for v in visits:
        if (ev := next(filter(None, (incident_line(v, i) for i in claim.dates)), None)) is not None:
            out[v.vid] = Decision(v.vid, v.date, v.facility, TREATMENT, R1, ev)
    claimed = RG.regions_in(claim.injuries)
    claimed |= {g for vid in out for r in rs[vid] if r.kind == "dx" for g in RG.region_hits(r.text)}
    rest = [v for v in visits if v.vid not in out]
    if not claimed:
        out.update({v.vid: Decision(v.vid, v.date, v.facility, TREATMENT, NO_REGIONS) for v in rest})
        return out
    region = {v.vid: _hit(rs[v.vid], lambda r: RG.region_hits(r.text) & claimed) for v in visits}
    seeded = [v for v in visits if v.vid in out or region[v.vid]]
    ctx = _Ctx(claim, [(v.vid, v.date, S.facility_key(v.facility)) for v in seeded],
               [v.date for v in seeded if _surgery(v)], frozenset(claimed))  # fmt: skip
    for v in rest:
        out[v.vid] = _one(v, rs[v.vid], region[v.vid], ctx)
    # R5 reads only the complaint, reason or first diagnosis line; neither R5 nor
    # R5p ever takes a therapy session, or a visit at a facility treating the claim
    # (TREATING_VISITS or more visits there by R1, R4 region or R4 sequela).
    treating = Counter(S.facility_key(out[v.vid].facility) for v in visits
                       if out[v.vid].rule in (R1, R4_REGION, R4_SEQUELA) and S.facility_key(v.facility))  # fmt: skip
    for v in rest:
        d, n = out[v.vid], treating[S.facility_key(v.facility)]
        therapy = _kind(v) == KIND["session"]
        if d.rule == R5 and d.evidence not in primary(rs[v.vid]):
            out[v.vid] = Decision(v.vid, v.date, v.facility, TREATMENT, R6)
        elif d.rule in (R5, R5P) and (therapy or n >= TREATING_VISITS):
            why = "a therapy session" if therapy else f"{n} treatment visits at this facility"
            out[v.vid] = Decision(v.vid, v.date, v.facility, TREATMENT, R4_TREATING, None, [why])
    return out


@dataclass(frozen=True)
class _Ctx:
    claim: Claim
    #: (vid, date, facility key) of each R1 or region-matched visit: the facility rule's seeds.
    seeds: list[tuple[str, str, str]]
    #: The dates of the seeds that are surgeries (``regions.OPERATIVE``).
    surgeries: list[str]
    #: The claim's regions: an unrelated class of one of their body areas never fires (``regions.UNRELATED_AREAS``).
    claimed: frozenset[str] = frozenset()


def _surgery(v: Visit) -> bool:
    return any(RG.OPERATIVE.search(t) for s in v.prints.kept for _, _, t in s.lines)


def _clot_ok(date: str, ctx: _Ctx) -> bool:
    """A clot counts as a sequela near the incident or soon after a treatment surgery."""
    after = _after(date, ctx.claim)
    if after is not None and 0 <= after <= CLOT_DAYS:
        return True
    return any((g := _days(date, s)) is not None and 0 <= g <= CLOT_AFTER_SURGERY for s in ctx.surgeries)


def primary(rs: list[RG.Reason]) -> list[RG.Reason]:
    """The lines that say what a visit is FOR: its complaint and reason lines and its first diagnosis line."""
    first_dx = next((r for r in rs if r.kind == "dx"), None)
    return [r for r in rs if r.kind == "cc" or r is first_dx]


def _one(v: Visit, rs: list[RG.Reason], region: tuple[RG.Reason, list[str]] | None, ctx: _Ctx) -> Decision:
    """R4 to R6 for one visit (R1 and the claim's regions already settled).

    A region the visit's lines affirm, or the first 30 days, keeps it with the
    treatment. A sequela (read on complaint, reason and diagnosis lines only)
    or the facility rule keeps it too, unless its complaint, reason or first
    diagnosis line names an unrelated reason: that primary reason wins (R5p)."""
    d = Decision(v.vid, v.date, v.facility, TREATMENT, R6)
    after = _after(v.date, ctx.claim)
    if after is not None and after < 0 and ctx.claim.itemize_all:
        d.rule = ITEMIZED
        return d
    if region is not None:
        d.rule, d.evidence, d.detail = R4_REGION, region[0], region[1]
        return d
    near = after is not None and 0 <= after <= WITHIN_DAYS
    # A primary line that also names a sequela ("headache, nausea") is no primary unrelated reason.
    first = (
        None
        if near
        else _hit(
            primary(rs),
            lambda r: set() if RG.sequela_hits(r.text, r.kind) else RG.unrelated_hits(r.text, ctx.claimed),
        )
    )
    clot = _clot_ok(v.date, ctx)
    seq = _hit([r for r in rs if r.kind in ("cc", "dx")],
               lambda r: RG.sequela_hits(r.text, r.kind) - (set() if clot else {"clot"}))  # fmt: skip
    if seq is not None and first is None:
        d.rule, d.evidence, d.detail = R4_SEQUELA, seq[0], seq[1]
        return d
    if near:
        d.rule, d.detail = R4_DAYS, [f"{after} days after the incident"]
        return d
    fac = _same_facility(v, ctx)
    if fac is not None and first is None:
        d.rule, d.detail = R4_FACILITY, [fac]
        return d
    if first is not None:
        kept_by = "a sequela" if seq is not None else "the facility rule" if fac is not None else ""
        rule = R5P if kept_by else R5
        d.relation, d.rule, d.evidence = HISTORY, rule, first[0]
        d.detail = first[1] + ([f"primary reason over {kept_by}"] if kept_by else [])
        return d
    if (un := _hit(rs, lambda r: RG.unrelated_hits(r.text, ctx.claimed))) is not None:
        d.relation, d.rule, d.evidence, d.detail = HISTORY, R5, un[0], un[1]
    return d


def _same_facility(v: Visit, ctx: _Ctx) -> str | None:
    """The seed visit at `v`'s named facility within the gap, said in words, or None (never transitive)."""
    fk = S.facility_key(v.facility)
    for vid, when, sk in ctx.seeds if fk else ():
        gap = _days(v.date, when)
        if sk == fk and vid != v.vid and gap is not None and abs(gap) <= ctx.claim.gap_days:
            return f"same facility as {vid}, {abs(gap)} days apart"
    return None


def _ranges(pages: list[int]) -> str:
    out: list[str] = []
    for p in sorted(set(pages)):
        if out and int(out[-1].split("-")[-1]) == p - 1:
            out[-1] = f"{out[-1].split('-')[0]}-{p}"
        else:
            out.append(str(p))
    return ", ".join(out)


def _kind(v: Visit) -> str:
    return KIND.get(v.prints.kept[0].kind if v.prints.kept else "", "Visit")


def code_line(v: Visit, d: Decision) -> str:
    """The visit's kind and its reason line verbatim (at most REASON_WORDS words) with its page."""
    ev = d.evidence
    if ev is None:
        return f"{_kind(v)}."
    reason = " ".join(ev.text.split()[:REASON_WORDS])
    return f"{_kind(v)} for {reason} (FILE: {ev.file}, p. {ev.page})."


def pages_line(v: Visit) -> str:
    """Every kept page of the visit, one citation per file."""
    files: dict[str, list[int]] = {}
    for s in v.prints.kept:
        files.setdefault(s.name, []).extend(s.pages)
    return "Pages of this visit: " + "; ".join(f"(FILE: {name}, p. {_ranges(ps)})" for name, ps in files.items())


def short_entry(v: Visit, d: Decision) -> str:
    """A HISTORY visit's short entry, written by code: its code line and every page of the visit."""
    return f"{code_line(v, d)} {pages_line(v)}"


def entry(v: Visit, d: Decision) -> str:
    """A HISTORY visit's whole entry as the document prints it: the date line
    and provider line from the visit's key, its code line and its pages line
    (``medchron/visits/layout``). A visit no letterhead names says so."""
    head = f"{v.date[5:7]}/{v.date[8:10]}/{v.date[:4]}\n{v.facility or NO_PROVIDER} | {_kind(v)}"
    return f"{head}\n\n{code_line(v, d)}\n\n{pages_line(v)}"


def history(decisions: dict[str, Decision]) -> set[str]:
    return {vid for vid, d in decisions.items() if d.relation == HISTORY}


def counts(decisions: dict[str, Decision]) -> dict[str, int]:
    n = Counter(d.rule for d in decisions.values())
    return {rule: n[rule] for rule in RULES if n[rule]}


def write(
    run_dir: Path, c: Cut, claim: Claim, decisions: dict[str, Decision], extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    """``relation.json``: the key, the counts, each visit's decision and each HISTORY visit's whole
    entry (``entry``), and `extra` (``stages/visit_cut``: the listed runs and the no-care pages)."""
    rows = []
    for v in c.visits.values():
        d = decisions[v.vid]
        rows.append({**d.as_json(), **({"entry": entry(v, d)} if d.relation == HISTORY else {})})
    sw = getattr(c, "switches", None)
    on = sw.on() if sw is not None else list(SW.NAMES)
    rec = {"key": claim.key(), "tables": RG.table_version(), "switches_on": on, "counts": counts(decisions), "visits": rows,
           **(extra or {})}  # fmt: skip
    tmp = Path(run_dir) / (NAME + ".tmp")
    tmp.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    tmp.replace(Path(run_dir) / NAME)
    return rec
