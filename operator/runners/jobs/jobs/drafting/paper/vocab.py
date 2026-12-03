"""The vertical's words (design.md section 1, row (a)): what a California PI
discovery paper calls its item labels, its section titles and its types.

These are the jurisdiction's words, the same for every firm in it. How a firm
MARKS them in Word (a heading style, a bold-only line, a caps line, Word's own
numbering) is never written here: the reader tries its generic detectors for
that, and slice 2 learns which one each firm uses.
"""

from __future__ import annotations

import re

#: Item label words, longest first so "REQUEST FOR PRODUCTION" wins over "REQUEST".
#: Every label the Operator's own renderer styles as an item label
#: (``docx_classes._DISCOVERY_LABEL``: the plurals, "REQUEST FOR INSPECTION",
#: "INSPECTION DEMAND") is here, so a paper the Operator rendered reads.
LABELS = (
    "SPECIAL INTERROGATORIES",
    "SPECIAL INTERROGATORY",
    "SPECIALLY PREPARED INTERROGATORIES",
    "SPECIALLY PREPARED INTERROGATORY",
    "REQUEST FOR IDENTIFICATION AND PRODUCTION OF DOCUMENTS",
    "REQUEST FOR IDENTIFICATION AND PRODUCTION",
    "REQUESTS FOR PRODUCTION OF DOCUMENTS",
    "REQUEST FOR PRODUCTION OF DOCUMENTS",
    "REQUESTS FOR PRODUCTION",
    "REQUEST FOR PRODUCTION",
    "REQUESTS FOR INSPECTION",
    "REQUEST FOR INSPECTION",
    "DEMANDS FOR PRODUCTION",
    "DEMAND FOR PRODUCTION",
    "DEMANDS FOR INSPECTION",
    "DEMAND FOR INSPECTION",
    "INSPECTION DEMANDS",
    "INSPECTION DEMAND",
    "REQUESTS FOR ADMISSION",
    "REQUEST FOR ADMISSION",
    "INTERROGATORY",
    "REQUEST",
    "DEMAND",
)
#: A plural label word ("SPECIAL INTERROGATORIES") labels one item only with a
#: singular "NO."; "Special Interrogatories Nos. 3 through 5 seek ..." is a
#: sentence about several requests, never an item.
_PLURAL = re.compile(r"\b(?:INTERROGATORIES|REQUESTS|DEMANDS)\b")


def _alt(words: tuple[str, ...]) -> str:
    out = []
    for w in words:
        pat = w.replace(" ", r"\s+")
        out.append(pat + r"(?=\s+NO(?!S))" if _PLURAL.search(w) else pat)
    return "|".join(out)


_LABEL_ALT = _alt(LABELS)
#: "SPECIAL INTERROGATORY NO. 4:" at the start of a block. A decimal number
#: ("FORM INTERROGATORY NO. 2.1") is not an item label here.
LABEL = re.compile(rf"(?i)^[^\w]*({_LABEL_ALT})\s+NOS?\.?\s*(\d+)(?![.\d]*\d)\s*[:.]?")
#: "RESPONSE TO SPECIAL INTERROGATORY NO. 4:" (also supplemental, amended, further).
RESPONSE = re.compile(
    rf"(?i)^[^\w]*(?:(?:SUPPLEMENTAL|AMENDED|FURTHER|VERIFIED)\s+)*RESPONSES?\s+TO\s+({_LABEL_ALT})\s+NOS?\.?\s*(\d+)"
)
#: Any response heading, whatever its label words ("RESPONSE TO <words> NO. 4"):
#: not a reading, only a test that a paper answers numbered requests.
ANY_RESPONSE = re.compile(
    r"(?i)^[^\w]*(?:(?:SUPPLEMENTAL|AMENDED|FURTHER|VERIFIED)\s+)*RESPONSES?\s+TO\s+[^\W\d][\w\s]*?\s+NOS?\.?\s*\d"
)
#: A form interrogatory's dotted label, "FORM INTERROGATORY NO. 2.1:" (or a bare
#: "INTERROGATORY NO. 1.1" under a form title): section, then subpart. The
#: reader looks for it only where no whole-number label is found, so a paper
#: numbered 1..n reads exactly as it does without it.
_DOTTED_ALT = _alt(("FORM INTERROGATORIES", "FORM INTERROGATORY")) + "|" + _LABEL_ALT
DOTTED_LABEL = re.compile(rf"(?i)^[^\w]*({_DOTTED_ALT})\s+NOS?\.?\s*(\d+)\.(\d+)(?![.\d]*\d)\s*[:.]?")
#: "RESPONSE TO FORM INTERROGATORY NO. 2.1:", the heading under a dotted item.
DOTTED_RESPONSE = re.compile(
    rf"(?i)^[^\w]*(?:(?:SUPPLEMENTAL|AMENDED|FURTHER|VERIFIED)\s+)*RESPONSES?\s+TO\s+({_DOTTED_ALT})"
    r"\s+NOS?\.?\s*(\d+)\.(\d+)"
)

#: Section titles by region. A block is a title when one of the reader's title
#: detectors marks it AND its text (punctuation and "SET ONE"-style tails
#: aside) starts with one of these.
TITLES: dict[str, tuple[str, ...]] = {
    "definitions": ("DEFINITIONS", "DEFINITION OF TERMS"),
    "instructions": ("INSTRUCTIONS", "GENERAL INSTRUCTIONS"),
    "front": ("PRELIMINARY STATEMENT", "GENERAL OBJECTIONS", "INTRODUCTION"),
    "declaration": ("DECLARATION FOR ADDITIONAL DISCOVERY", "DECLARATION OF", "DECLARATION"),
    "verification": ("VERIFICATION",),
    "index": ("INDEX OF EXHIBITS", "EXHIBIT INDEX", "INDEX OF DOCUMENTS"),
    "service": ("PROOF OF SERVICE", "CERTIFICATE OF SERVICE"),
    "notes": (
        "NOTES FOR THE ATTORNEY",
        "NOTES FOR ATTORNEY",
        "ATTORNEY NOTES",
        "NOTES TO ATTORNEY",
        "NOTES TO THE ATTORNEY",
        "DRAFTING NOTES",
    ),
}
#: The regions that come after the items; each runs to the next one's title.
ATTACHMENTS = ("declaration", "verification", "index", "service", "notes")
FRONT = ("definitions", "instructions", "front")

#: The identification block's lines.
IDENT = re.compile(r"(?i)^\W*(PROPOUNDING\s+PARTY|RESPONDING\s+PARTY|ASKING\s+PARTY|SET\s+(?:NO\.?|NUMBER)\s*:?)")
SET_NUMBER = re.compile(r"(?i)^\W*SET\s+(?:NO\.?|NUMBER)\s*:?\s*([A-Z]+|\d+)")
_WORD_NUMBERS = ("ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN")

#: The closing's own lines: the date line and the signature lines.
CLOSING = re.compile(r"(?i)^\W*(DATED|DATE:|RESPECTFULLY\s+SUBMITTED|BY:|/s/)")
#: A block a closing may hold besides the date and signature lines: short.
CLOSING_MAX_WORDS = 14

#: Types by the words of the title.
TYPES = (
    ("special_interrogatories", ("SPECIAL INTERROGATOR", "SPECIALLY PREPARED INTERROGATOR")),
    ("form_interrogatories", ("FORM INTERROGATOR",)),
    (
        "requests_for_production",
        (
            "REQUEST FOR PRODUCTION",
            "REQUESTS FOR PRODUCTION",
            "IDENTIFICATION AND PRODUCTION",
            "DEMAND FOR",
            "DEMANDS FOR",
        ),
    ),
    ("requests_for_admission", ("REQUEST FOR ADMISSION", "REQUESTS FOR ADMISSION")),
)
#: A label word to its type, for a paper whose title does not say.
LABEL_TYPES = {
    "SPECIAL INTERROGATORIES": "special_interrogatories",
    "SPECIAL INTERROGATORY": "special_interrogatories",
    "SPECIALLY PREPARED INTERROGATORIES": "special_interrogatories",
    "SPECIALLY PREPARED INTERROGATORY": "special_interrogatories",
    "INTERROGATORY": "special_interrogatories",
    "REQUEST FOR IDENTIFICATION AND PRODUCTION OF DOCUMENTS": "requests_for_production",
    "REQUEST FOR IDENTIFICATION AND PRODUCTION": "requests_for_production",
    "REQUESTS FOR PRODUCTION OF DOCUMENTS": "requests_for_production",
    "REQUEST FOR PRODUCTION OF DOCUMENTS": "requests_for_production",
    "REQUESTS FOR PRODUCTION": "requests_for_production",
    "REQUEST FOR PRODUCTION": "requests_for_production",
    "REQUESTS FOR INSPECTION": "requests_for_production",
    "REQUEST FOR INSPECTION": "requests_for_production",
    "DEMANDS FOR PRODUCTION": "requests_for_production",
    "DEMAND FOR PRODUCTION": "requests_for_production",
    "DEMANDS FOR INSPECTION": "requests_for_production",
    "DEMAND FOR INSPECTION": "requests_for_production",
    "INSPECTION DEMANDS": "requests_for_production",
    "INSPECTION DEMAND": "requests_for_production",
    "REQUESTS FOR ADMISSION": "requests_for_admission",
    "REQUEST FOR ADMISSION": "requests_for_admission",
    "DEMAND": "requests_for_production",
    "FORM INTERROGATORIES": "form_interrogatories",
    "FORM INTERROGATORY": "form_interrogatories",
}
#: Labels that name no type ("REQUEST NO. 4", "INTERROGATORY NO. 4"): the
#: paper's type comes from its title.
GENERIC_LABELS = {"REQUEST", "INTERROGATORY"}
#: A title naming a paper that answers only some items (the challenged ones).
PARTIAL = re.compile(r"(?i)\b(AMENDED|SUPPLEMENTAL)\b")


def norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text).upper().split())


# ---- the one objection reader -------------------------------------------------------------
# A response's sentences divide into objections, the transition into the
# answer, and the answer. These patterns are the only reader of that division:
# the paper readers (``read``, ``responses``), the rules stage's parts and makers
# (``rulebook.parts``, which re-exports them) and the change check (``carry``).

#: A word that makes the subject an answer, never an objection's subject:
#: a negator ("does not object"), a lead-in ("Without waiving ..."), a verb.
_NOT_SUBJECT = (
    r"(?:not|no|never|without|subject|notwithstanding|will|shall|does|did|do|has|have|had|is|are|was|were"
    r"|can|cannot|may|would|should|could|must)"
)
#: The subject: one to eight words, commas allowed ("Responding Party, Example Co., objects").
_SUBJECT = rf"(?:(?!{_NOT_SUBJECT}\b)[\w.'&-]+,?\s+){{1,8}}?"
#: "To the extent this request seeks ..., " before the subject.
_EXTENT = r"(?:to\s+the\s+extent\b[^.]*?,\s+)?"
#: A sentence (or a block, by its first sentence) that is itself an objection:
#: "Objection(s) ...", or "[To the extent ..., ]<subject> [further|also] objects
#: ..." ("object" only after a plural subject: "Defendants object"). Never a
#: sentence that only uses the word ("a falling object struck her", "Without
#: waiving that objection, ...") and never a negated one ("does not object").
OBJECTION = re.compile(
    rf"(?i)^\W*(?:objections?\b|{_EXTENT}{_SUBJECT}(?:(?:further|also)\s+)?(?:objects\b|(?<=s )object\b))"
)
#: The words a transition from the objections to the answer opens with.
_LEAD_WORDS = (
    r"(?:without\s+waiving|subject\s+to(?:\s+and\s+without\s+waiving)?)"
    r"\s+(?:said|the\s+foregoing|the|these|those|that|its|all)\s+objections?"
)
#: A transition sentence on its own ("Without waiving said objections, Responding Party responds as follows:").
TRANSITION = re.compile(rf"(?i)^{_LEAD_WORDS}\b[^.]*?:?$")
#: Where a transition that runs into the answer in one sentence ends.
TRANS_LEAD = re.compile(rf"(?i)^({_LEAD_WORDS},?\s+\S+(?:\s+\S+)?\s+responds?\s+as\s+follows:?)\s+(?=\S)")
#: An answer sentence carried behind a transition and nothing else:
#: "Without waiving that objection, <answer>" (``rest`` the answer).
LEAD = re.compile(rf"(?i)^{_LEAD_WORDS},\s+(?:\S+(?:\s+\S+)?\s+responds?\s+as\s+follows:?\s+)?(?P<rest>\S.*)$")


def objects(text: str) -> bool:
    """``text`` opens with an objection (:data:`OBJECTION`)."""
    return bool(OBJECTION.match(" ".join(text.split())))


def transition(text: str) -> bool:
    """``text`` is a transition, on its own or running into the answer."""
    s = " ".join(text.split())
    return bool(TRANSITION.match(s) or TRANS_LEAD.match(s + " x"))


def lead_rest(text: str) -> str | None:
    """The answer behind a transition lead-in (:data:`LEAD`), or None."""
    m = LEAD.match(" ".join(text.split()))
    return m.group("rest") if m else None


def title_region(text: str) -> str | None:
    """The region a title's words name, or None."""
    t = norm(text)
    for region, words in TITLES.items():
        if any(t == w or t.startswith(w + " ") for w in words):
            return region
    return None


def set_number(text: str) -> int | None:
    m = SET_NUMBER.match(text)
    if not m:
        return None
    v = m.group(1).upper()
    return int(v) if v.isdigit() else (_WORD_NUMBERS.index(v) + 1 if v in _WORD_NUMBERS else None)


def label_word(raw: str) -> str:
    return " ".join(raw.upper().split())
