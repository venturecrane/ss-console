"""medchron_foreign_identity: does a document's text name a DIFFERENT person
than the client it is about to be read for?

Found live 2026-10-13: an update was about to fold another person's emailed
records into a client's file. An email attachment arrives with no folder to
say whose it is, and a document an agent names by id carries no folder rule
either, so the only evidence left is the document's own text. This reads the
two things a medical record labels its patient with:

* a labeled date of birth ("DOB:", "Date of Birth:", "Birth Date:") that is
  not the client's date of birth; a line that labels a relative or a payer
  ("guarantor", "insured", "subscriber", "parent", "mother", "father",
  "spouse", "emergency contact") is that person's, not the patient's, and is
  not read;
* a labeled patient name ("Patient:", "Patient Name:") that does not carry
  the client's surname.

A hit is never a silent skip and never a fold. Until 2026-10-24 it was a HOLD
at the caller and the firm was asked whose the record was. Since then (the
Captain: a chronology reaches the firm only when it is delivered) a hit is
WITHHELD BY RULE: the document joins no unit, the run
goes on, and the delivered package says it was left out and why, without a
word about the other person. The decision is written where a person's would be
(``identity_release.json`` in the task's matter directory,
``{"release": [...], "withhold": [<id or sha12>, ...], "decisions": [...]}``),
recorded ``by: "rule"``, so a later run never reads it again. A co-plaintiff's
records inside a client's chronology is the defect class (ss#2893), and a
record wrongly withheld is recoverable. Text that names no one is not evidence
of anyone: it passes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

DOB_LABEL = re.compile(
    r"(?i)\b(?:D\.?O\.?B\.?|Date\s+of\s+Birth|Birth\s*Date)\s*[:#]?\s*(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b"
)
# The label is case-blind, the name is not: two capitalised words ("Jane Doe",
# "DOE, JANE"), so "Patient: denies pain" is not read as a name. And it is a
# LABEL only at the start of a line or after a field delimiter (a bar, a
# semicolon, a tab, two spaces): a form QUESTION ("Does the patient: Yes No",
# "arranged for the patient:Yes IHSS") held a client's own records twice
# (2026-10-14).
PATIENT_LABEL = re.compile(
    r"(?m)(?:^|(?<=[|;\t])|(?<=\s\s))[ \t]*(?i:patient(?:\s+name)?)\s*[:#]\s*"
    r"([A-Z][A-Za-z'\-]+(?:,\s*|\s+)[A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-.]*){0,2})"
)
#: Form answers and checkbox tokens: a "name" made only of these is a box.
ANSWER = frozenset("yes no n/a na none unknown unk y n x checked unchecked true false".split())
#: Capitalised words a form puts after "Patient:" that are not a name.
NOT_NAME = frozenset(
    "denies reports states presents complains seen here was is has had states noted tolerated returns arrived "
    "advised instructed declined education name information history status signature consent".split()
)
RELATIVE = re.compile(r"(?i)\b(?:guarantor|insured|subscriber|policy ?holder|parent|mother|father|spouse|emergency)\b")
RELEASE_FILE = "identity_release.json"
#: How a withheld document is disclosed (orphans.json, the coverage record, an
#: update's skip list). What happened to the file, nothing about whose it is:
#: the person it names is another client's or a stranger's, and the chronology
#: is the wrong place to say either.
WITHHELD_REASON = "left out at the firm's direction"
#: The ``by`` of a withhold the rule made.
RULE_BY = "rule"
#: The rule's two grounds, each with its disclosure. Factual, about the file
#: only: never the other person's name or date of birth.
RULE_ANOTHER_PERSON = "another_person"  # its own text names someone other than the client
RULE_UNPLACED = "unplaced"  # a joint matter's file that no client's folder or name owns
RULE_REASONS = {
    RULE_ANOTHER_PERSON: "names a person other than the client, so it was left out of this chronology",
    RULE_UNPLACED: "could not be placed with one client on this matter, so it was left out of this chronology",
}


def _norm_dob(mo: str, dy: str, yr: str) -> str | None:
    """MM/DD/YYYY. Only a two-digit year is expanded: "0000" is year 0, never
    2000 (2026-11-22)."""
    y = int(yr)
    if len(yr) <= 2:
        y += 1900 if y > 30 else 2000
    try:
        return f"{int(mo):02d}/{int(dy):02d}/{y:04d}"
    except ValueError:
        return None


def placeholder_dob(mo: str, dy: str, yr: str) -> bool:
    """True when a labelled date of birth is a registration placeholder, not
    anyone's birthday (2026-11-22: a hospital's 01/01/1900 and 00/00/0000 on
    144 of a client's own pages read as "a date of birth that is not the
    client's"): a year at or before 1900 (0000 included), or a 00 month or
    day. Any other date, an impossible one too (06/31/2014), still counts."""
    d = _norm_dob(mo, dy, yr)
    return d is None or int(d[-4:]) <= 1900 or d.startswith("00/") or d[3:5] == "00"


def full_name(name: str, after: str) -> bool:
    """True when the capitalised words after "Patient:" are a person's name:
    none is a form word ("Denies", "Reports"), and the name ends where a name
    ends (the line, a delimiter, another label, or running lowercase text),
    so "Patient: Denies Neck Pain" is not read as someone else."""
    words = re.findall(r"[A-Za-z'\-/]+", name)
    if any(w.lower() in NOT_NAME for w in words) or all(w.lower() in ANSWER for w in words):
        return False
    rest = after.lstrip()
    if not rest or rest[:1].islower():
        return True
    return bool(re.match(r"(?:[|,;:(]|(?i:dob|d\.o\.b|date|mrn|acct|account|sex|age|id)\b)", rest))


def _has(word: str, text: str) -> bool:
    return bool(re.search(rf"(?i)(?<![A-Za-z]){re.escape(word)}(?![A-Za-z])", text))


def _conflicts(name: str, sur: set[str], firsts: set[str], text: str) -> bool:
    """True when a "Patient:" name is someone else's. A name without the
    client's surname that carries the client's FIRST name, in a document that
    names the client's surname elsewhere, is the client written short (a
    billing summary's "Patient: Alpha" held a real update, 2026-10-13); it
    does not conflict. Any other name without the surname does."""
    if not sur or any(_has(s, name) for s in sur):
        return False
    first_only = any(_has(f, name) for f in firsts)
    return not (first_only and any(_has(s, text) for s in sur))


def findings(
    text: str, surnames: set[str], dobs: set[str], firsts: set[str] | None = None, context: str | None = None
) -> list[str]:
    """What in `text` names someone other than the client (surnames, first
    names and MM/DD/YYYY dobs of every unit on the task); [] when nothing
    does. `context`: the whole document `text` is a page of, where the
    client's surname is looked for (default `text`)."""
    out: list[str] = []
    sur = {s.lower() for s in surnames if s}
    for line in (text or "").splitlines():
        if RELATIVE.search(line):
            continue
        for m in DOB_LABEL.finditer(line):
            d = _norm_dob(*m.groups())
            if d and dobs and d not in dobs and not placeholder_dob(*m.groups()):
                out.append(f"a date of birth {d} that is not the client's")
        for m in PATIENT_LABEL.finditer(line):
            if full_name(m.group(1), line[m.end() :]) and _conflicts(
                m.group(1), sur, firsts or set(), text if context is None else context
            ):
                out.append("a patient name without the client's surname")
    return sorted(set(out))


def _decided(slug_dir: Path, key: str) -> set[str]:
    p = slug_dir / RELEASE_FILE
    if not p.is_file():
        return set()
    try:
        return {str(x) for x in (json.loads(p.read_text(encoding="utf-8")) or {}).get(key) or []}
    except (OSError, ValueError, AttributeError):
        return set()


def released(slug_dir: Path) -> set[str]:
    """Held documents a person read and found to be the client's: folded in."""
    return _decided(slug_dir, "release")


def withheld(slug_dir: Path) -> set[str]:
    """Held documents the firm said to leave out (2026-10-22: an attorney
    answered an identity hold with "Just leave it out of the chronology", and
    the runner had no way to act on it). A withheld document stays out of every
    unit, never holds the run again, and is disclosed as left out."""
    return _decided(slug_dir, "withhold")


def matches(rid: str, ids: set[str]) -> bool:
    """`rid` is named in `ids` by its id or by the sha12 inside a folded
    attachment's ``msgatt-<sha12>`` id; a decision may carry either."""
    rid = str(rid)
    return rid in ids or rid.removeprefix("msgatt-") in ids or f"msgatt-{rid}" in ids


#: The tests a finding comes from, as the codes a withhold records (codes
#: only, never the value found): a labelled date of birth that is not the
#: client's, and a labelled patient name without the client's surname.
TEST_DOB, TEST_NAME = "dob", "name"


def runnable(surnames: set[str], dobs: set[str]) -> set[str]:
    """The tests this task can run: the date-of-birth test needs a date of
    birth (``findings`` makes no such finding without one), the name test a
    surname (``_conflicts`` finds none without one)."""
    return ({TEST_DOB} if any(dobs) else set()) | ({TEST_NAME} if any(surnames) else set())


def by_rule(slug_dir: Path, rid: str, ground: str) -> bool:
    """Whether `rid` is withheld and the latest decision naming it was the
    rule's on `ground` (never a person's: the firm's direction is sticky)."""
    return matches(str(rid), withheld(slug_dir)) and withheld_reason(slug_dir, rid) == RULE_REASONS[ground]


def withheld_reason(slug_dir: Path, rid: str) -> str:
    """How a withheld document is disclosed: the rule's own wording when the
    latest decision naming it was the rule's, else ``WITHHELD_REASON`` (a
    person recorded the firm's direction)."""
    p = slug_dir / RELEASE_FILE
    decisions: list[Any] = []
    if p.is_file():
        try:
            decisions = (json.loads(p.read_text(encoding="utf-8")) or {}).get("decisions") or []
        except (OSError, ValueError, AttributeError):
            decisions = []
    for dec in reversed(decisions):
        if not isinstance(dec, dict) or not any(matches(str(rid), {str(i)}) for i in dec.get("ids") or []):
            continue
        if dec.get("action") != "withhold" or dec.get("by") != RULE_BY:
            return WITHHELD_REASON
        return RULE_REASONS.get(str(dec.get("source") or "").removeprefix("rule:"), WITHHELD_REASON)
    return WITHHELD_REASON
