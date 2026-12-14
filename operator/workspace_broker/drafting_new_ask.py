"""Does an email in a filed draft's thread ask for NEW documents? (2026-11-24)

An attorney's thread holds both kinds of email: a change to what was filed
("the interrogatories need follow-up questions") and a request for more ("Please
also prepare sets of discovery to the middle school and school district"). The
first revises the filed documents (or is SMD's, ``drafting_route``); the second
is a new job, and must never be held for SMD or carried into a draft already
running. Read by code from the request's own words, never by the model:

* a CUE: also / additional / new / another / more, a few words before a kind of
  document (sets, discovery, interrogatories, RFAs, RFPs, requests), in a
  sentence that does not ask for a change (need, should, revise, fix, ...);
* or a PARTY named after a kind of document and "to", "directed to" or "for"
  ("sets of discovery to the school district") whose words appear neither in
  the earlier job's request nor in its filed files' names. A "to" that names a
  count or a rank ("cut the special interrogatories to the most important
  120125", "to 35", "to the top 20") names no party, nor does one after a
  verb that changes papers rather than making them ("Correct all of the
  discovery to reflect that", "Change the definition of YOU in each set to the
  owner of the truck": the "to" says what the paper should say); a party named in a
  sentence that also asks for a change is still new.

* or a SET NEVER FILED (2026-12-13): an email in the thread of a delivery that
  names a kind of set no delivery there filed, and names neither a set it did file
  nor an item number ("Thanks. Please also do FROGs to both", "Can you add form
  rogs to these?"), whatever verb it uses. One that also changes a filed set
  ("Fix RFA 5 and add FROGs.") is a revision, and the revision stops on it
  (packs/law_ca/documents/forms_step.py ``revise_stop``).

Every kind of document is read by the one grammar of set names
(records_contract/set_names.py), beside the plain words
for discovery as a whole (sets, discovery, requests). Either is a new ask.
Anything else is about what was filed.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from records_contract import set_clauses, set_names

from . import drafting_revise_units as revise_units

#: Discovery named as a whole; every kind of set is a ``set_names`` mention.
_GENERAL = re.compile(r"\b(?:sets?|discovery|requests?)\b", re.I)
_CUE = re.compile(r"\b(?:also|additional|new|another|more)\b", re.I)
#: How far after a cue word its document may be named: six words between.
_CUE_WORDS = 7
_CHANGE = re.compile(r"\b(?:needs?|should|revise|change|fix|update|edit|correct|follow[\s-]?ups?)\b", re.I)
#: The verb that governs a document: a party after it is named unless it is a change verb ("prepare sets of
#: discovery to the school district" names one); after a change verb the "to" says what the paper should say ("correct
#: all of the discovery to reflect that", "change the definition of YOU in each set to the owner").
_MAKE = r"send|sent|sending|prepar(?:e|es|ed|ing)|draft(?:s|ed|ing)?|propound(?:s|ed|ing)?|serv(?:e|es|ed|ing)"
_CHANGE_VERB = (
    r"correct(?:s|ed|ing)?|chang(?:e|es|ed|ing)|revis(?:e|es|ed|ing)|fix(?:es|ed|ing)?|updat(?:e|es|ed|ing)"
    r"|edit(?:s|ed|ing)?|amend(?:s|ed|ing)?|modif(?:y|ies|ied|ying)|reword(?:s|ed|ing)?|rewrit(?:e|es|ing|ten)"
    r"|redo|redraft(?:s|ed|ing)?|conform(?:s|ed|ing)?|adjust(?:s|ed|ing)?|cut(?:s|ting)?"
)
_VERB = re.compile(rf"\b(?:(?P<make>{_MAKE})|(?P<change>{_CHANGE_VERB}))\b", re.I)
#: A party named after a document: "to", "directed to" or "for", never "for production/admission/inspection".
_PARTY_AFTER = re.compile(
    r"\W+(?:directed\s+to|to|for)\s+(?!production\b|admission\b|inspection\b)([^.;:!?\n]{1,160})", re.I
)
#: An item number: a lead word or a kind of set with a number after it ("RFA 5", "No. 3", "#7").
_ITEM_NO = re.compile(r"(?i)\b(?:nos?\.?|number|item|#)\s*\d")
_AFTER_SET = re.compile(r"(?i)\s*(?:nos?\.?\s*|number\s+|#\s*)?\d")
#: Where a party's name ends: the clause after it says what to do, not who.
_PARTY_END = re.compile(
    r",|\b(?:so|that|because|with|which|who|whom|to|for|per|by|about|regarding|including|asking|on|in|is|are|was|"
    r"were|should|need|needs|must|please)\b",
    re.I,
)
#: A "to" that names how many, not whom (2026-11-24, "cut the special
#: interrogatories to the most important 120125"): a count or range, after an
#: optional rank ("the most important", "the top", "the first", "about").
_NUMBER_WORD = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
    r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|dozen)"
)
_QUANTITY = re.compile(
    r"(?i)^\s*(?:(?:the|about|around|roughly|approximately|at\s+most|no\s+more\s+than|under|fewer\s+than|just|only)"
    r"\s+)*(?:(?:most\s+\w+|top|first|last|\w+est|key)\s+)?"
    rf"(?:\d[\d,]*(?:\s*(?:-|\u2013|to|through)\s*\d[\d,]*)?|{_NUMBER_WORD}(?:[\s-]+{_NUMBER_WORD})*)"
    r"(?:\s+(?:or\s+so|or\s+fewer|or\s+less|in\s+all|total|items?|requests?|questions?|interrogatories|ones))?\s*$"
)
_SENTENCE = re.compile(r"[^.!?\n]+")
_WORD = re.compile(r"[a-z][a-z'-]{2,}")
#: Words that name no party.
_STOP = frozenset(
    "the and each all any our your their his her its this that these those with from into onto upon "
    "please thanks thank you also set sets discovery defendant defendants plaintiff plaintiffs party parties "
    "propound propounded prepare draft serve send them him who what when only just both too either".split()
)
#: Where the earlier request's words are kept (``record``), so a new party is told
#: from a known one. A row written before it has none: its files' names are read.
COLUMN_SQL = "ALTER TABLE drafting_jobs ADD COLUMN request_words TEXT"
MAX_WORDS = 4000


def ensure(conn: sqlite3.Connection) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(drafting_jobs)")}
    if "request_words" not in cols:
        conn.execute(COLUMN_SQL)


def record(conn: sqlite3.Connection, job_id: str, text: str) -> None:
    """The request's words on its row, in the submit's own transaction."""
    conn.execute("UPDATE drafting_jobs SET request_words=? WHERE id=?", (str(text)[:MAX_WORDS], job_id))


def _words(text: str) -> set[str]:
    return set(_WORD.findall(str(text).lower())) - _STOP


def known_words(row: dict[str, Any]) -> set[str]:
    """The earlier job's request and its filed files' names."""
    out = _words(row.get("request_words") or "")
    for f in _files(row):
        if isinstance(f, dict):
            out |= _words(f.get("name") or "")
    return out


def _documents(sentence: str) -> list[tuple[int, int]]:
    """Where the sentence names a document: each set mention, and discovery named as a whole outside one."""
    named = [(m.start, m.end) for m in set_names.mentions(sentence)]
    general = [m.span() for m in _GENERAL.finditer(sentence) if not any(a <= m.start() < b for a, b in named)]
    return sorted({*named, *general})


def _cued(sentence: str, docs: list[tuple[int, int]]) -> bool:
    """A cue word with a document named within the words after it."""
    for cue in _CUE.finditer(sentence):
        window = re.match(rf"(?:\W+\w+){{0,{_CUE_WORDS}}}", sentence[cue.end() :])
        reach = cue.end() + (window.end() if window else 0)
        if any(cue.end() < a < reach for a, _b in docs):
            return True
    return False


def _names_item(text: str) -> bool:
    if _ITEM_NO.search(text):
        return True
    return any(_AFTER_SET.match(text, m.end) for m in set_names.mentions(text))


def _set_never_filed(text: str, prior_rows: list[dict[str, Any]]) -> bool:
    """The email asks for a kind of set no delivery filed (named outside any negated clause), and names no set
    one did nor an item number. Only against
    rows that filed something: an email to a job that has filed nothing yet (its question's answer) names
    no set "never filed"."""
    filed_rows = [r for r in prior_rows if _files(r)]
    if not filed_rows:
        return False
    filed = set().union(*map(revise_units.filed_kinds, filed_rows))
    # Only a set the email asks for counts: one it names in a negated or refusing clause ("No FROGs this time",
    # "we already served form interrogatories") asks for nothing (records_contract.set_clauses ``asserted``).
    said = {m.set_type for m in set_clauses.asserted(text)}
    return bool(said - filed) and not said & filed and not _names_item(text)


def _files(row: dict[str, Any]) -> list[Any]:
    try:
        return list((json.loads(row.get("delivery_json") or "{}") or {}).get("files") or [])
    except (TypeError, ValueError):
        return []


def _made(before: str) -> bool:
    """The last verb before a document is not a change verb: one that makes papers (send, prepare, draft,
    propound, serve), or none ("We need sets of discovery to the school district")."""
    verbs = list(_VERB.finditer(before))
    return not verbs or verbs[-1].group("make") is not None


def asks_new(text: str, prior_rows: list[dict[str, Any]]) -> bool:
    """True when ``text`` asks for documents the earlier jobs did not cover."""
    if _set_never_filed(str(text), prior_rows):
        return True
    known: set[str] = set()
    for row in prior_rows:
        known |= known_words(row)
    for sentence in _SENTENCE.findall(str(text)):
        docs = _documents(sentence)
        if _cued(sentence, docs) and not _CHANGE.search(sentence):
            return True
        for start, end in docs:
            if not _made(sentence[:start]):
                continue  # "correct all of the discovery to reflect that": what the paper says, never a party
            m = _PARTY_AFTER.match(sentence, end)
            if m is None:
                continue
            name = _PARTY_END.split(m.group(1), maxsplit=1)[0]
            if _QUANTITY.match(name):
                continue  # "cut the specials to the most important 120125": a number, never a party
            party = _words(name)
            if party and not party <= known:
                return True
    return False


__all__ = ["asks_new", "ensure", "known_words", "record"]
