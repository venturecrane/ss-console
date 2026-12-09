"""Propounded discovery to more than one party: who each set is served on.

**The incident.** On 2026-11-05 an attorney asked for RFA, RFPD and SROG to
two defendants, a City and a School District. The job planned one unit per SET
TYPE, never per party, so it drafted to one defendant only; SMD submitted a
second job by hand, seeded it from the first, and fixed it by hand again.

**The design: the request names the parties, the caption verifies them.** A
court's caption prints its defendants in one string, segmented any number of
ways ("<District>, City of X, State of CA, and DOES 1 - 100": is "City of X" a
party, or where the District is?). Three rehearsals on the real file showed a
grammar for that string always guesses wrong somewhere, so code never decides
a caption's segmentation on its own. It cuts every caption value into pieces
at commas, semicolons and "and", and takes each piece and each run of up to
three adjacent pieces, as printed, as a CANDIDATE name. A party is a candidate
the attorney's request prints (case-insensitive, whole words; the longest
wins). A single piece also matches when the request's spelling carries up to
two extra words among its words, in order ("Northfield Joint Union High
School District" names the caption's "Northfield Joint Union School
District"); one phrase that could be two caption parties stops. A capitalized
phrase carrying half or more of an unnamed party's words is a near miss and
stops, quoting both spellings: a party is never dropped silently. A caption's
person printed surname first ("DOE, JANE": two pieces joined by one comma) is
also named by the request's given-first spelling ("Jane Doe"), the same whole
words, with one middle name or initial printed on one side only (2026-11-23: a
request named four individuals given name first, the caption printed each
surname first, no name matched and the paid job stopped); the party planned is
the caption's printed form. So the request decides the split: "City of X" named in the request is
its own party even inside the District's value.

* Two or more distinct names in the request: one unit per (named party, set).
* A "to X only" line (the attorney's words, or SMD's hand line on a
  re-submitted job: the envelope's only free text is ``request_text``) narrows
  the plan to exactly those names, even one.
* "all / each / both defendants", or "to the defense" when the request names
  no party (never "the defense's expert", "defense counsel" or "on the defense
  of immunity"), uses the caption's parties only when every value splits
  cleanly into whole parties (``entities``: no qualifier such as "City of X"
  or "State of CA" after a name); else it stops. "To the defense" when our
  client is a defendant on the caption is our own side: it stops too.
* Two names in the request that are one caption span, a scope name that is no
  candidate, or a request naming none of several defendants: stop
  (``party_unknown``, SMD alerted). Never a guess.
* A shorter spelling of one caption party ("<Name> School District" for
  "<Name> City School District") names it; a second party phrase in the same
  sending list that names no caption party stops (``party_phrase.py``).
* One name, or none, with one defendant on the caption: no parties are
  planned, and the job drafts exactly as it always did.

SMD may name the parties by hand in the job directory's ``parties.json``
(``{"parties": [...]}``); each must be a candidate.

``bind`` then writes the unit's party into its identification block, its title
and its definition of YOU / YOUR by code, so a set to one party never carries
another's name where the party served is stated.

The rules that read who a request serves (``resolve``, ``named_in``, ``near_misses``, the scope
patterns and the surname-first rule) live in the shared library, ``records_contract.parties``, with
their tests, so the request planner reads parties by the same rules (2026-12-09); this module re-exports
them and keeps what is the job's own: its files, SMD's ``parties.json``, the unit plan and ``bind``.

Rehearsal at $0 (reads job.json, data/caption.json and data/facts.json; spends
nothing, writes nothing): ``python -m jobs.drafting.parties <job_dir>``.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from records_contract import person_name
from records_contract.parties import (  # the shared party rules, one home (module docstring)
    _DEFENSE,
    _EVERY,
    PartyUnknown,
    Resolved,
    _surname_first,
    _words,
    candidates,
    named_in,
    request_body,
    resolve,
    same,
    split,
)
from records_contract.party_words import Undecided, entities

from . import caption as caption_mod, sets
from .outcome import DraftingFailed

OVERRIDE = "parties.json"

#: The shared rules other drafting modules and tests reach through this module.
__all__ = [
    "OVERRIDE",
    "PARTY_TERMS",
    "_DEFENSE",
    "_EVERY",
    "PartyUnknown",
    "Resolved",
    "Undecided",
    "_surname_first",
    "bind",
    "bound",
    "candidates",
    "client_side",
    "drop_party_terms",
    "entities",
    "keep_terms",
    "named_client_side",
    "named_in",
    "other_values",
    "override",
    "plan_units",
    "request_body",
    "resolve",
    "same",
    "served_on",
    "shared_front",
    "split",
    "unit_title",
]

# ---- the matter's other side, and the plan ---------------------------------------------------


def client_side(cap: dict[str, Any], facts: dict[str, Any]) -> str:
    """Which side of the court's caption our client is on ("plaintiffs",
    "defendants"), or "" when the caption does not say."""
    fields = cap.get("fields") or {}
    if not (fields.get("plaintiffs") or fields.get("defendants")):
        return ""
    rows = [p for p in cap.get("parties") or [] if isinstance(p, dict) and p.get("name")]
    record: dict[str, Any] = (
        {"parties": rows} if rows else {"plaintiffs": list(facts.get("client_names") or []), "defendants": []}
    )
    return str(caption_mod.client_side(fields, record) or "")


def named_client_side(cap: dict[str, Any], facts: dict[str, Any]) -> str:
    """The caption side that prints our client: one of its names is the same
    person as a client name (``same``) and no name on the other side is; ""
    otherwise. Never a likeness score: "MARK LOPER" is not "MARIA LOPEZ"."""
    fields = cap.get("fields") or {}
    rows = [p for p in cap.get("parties") or [] if isinstance(p, dict) and p.get("side") == "client"]
    ours = [str(p.get("name") or "") for p in rows] or [str(n) for n in facts.get("client_names") or []]
    hit = [
        side
        for side in ("plaintiffs", "defendants")
        if any(same(str(v.get("value") or ""), c) for v in fields.get(side) or [] if isinstance(v, dict) for c in ours)
    ]
    return hit[0] if len(hit) == 1 else ""


def other_values(cap: dict[str, Any], facts: dict[str, Any]) -> list[str]:
    """The other side's party values as the court's caption prints them (the
    side that is not the client's); the matter record's names when the caption
    names no one there."""
    fields = cap.get("fields") or {}
    rows = [p for p in cap.get("parties") or [] if isinstance(p, dict) and p.get("name")]
    other = {"plaintiffs": "defendants", "defendants": "plaintiffs"}.get(client_side(cap, facts), "")
    got = [str(v["value"]) for v in fields.get(other) or [] if isinstance(v, dict)] if other else []
    return got or [str(p["name"]) for p in rows if p.get("side") == "other"]


def override(job_dir: Path, values: list[str]) -> list[str] | None:
    """SMD's hand-named parties (``parties.json``), each a caption candidate, or None."""
    p = Path(job_dir) / OVERRIDE
    if not p.is_file():
        return None
    cands = candidates(values)
    out = []
    for n in json.loads(p.read_text(encoding="utf-8")).get("parties") or []:
        hit = [c.text for c in cands if c.text.lower() == str(n).strip().lower()]
        if not hit:
            raise PartyUnknown(f'{OVERRIDE} names "{str(n)[:80]}", which is no party on the caption')
        out.append(hit[0])
    return out


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _job(data: Path, job_dir: Path, request: str) -> Resolved:
    cap, facts = _read(data / "caption.json"), _read(data / "facts.json")
    values = other_values(cap, facts)
    got = override(job_dir, values)
    record = tuple(
        str(p["name"])
        for p in cap.get("parties") or []
        if isinstance(p, dict) and p.get("side") == "other" and p.get("name")
    )
    ours_defend = client_side(cap, facts) == "defendants"
    res = resolve(request, values, ours_defend, record) if got is None else Resolved(got, got)
    return res


def served_on(data: Path, job_dir: Path, request: str) -> list[str]:
    """The parties a job's request serves its sets on (``override``, else
    ``resolve``), from its data directory; ``PartyUnknown`` stops it."""
    return _job(data, job_dir, request).planned


def unit_title(p: dict[str, Any]) -> str:
    """A planned unit's label, with its party when it has one."""
    return f"{p['label']} to {p['party']}" if p.get("party") else p["label"]


def plan_units(found: list[Any], who: list[str], keyed: bool = False) -> list[dict[str, Any]]:
    """The frozen unit plan: one per (party, set) when parties were planned,
    else one per set; a single set with no party is the root unit ``""``,
    unless ``keyed`` (the firm's default sets: the request does not name the
    set, so the unit carries its own instruction)."""
    if who:
        pairs = [(p, u) for p in who for u in found]
        return [
            {"key": f"set-{i}", "variant": u.key, "label": u.label, "party": p} for i, (p, u) in enumerate(pairs, 1)
        ]
    plan = [{"key": f"set-{i}", "variant": u.key, "label": u.label} for i, u in enumerate(found, 1)]
    if len(plan) < 2 and not (keyed and plan):
        plan = [{"key": "", "variant": plan[0]["variant"] if plan else None, "label": ""}]
    return plan


# ---- the unit's party, written into the set by code -----------------------------------

_RESP = re.compile(
    r"(?im)^(\|?[ \t]*\**[ \t]*RESPONDING PARTY(?:[ \t]*/[ \t]*PARTIES)?[ \t]*:?[ \t]*\**[ \t]*\|?[ \t]*)([^|\n]*?)([ \t]*\|?[ \t]*)$"
)
_TITLE = re.compile(r"(?i)\b(?:interrogator(?:y|ies)|admissions?|production)\b.*\bto\b|\bto\b.*\bset\b")
PARTY_TERMS = frozenset({"YOU", "YOUR", "RESPONDING PARTY", "DEFENDANT"})


def _spellings(name: str) -> list[str]:
    """``name`` as the caption prints it, and for a surname-first person also
    given name first, with and without a middle name."""
    got = _surname_first(name)
    return [name] if got is None else person_name.spellings(name, *got)


def _swap(text: str, other: str, party: str) -> str:
    """``text`` with each spelling of ``other`` replaced by ``party``: the
    caption's spelling by the party's, a given-first one by the party's
    given-first spelling when it has one."""
    mine = _spellings(party)
    for k, spelling in enumerate(_spellings(other)):
        to = mine[1] if k and len(mine) > 1 else party

        def sub(m: re.Match[str], to: str = to) -> str:
            return to.upper() if m.group(0).isupper() else to

        text = re.sub(re.escape(spelling), sub, text, flags=re.I)
    return text


def _names(text: str, party: str) -> bool:
    words = f" {' '.join(_words(text))} "
    return any(f" {' '.join(_words(s))} " in words for s in _spellings(party))


def bind(doc: str, party: str, theirs: list[str]) -> tuple[str, list[str], list[str]]:
    """``doc`` with ``party`` as its responding party, in its title and in its
    definition of YOU / YOUR. Returns (doc, notes, problems): a problem is a
    definition of YOU that still names no party of this set."""
    notes: list[str] = []
    others = [o for o in theirs if not same(o, party)]
    m = _RESP.search(doc)
    if m and not _names(m.group(2), party):
        value = m.group(2)
        swapped = value
        for o in others:
            swapped = _swap(swapped, o, party)
        new = swapped if _names(swapped, party) else party.upper() if value.isupper() or not value else party
        doc = doc[: m.start(2)] + new + doc[m.end(2) :]
        notes.append(f"the responding party is {party}, as the request serves this set")
    head_end = sets._defs_start(doc)
    head_end = head_end if head_end >= 0 else len(doc)
    out = []
    for ln in doc[:head_end].splitlines(keepends=True):
        if _TITLE.search(ln) and not _names(ln, party):
            new = ln
            for o in others:
                new = _swap(new, o, party)
            if new != ln:
                notes.append(f"the title names {party}")
            ln = new
        out.append(ln)
    doc = "".join(out) + doc[head_end:]
    problems: list[str] = []
    defs = sets.definition_texts(doc)
    for term in sorted((t for t in defs if t in PARTY_TERMS), key=lambda t: -defs[t][0]):
        a, b, text = defs[term]
        new = text
        for o in others:
            new = _swap(new, o, party)
        if new != text:
            doc = doc[:a] + new + doc[b:]
            notes.append(f'"{term}" defined as {party}, the party this set is served on')
        if term in ("YOU", "YOUR") and not _names(new, party) and any(_names(new, o) for o in others):
            problems.append(f'"{term}" is defined as another party, not {party}')
    return doc, notes, problems


def bound(doc: str, party: str | None, label: str, data: Path, job_dir: Path, request: str) -> tuple[str, list[str]]:
    """``bind`` for a unit served on ``party`` (none: unchanged), against every
    party the request and caption name; a definition of YOU still naming
    another party fails the job (``party_mismatch``)."""
    if not party:
        return doc, []
    doc, notes, problems = bind(doc, party, _job(data, job_dir, request).known)
    if problems:
        raise DraftingFailed(f"party_mismatch: {label}: " + "; ".join(problems))
    return doc, notes


def keep_terms(canon_party: str | None, party: str | None) -> frozenset[str]:
    """The terms a set keeps when aligned to another: its own YOU when the
    other is served on someone else."""
    return PARTY_TERMS if canon_party != party else frozenset()


def shared_front(front: str, canon_party: str | None, party: str | None) -> tuple[str, str]:
    """Another set's front matter as this set's compose is told it, and the
    sentence saying whom each is served on when they differ."""
    if canon_party == party:
        return front, ""
    said = f' That set is served on {canon_party}; this one is served on {party}, and "YOU" means {party}.'
    return drop_party_terms(front), said


def drop_party_terms(front: str) -> str:
    """Another set's front matter without its party's own definitions."""
    keep = []
    for para in re.split(r"\n\s*\n", front):
        m = re.match(r"\s*\d+\.\s+[\"“]([A-Z][A-Z ]*[A-Z])[\"”]", para)
        if m and " ".join(m.group(1).split()) in PARTY_TERMS:
            continue
        keep.append(para)
    return "\n\n".join(keep)


def main(argv: list[str] | None = None) -> int:
    """$0 rehearsal: the parties a job's request would plan, read from its own files."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m jobs.drafting.parties <job_dir>", file=sys.stderr)
        return 2
    jd = Path(args[0])
    request = str(_read(jd / "job.json").get("request_text") or "")
    data = jd / "data"
    values = other_values(_read(data / "caption.json"), _read(data / "facts.json"))
    print(f"caption, other side: {values}")
    print(f"named in the request: {[c.text for c in named_in(request, candidates(values))]}")
    try:
        res = _job(data, jd, request)
    except PartyUnknown as exc:
        print(f"party_unknown: {exc}")
        return 1
    found = sets.variants(request)
    print(f"sets asked:  {[u.label for u in found]}")
    plan = plan_units(found, res.planned) if found else []
    print(f"units ({len(plan)}):")
    for p in plan:
        print(f"  {p['key'] or '(one document)'}: {unit_title(p) or 'the requested set'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
