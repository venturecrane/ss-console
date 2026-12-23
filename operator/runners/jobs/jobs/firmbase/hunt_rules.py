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
    paper itself (``own_papers``), never from its matter; ``caption``: a signed
    paper's attorney block at its top names whose it is (a pleading's), read when
    its signature names nobody of the roster. A letter's top is its letterhead or
    its addressee, which name others: its signature alone decides."""

    names: re.Pattern[str]
    not_names: re.Pattern[str]
    words: tuple[int, int]
    signed: bool = False
    caption: bool = True


#: What else a file of a filed paper's name may be: its service, the papers around
#: it, the email or letter that sent it, and the firm's bills.
_OTHER = r"notice|ntc|proof|pos|letter|ltr|email|invoice|bill\w*|stip\w*|transcript|calendar\w*|subpoena"
#: The same, less a notice: a motion is filed as its "Notice of Motion and Motion".
_PAPERS = r"proof|pos|letter|ltr|email|invoice|bill\w*|stip\w*|transcript|calendar\w*|subpoena"
#: And for a pleading, the court's papers and the motions made against it.
_FILINGS = (
    r"demurrer\w*|motions?|mtn|strike|opposition|oppo|reply|summons|cover[\s_-]*sheet|cm[\s_-]*-?[\s_-]*010|"
    r"order|ruling|dismissal|request|served|service|" + _OTHER
)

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
    # Every other slot of the registry (2026-12-22): the workspace's lead lays out any
    # kind, so each needs its rule or it starts empty forever (own_papers.kinds). A
    # court filing names its attorney in its caption; the other side's names only
    # theirs, and is skipped (no_roster_signer). A pleadings chart and the documents
    # SMD makes for the firm's own use are the matter's attorney's.
    "complaint": ClassRule(
        re.compile(r"(?i)(?<![a-z])(complaint|compl|cmplt)s?(?![a-z])"),
        re.compile(
            r"(?i)cross|(?<![a-z])xc(?![a-z])|(?<![a-z])(answer\w*|general[\s_-]*denial|" + _FILINGS + r")(?![a-z])"
        ),
        (250, 40000),
        signed=True,
    ),
    "cross_complaint": ClassRule(
        re.compile(r"(?i)cross[\s_-]*(complaint|compl|cmplt)s?|(?<![a-z])xc(?![a-z])"),
        re.compile(r"(?i)(?<![a-z])(answer\w*|general[\s_-]*denial|" + _FILINGS + r")(?![a-z])"),
        (250, 40000),
        signed=True,
    ),
    # An answer to a complaint or a cross-complaint; answers to discovery are a response.
    "answer": ClassRule(
        re.compile(r"(?i)(?<![a-z])answers?(?![a-z])|general[\s_-]*denial"),
        re.compile(
            r"(?i)interrogator|request|production|admission|inspection|discovery|respon|verif|"
            r"set[\s_-]*(one|two|three|four|five|\d)|(?<![a-z])((s|f)?rogs?|srog|frog|rfa|rfp|rpd|rfpd|"
            + _FILINGS
            + r")s?(?![a-z])"
        ),
        (150, 40000),
        signed=True,
    ),
    # A motion and its papers: notice and points and authorities, a demurrer, an
    # opposition or reply to one. Its separate statement, declarations and order are not.
    "motion_package": ClassRule(
        re.compile(
            r"(?i)(?<![a-z])(motions?|mtn|mtc|msj|msa|mils?|demurrers?|oppositions?|oppo|mpa)(?![a-z])"
            r"|points?[\s_-]*(and|&)[\s_-]*auth"
        ),
        re.compile(
            r"(?i)separate[\s_-]*(statement|stmt)|(?<![a-z])osc(?![a-z])|show[\s_-]*cause|"
            r"notice[\s_-]*of[\s_-]*(ruling|entry|hearing|continuance|unavailab\w*|withdraw\w*)|"
            r"(?<![a-z])(decl\w*|exhibits?|proposed|minutes?|tentative|ruling|order|" + _PAPERS + r")(?![a-z])"
        ),
        (400, 40000),
        signed=True,
    ),
    "separate_statement": ClassRule(
        re.compile(r"(?i)separate[\s_-]*(statement|stmt)|(?<![a-z])sep[\s_-]*stmt"),
        re.compile(r"(?i)(?<![a-z])(order|ruling|minutes?|" + _OTHER + r")(?![a-z])"),
        (200, 80000),
        signed=True,
    ),
    # A response to an Order to Show Cause: the court's order itself names no response.
    "osc_response": ClassRule(
        re.compile(
            r"(?i)^(?=.*((?<![a-z])osc(?![a-z])|order[\s_-]*to[\s_-]*show[\s_-]*cause))"
            r"(?=.*(respon|reply|opposition|oppo|decl|statement|brief|(?<![a-z])re(?![a-z])))"
        ),
        re.compile(r"(?i)(?<![a-z])(minutes?|tentative|ruling|proposed|" + _OTHER + r")(?![a-z])"),
        (100, 20000),
        signed=True,
    ),
    "minors_compromise": ClassRule(
        re.compile(
            r"(?i)minor'?s?[\s_-]*compromise|compromise[\s_-]*(of|for)[\s_-]*(a[\s_-]*)?(minor|disputed)"
            r"|(?<![a-z])mc[\s_-]*-?[\s_-]*350(?![0-9])|petition[\s_-]*(to|for)[\s_-]*approv\w*[\s_-]*compromise"
        ),
        re.compile(r"(?i)(?<![a-z])(order|ruling|minutes?|tentative|" + _OTHER + r")(?![a-z])"),
        (150, 30000),
        signed=True,
    ),
    "letter": ClassRule(
        re.compile(r"(?i)(?<![a-z])(letters?|ltrs?)(?![a-z])|correspondence"),
        re.compile(
            r"(?i)demand|(?<![a-z])(rep|representation|retainer|engagement|fax|cover|hipaa|authorization|auth|"
            r"lien|invoice|bill\w*|email|template|form|chrono\w*|chron)(?![a-z])"
        ),
        (80, 6000),
        signed=True,
        caption=False,
    ),
    "settlement_statement": ClassRule(
        re.compile(
            r"(?i)settlement[\s_-]*(statement|stmt|breakdown|sheet|summary)|closing[\s_-]*statement"
            r"|(disbursement|distribution)[\s_-]*(statement|sheet|breakdown)"
        ),
        re.compile(r"(?i)(?<![a-z])(conference|msc|brief|agreement|release|request|" + _OTHER + r")(?![a-z])"),
        (30, 8000),
    ),
    "pleadings_chart": ClassRule(
        re.compile(
            r"(?i)pleadings?[\s_-]*(and[\s_-]*part(y|ies)[\s_-]*)?(chart|table|summary|index)|part(y|ies)[\s_-]*chart"
        ),
        re.compile(r"(?i)(?<![a-z])(" + _OTHER + r")(?![a-z])"),
        (50, 40000),
    ),
    "production_list": ClassRule(
        re.compile(
            r"(?i)production[\s_-]*(list|log|index|tracker|chart)|bates[\s_-]*(index|log|list)|documents?[\s_-]*produced"
        ),
        re.compile(r"(?i)request|(?<![a-z])(rfp|rpd|respon\w*|motion|" + _OTHER + r")(?![a-z])"),
        (30, 150000),
    ),
    "trial_binder": ClassRule(
        re.compile(r"(?i)trial[\s_-]*(binder|notebook)"),
        re.compile(r"(?i)(?<![a-z])(" + _OTHER + r")(?![a-z])"),
        (100, 150000),
    ),
}

#: The slots of the registry no rule here reads, each with why (``own_papers.kinds``;
#: the keeper's ``STOCKUNRULED`` line). A demand's slot is its variant's, and which
#: variant a finished demand was is the matter's state when it went out
#: (``jobs/demand/firm.py`` ``litigation_phrases``), not anything its file says.
UNRULED = {
    "demand_letter.pre_suit": "variant_not_read_from_paper",
    "demand_letter.litigation": "variant_not_read_from_paper",
}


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
