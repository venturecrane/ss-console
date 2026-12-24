"""What a file of each document class is called, and the readers every judge of a firm's
file shares: its paragraphs, a person named in it. Pure: no I/O.

The one home of the class rules (``hunt.RULES`` re-exports them): the hunt for a
base (``hunt``) and the choice of a firm's own finished papers for its Document
Library (``own_papers``) read the same rules.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass

from lxml import etree

from .base import DOCUMENT, W

#: The last paragraphs of a paper, where its signature is.
SIGNATURE_LINES = 15


@dataclass(frozen=True)
class ClassRule:
    """``names``: what a file of the class is called; ``not_names``: what also matches
    and is something else; ``words``: the band of a real one's length; ``signed``:
    a paper of the class is signed by an attorney, so whose it is is read from the
    paper itself (``own_papers``), never from its matter."""

    names: re.Pattern[str]
    not_names: re.Pattern[str]
    words: tuple[int, int]
    signed: bool = False


RULES = {
    "mediation_brief": ClassRule(
        re.compile(r"(?i)mediat|settlement\s*conf|(?<![a-z])msc(?![a-z])"),
        re.compile(
            r"(?i)(?<![a-z])(notice|ntc|stip\w*|invoice|bill\w*|agreement|confirm\w*|order|mediators?|cv|bio|"
            r"fees?|email|letter|ltr|transcript|calendar\w*|conflict\w*|disclosure|attendance|checklist|"
            r"rules?|proposal|request|memo|memorandum|deposit|payment|receipt)(?![a-z])"
        ),
        (1500, 15000),
        signed=True,
    ),
    "memo": ClassRule(
        # A firm's memo is not always called one: two that its administrator named by id
        # on 2026-09-21 are a "case summary" and a "liability analysis".
        re.compile(
            r"(?i)(?<![a-z])memo(randum)?s?(?![a-z])"
            r"|case[\s_-]*(evaluation|eval|analysis|assessment|review|strategy|summary|overview)"
            r"|liability[\s_-]*(analysis|assessment|evaluation|eval|review|summary|opinion|report)"
            r"|(legal|causation|damages|coverage)[\s_-]*analysis"
        ),
        re.compile(
            r"(?i)points?\s*(and|&)\s*auth|mediation[\s_-]*memorandum|(?<![a-z])(p\s*&\s*a|mpa|costs?|motion|opposition|oppo|reply|"
            r"demurrer|msj|understanding|mou|ex\s*parte|summary\s*judgment)(?![a-z])"
        ),
        (500, 12000),
    ),
    # California discovery, by the names a firm files it under (2026-11-09): special
    # and form interrogatories (SROG, FROG, "rogs"), requests for production (RFP,
    # RPD) and for admission (RFA), "Set One". A set is the firm's PROPOUNDED paper;
    # the same names with "responses" are the other kind, and opposing counsel's
    # sets score low on firm authorship and are refused by the headers check.
    "discovery_set": ClassRule(
        re.compile(
            r"(?i)interrogator|(?<![a-z])(s|f)?rogs?(?![a-z])|(?<![a-z])(srog|frog|rfa|rfp|rpd|rfpd)s?(?![a-z])"
            r"|requests?[\s_-]*(for|to)[\s_-]*(the[\s_-]*)?(production|admission|inspection)"
            r"|demand[\s_-]*for[\s_-]*(production|inspection)"
        ),
        re.compile(
            r"(?i)respon|answer|objection|verif|(?<![a-z])(resp|resps|motion|mtc|meet|confer|m&c|notice|ntc|pos|"
            r"proof|subpoena|deficien\w*|letter|ltr|email|stip\w*|order|ruling|transcript|separate|"
            r"invoice|bill\w*|extension|ext)(?![a-z])"
        ),
        (300, 20000),
        signed=True,
    ),
    "discovery_response": ClassRule(
        re.compile(
            r"(?i)^(?=.*(respon|(?<![a-z])resps?(?![a-z])|answers?[\s_-]*to|objections?[\s_-]*to))"
            r"(?=.*(interrogator|(?<![a-z])(s|f)?rogs?(?![a-z])|(?<![a-z])(srog|frog|rfa|rfp|rpd|rfpd)s?(?![a-z])"
            r"|request|production|admission|inspection|discovery|set[\s_-]*(one|two|three|four|five|\d)))"
        ),
        re.compile(
            r"(?i)(?<![a-z])(motion|mtc|meet|confer|m&c|notice|ntc|pos|proof|subpoena|deficien\w*|letter|ltr|"
            r"email|stip\w*|order|ruling|transcript|separate|invoice|bill\w*|extension|ext|opposition|oppo|reply)(?![a-z])"
        ),
        (300, 30000),
        signed=True,
    ),
    "depo_outline": ClassRule(
        re.compile(
            r"(?i)depo(sition)?s?[\s_-]*(of[\s_-]*\w+[\s_-]*)?(outline|questions|prep\w*|exam\w*|topics)"
            r"|(outline|questions)[\s_-]*(for|of)?[\s_-]*(the[\s_-]*)?depo"
        ),
        re.compile(
            r"(?i)(?<![a-z])(notice|ntc|amended|transcript|summary|summ|subpoena|errata|invoice|bill\w*|"
            r"confirm\w*|cancel\w*|letter|ltr|email|exhibits?|video\w*|reporter|pos|proof|stip\w*)(?![a-z])"
        ),
        (300, 20000),
    ),
    # A medical chronology by the general names a firm files one under (2026-12-21):
    # "Medical Chronology", "Med Chron", "Chrono", "Chronology of Treatment". A request
    # for one, its bill, its index or a records summary is something else.
    "medical_chronology": ClassRule(
        re.compile(r"(?i)(?<![a-z])chrono|(?<![a-z])chrons?(?![a-z])|(?<![a-z])med(ical)?[\s_-]*chron"),
        re.compile(
            r"(?i)(?<![a-z])(requests?|req|invoices?|bill\w*|letter|ltr|email|notice|ntc|summary|summ|index|"
            r"subpoena|authorization|auth|order)(?![a-z])"
        ),
        (300, 150000),
    ),
}


#: Why a library slot has no code rule here. Deciding what a paper IS and WHOSE it is
#: is judgment: a name rule for a new kind took the other side's letters and answers,
#: a court's OSC order and a memo "re Complaint" as ours (review of 2026-12-22). These
#: slots are judged by a reader (the keeper's reader pass, and the lead's
#: ``examples-find`` when a request finds none), never by a rule; a demand's two
#: variants because which variant a finished demand was is not on its paper.
JUDGED_BY_READER = "judged_by_reader"
UNRULED = {
    "demand_letter.pre_suit": "variant_not_read_from_paper",
    "demand_letter.litigation": "variant_not_read_from_paper",
    **{
        k: JUDGED_BY_READER
        for k in (
            "letter", "settlement_statement", "separate_statement", "motion_package", "minors_compromise",
            "trial_binder", "production_list", "pleadings_chart", "osc_response", "complaint", "cross_complaint",
            "answer", "declaration", "pleading_notes", "fee_agreement_addendum",
        )
    },
}  # fmt: skip


def classify(cls: str, name: str) -> bool:
    """The file's name says it is of the class."""
    rule = RULES[cls]
    return bool(rule.names.search(name)) and not rule.not_names.search(name)


def person(name: str) -> re.Pattern[str]:
    """A person by first and last name, "Chris" for "Christopher" and either way round,
    a middle initial allowed."""
    first, last = name.split()[0], name.split()[-1]
    return re.compile(rf"(?i)(?<![a-z]){re.escape(first[:4])}[a-z]*\.?\s+([a-z]\.?\s+)?{re.escape(last)}(?![a-z])")


def paragraphs(z: zipfile.ZipFile) -> list[str]:
    """A Word file's non-empty paragraphs, tables' included, in order."""
    body = etree.fromstring(z.read(DOCUMENT)).find(f"{W}body")
    lines = ("".join(t.text or "" for t in p.iter(f"{W}t")).strip() for p in body.iter(f"{W}p"))
    return [x for x in lines if x]


#: The names the hunt has always called these by.
_person = person
_paragraphs = paragraphs
