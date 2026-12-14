"""May an email in a filed draft's thread ask for NEW documents? The broker's first cut (2026-11-24; 2026-12-13)

An attorney's thread holds both kinds of email: a change to what was filed
("the interrogatories need follow-up questions") and a request for more ("Please
also prepare sets of discovery to the middle school and school district"). The
first revises the filed documents (or is SMD's, ``drafting_route``); the second
is a new job, and must never be held for SMD or carried into a draft already
running.

A FIRST CUT, NOT A DECISION (2026-12-13, the two-read design of #4611). What a
reply means is no longer decided here. A reply this cut lets through becomes a
discovery job of its own that carries the delivery it replied to (``reply_of``),
and that job's first step, two blind reads (packs/law_ca/documents/reply_read.py),
decides whether it asks for new sets, changes filed ones, both or neither; a
change comes back to the revision of that delivery (``drafting_hand_back``),
and a reply that asks nothing ends quietly. So this cut errs toward letting a
reply through: letting one through by mistake costs the reply step's reads only.
It never reads a negation ("No FROGs this time" goes through, and the reads say
it asks for nothing), and every set name is read with the thread's own party
names skipped ("SI Trucking" names no special interrogatories). Read by code
from the request's own words, never by the model:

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
  names a kind of set no delivery there filed, whatever else it says ("Thanks.
  Please also do FROGs to both", "Can you add form rogs to these?", "Fix RFA 5.
  Also prepare FROGs for him.", "No FROGs this time").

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

from records_contract import set_names

from . import drafting_reply_facts as reply_facts, drafting_revise_units as revise_units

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
#: Where a party's name ends: the clause after it says what to do, not who.
_PARTY_END = re.compile(
    r",|\b(?:so|that|because|with|which|who|whom|to|for|per|by|about|regarding|including|asking|on|in|is|are|was|"
    r"were|should|need|needs|must|please|again)\b",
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
#: The class whose replies are read by their own job's reply step (packs/law_ca/documents/reply_read.py).
REPLY_READ_CLASS = "discovery_set"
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


def _documents(sentence: str, names: list[str]) -> list[tuple[int, int]]:
    """Where the sentence names a document: each set mention, and discovery named as a whole outside one."""
    named = [(m.start, m.end) for m in set_names.mentions(sentence, names)]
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


def _set_never_filed(text: str, prior_rows: list[dict[str, Any]], names: list[str]) -> bool:
    """The email names a kind of set no delivery filed. Only against rows that filed something: an email to a
    job that has filed nothing yet (its question's answer) names no set "never filed".

    A reply to filed PROPOUNDED sets goes through on that alone, whatever else it says ("Fix RFA 5. Also prepare
    FROGs for him.", "No FROGs this time"): its own job's reply step reads what it asks (drafting_route
    ``FreshReply``). A reply to any other class, which has no reply step, counts only a set named in a sentence
    that asks for no change (``_CHANGE``: "Please correct the SROG based on the RFA we served" changes papers),
    and also names neither a set it filed nor an item ("Please revise the form interrogatory responses, based on
    the amended RFA responses" changes the form responses). Neither reads a negation."""
    filed_rows = [r for r in prior_rows if _files(r)]
    if not filed_rows:
        return False
    filed = set().union(*(revise_units.filed_kinds(r, names) for r in filed_rows))
    said = {m.set_type for m in set_names.mentions(text, names)}
    if all(r.get("document_class") == REPLY_READ_CLASS for r in filed_rows):
        return bool(said - filed)
    asked = {
        m.set_type for st in _SENTENCE.findall(text) if not _CHANGE.search(st) for m in set_names.mentions(st, names)
    }
    return bool(asked - filed) and not said & filed and not set_names.items(text, names)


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
    """True when ``text`` may ask for documents the earlier jobs did not cover (the first cut: the reply step
    decides)."""
    names = reply_facts.names(prior_rows)  # a party's name is never a set ("SI Trucking")
    if _set_never_filed(str(text), prior_rows, names):
        return True
    known: set[str] = set()
    for row in prior_rows:
        known |= known_words(row)
    for sentence in _SENTENCE.findall(str(text)):
        docs = _documents(sentence, names)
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
