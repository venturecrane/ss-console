"""How the fact list's write check and the page check read a negation: its cue, its scope and its object.
$0, no I/O.

Ported from the old route (``runners/tasks/tasks/stages/visit_check_negation.py`` and the sentence, scope
and negated-object readers of ``visit_check_rules.py``), with both its readings: the fact list's (the
default, the old ``v1``) and the page check's (``page=True``: a list runs on to its last item, and a
negation counts when the sentence's label or the heading before it names the rest of its object). The pack may import only the standard library, ``document_deliverables.runs.api`` and itself, so this is a copy;
the parity test runs both on the same made-up text until the old route is removed.

* Lines. A printed line that ends without sentence punctuation runs on into the next when that line
  starts lowercase or with a comma or bracket, or when it ends in a comma or a word that cannot end a
  phrase ("no", "of", "and", "denies", ...) (``join_wrapped``).
* Cues. A FORWARD cue ("no", "not", "denies", "without", "never", "negative for", "ruled out", "r/o",
  "free of") negates what follows it; a BACKWARD cue ("none", "absent", "unremarkable", "negative" not
  before "for") negates its own comma part before it. "not limited to", "do not use", "no bill", "no
  charge", "not applicable" and "No." before a number are never cues.
* Scope (``spans``). A clause ends at a sentence end, ";", "but", "however" or "except"; it is cut into
  list items at commas, "and", "or", "nor" and "/". A forward cue negates the rest of its own item and
  runs on over the following items only while each is a noun-like finding (no state word, no subject,
  no finite verb). A list written with the cue repeated item by item is read item by item. A forward cue
  left with nothing after it at a sentence's end carries into the next sentence (``carried``).
* Object (``key``). An item's key is its clinical words (a body region, a sequela, a diagnosis, a drug, a
  symptom or exam finding, a word with a clinical suffix, ``terms``); with none, its content words less
  generic ones. A key word an OCR space split matches with the spaces taken out (``states``).
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Iterable

from packs.law_ca.chronology.facts import terms as T
from packs.law_ca.chronology.facts.numbers import CITES

NEGATION = frozenset("no not denies denied deny without negative none never absent unremarkable".split())
FORWARD = re.compile(
    r"(?i)(?<![\w/])(?:negative for|ruled? out|rules out|r/o|free of|denies|denied|deny|without|never|not|no)"
    r"(?![\w/])"
)
BACKWARD = re.compile(r"(?i)(?<![\w/])(?:none|absent|unremarkable|negative(?!\s+for\b))(?![\w/])")
#: Phrases that carry a cue word and negate nothing.
NOT_A_CUE = re.compile(
    r"(?i)(?<![\w/])(?:not limited to|do not use|no bill|no charge|not applicable|no\.(?=\s*\d))(?![\w/])"
)
_CLAUSE_END = re.compile(r"(?i);|\bbut\b|\bhowever\b|\bexcept\b")
_ITEM_SEP = re.compile(r"(?i),|\bor\b|\band\b|\bnor\b|/(?!o\b)")
#: An item opening with one of these is a state, not a finding: it ends a forward cue's run.
STATE = frozenset(
    """alert awake oriented pleasant cooperative comfortable conversant calm appropriate ambulatory ambulating well
    normal intact regular stable warm dry soft supple clear responsive attentive interactive nourished developed
    appearing healthy equal symmetric symmetrical reactive moist pink good fair independent able afebrile
    normocephalic atraumatic nontender non-tender oriented x3 aox3 a&o""".split()
)
#: Words skipped before an item's first word is read ("very pleasant").
INTENSIFIER = frozenset("very quite mildly somewhat slightly extremely fully generally".split())
SUBJECT = frozenset("patient pt she he they the her his this mother father client".split())
FINITE = frozenset(
    """reports reported states stated complains complained presents presented appears appeared seems has had have
    demonstrates demonstrated ambulates ambulated tolerated tolerates walks walked returns returned""".split()
)
_WORD = re.compile(r"[A-Za-z][A-Za-z\-&]*")
_STOP = frozenset(
    """the and for with was were are has had have his her their there this that these those any
    acute evidence signs sign significant obvious patient seen noted found identified present reported evident
    appreciated observed today also complaints complaint other further history from into onto upon per its
    who which while been being does did very more less some all new recent given""".split()
)
#: Content words that never key an object on their own.
GENERIC = frozenset(
    """use uses usage type kind amount level change changes episode episodes report problem problems issue issues
    item items unknown known product products thing things time current prior able""".split()
)
#: Symptom, exam-finding and social-history words not in the region, sequela or drug tables.
_CLINICAL = re.compile(
    r"(?i)^(?:pain\w*|ache\w*|aching|tender\w*|swell\w*|edema|bruis\w*|ecchymos\w*|deformit\w*|fractur\w*|"
    r"dislocat\w*|subluxat\w*|effusion\w*|hemorrhag\w*|bleed\w*|blood|hematoma\w*|conscious\w*|loc|distress|"
    r"fever\w*|febrile|chill\w*|nausea|vomit\w*|dizz\w*|numb\w*|tingl\w*|weak\w*|rash\w*|abrasion\w*|lacerat\w*|"
    r"cyanosis|clubbing|murmur\w*|rubs?|gallops?|wheez\w*|rales|rhonchi|crackles|crepitus|spasm\w*|stenosis|"
    r"herniat\w*|protrusion\w*|bulg\w*|impingement|tears?|torn|injur\w*|trauma\w*|abnormal\w*|mass|masses|"
    r"lesion\w*|adenopathy|lymphadenopathy|jvd|guarding|rebound|rigidity|seizure\w*|syncop\w*|vision|blur\w*|"
    r"diplopia|photophobia|confus\w*|amnesia|incontinen\w*|retention|breath|dyspnea|cough\w*|palpitation\w*|"
    r"allerg\w*|nkda|tobacco|smok\w*|alcohol|etoh|illicit|drugs?|vomitus|stiff\w*|spine|spinal|chest|"
    r"extremit\w*|muscle\w*|joint\w*|bone\w*|ligament\w*|tendon\w*|nerve\w*|disc|disk|cord|deficit\w*|"
    r"sensation|reflex\w*|strength|gait|limp\w*|instability|laxity|step-?off|shortening|rotation|infection\w*|"
    r"drainage|discharge|erythema|warmth|redness|bruit\w*|sob|cp|ha|hematuria|melena|pneumothorax|"
    r"contusion\w*|sprain\w*|strain\w*|whiplash|concuss\w*|radiculopath\w*|sciatica|"
    r"\w+(?:itis|osis|algia|opathy|emia|ectomy|otomy|plasty|oma|uria|rrhea|plegia|paresis))$"
)
#: What may follow a cue that carries into the next sentence ("Denies the following:").
_DANGLE = re.compile(r"(?i)(?:\W|\b(?:any|all|of|the|following|these)\b)*")
_END = re.compile(r"[.!?:;]\s*$")
_RUN_ON = frozenset("no not of and or with without for to the a an in denies denied negative nor".split())
#: The start of a part of the page that is no clinical note: its sentences are no negated findings.
NONCLINICAL_HEAD = re.compile(
    r"(?i)^\W*(?:(?:informed |general |treatment )?consent|authori[sz]ation|financial (?:policy|responsibility|"
    r"agreement)|assignment of benefits|insurance|billing|patient (?:education|instructions|rights)|"
    r"discharge instructions|after[- ]?visit summary|aftercare|care instructions|home care|hipaa|"
    r"notice of privacy|acknowledg\w*|release of (?:medical )?(?:information|records)|signature|"
    r"what to (?:do|expect)|when to (?:call|seek|return))\b"
)
CLINICAL_HEAD = re.compile(
    r"(?i)^\W*(?:chief complaint|cc|hpi|history of present illness|subjective|objective|assessment|impressions?|"
    r"diagnos[ie]s|physical exam\w*|exam\w*|review of systems|ros|vital signs|vitals|plan|findings|procedures?|"
    r"medical decision making|mdm|ed course|hospital course|progress note|social history|past medical history|"
    r"pmh|reason for (?:visit|referral)|indication|technique|result\w*|history)\b"
)
#: A sentence that tells the patient what to do, or a signer's statement.
INSTRUCTION = re.compile(
    r"(?i)^\W*(?:please\s+)?(?:do not|don'?t|never|avoid|you\b|if you|when you|call\b|return\b|seek\b|take\b|"
    r"go to\b|make an appointment|keep\b|apply\b|rest\b|follow up with\b)"
)
SIGNER = re.compile(
    r"(?i)^\W*i\s+(?:understand|authori[sz]e|agree|consent|acknowledge|certify|hereby|have (?:read|been))\b|\bhereby\b"
)
#: A diagnosis code's description: an ICD-10 injury code with its encounter letter ("S16.1XXA",
#: "S62.101A"; never a temperature "T98.6F"), an encounter or sequela phrase, or the word ICD.
#: Its words are the code's, never a finding.
CODE = re.compile(
    r"(?<![A-Za-z0-9])[A-Z]\d{2}\.[0-9X]{1,4}[ADS](?![A-Za-z0-9])|"
    r"(?i:\b(?:initial|subsequent) encounter\b|,\s*sequela\b|\bICD(?:-?(?:9|10)(?:-CM)?)?\b)"
)


# ---- lines and sentences ---------------------------------------------------------------
def join_wrapped(text: str) -> str:
    """Wrapped printed lines joined into the sentence they continue."""
    out: list[str] = []
    for line in (text or "").splitlines():
        s = line.strip()
        if out and out[-1].strip() and s and not _END.search(out[-1]) and not s.startswith("[") and (
            s[0].islower() or s[0] in ",(" or out[-1].rstrip().endswith(",")
            or (_WORD.findall(out[-1]) or [""])[-1].lower() in _RUN_ON
        ):  # fmt: skip
            out[-1] = out[-1].rstrip() + " " + s
        else:
            out.append(line)
    return "\n".join(out)


def mask(sentence: str) -> str:
    """The sentence with every not-a-cue phrase blanked (same length, so offsets hold)."""
    return NOT_A_CUE.sub(lambda m: " " * len(m.group(0)), sentence)


def _items(s: str, a: int, b: int) -> list[tuple[int, int]]:
    out, at = [], a
    for m in _ITEM_SEP.finditer(s, a, b):
        out.append((at, m.start()))
        at = m.end()
    return [*out, (at, b)]


def _clauses(s: str) -> list[tuple[int, int]]:
    out, at = [], 0
    for m in _CLAUSE_END.finditer(s):
        out.append((at, m.start()))
        at = m.end()
    return [*out, (at, len(s))]


def noun_like(item: str) -> bool:
    """A list item that may continue a forward cue's run: a finding, not a state or a clause."""
    words = [w.lower() for w in _WORD.findall(item)]
    while words and words[0] in INTENSIFIER:
        words = words[1:]
    if not words:
        return False
    first = words[0]
    if first in STATE or first.split("-")[0] in STATE or first in SUBJECT:
        return False
    return not any(w in FINITE for w in words)


def spans(sentence: str, backward: bool = True, *, page: bool = False) -> list[tuple[int, int]]:
    """The negated stretches of one sentence (the module's scope rule). The fact list's reading (the old
    route's ``v1``): the empty item of ", and" ends a cue's run, so a list's last item after it is not negated
    by the cue before it. The page check's (`page`): the run goes on to the list's last item."""
    s = mask(sentence)
    out: list[tuple[int, int]] = []
    for ca, cb in _clauses(s):
        active = per_item = False
        for a, b in _items(s, ca, cb):
            t = s[a:b]
            if page and not t.strip():  # between ", and" / ", or": the list runs on
                continue
            m = FORWARD.search(t)
            if m:
                at_start = not t[: m.start()].strip()
                per_item = at_start and active
                active = True
                out.append((a + m.end(), b))
                continue
            pm = BACKWARD.search(t) if backward else None
            if pm:
                out.append((a, a + pm.start()))
                active = per_item = False
                continue
            if active and not per_item and noun_like(t):
                out.append((a, b))
                continue
            active = per_item = False
    return [(a, b) for a, b in out if s[a:b].strip()]


def dangling(sentence: str) -> bool:
    """A forward cue with nothing after it ("Denies:"): it carries into the next sentence."""
    ms = list(FORWARD.finditer(mask(sentence)))
    return bool(ms) and bool(_DANGLE.fullmatch(sentence[ms[-1].end() :]))


def carried(sents: list[str]) -> list[str]:
    """`sents` with a dangling cue carried into the sentence after it."""
    out = list(sents)
    for i in range(len(out) - 1):
        if dangling(out[i]):
            out[i + 1] = "no " + out[i + 1]
    return out


# ---- objects --------------------------------------------------------------------------
def stem(w: str) -> str:
    w = w.lower()
    if len(w) > 4 and w.endswith("es") and not w.endswith("ses"):
        return w[:-2] if w[-3] in "hsxz" else w[:-1]
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def content(text: str, n: int | None = None) -> list[str]:
    out = [stem(w) for w in re.findall(r"[A-Za-z][A-Za-z\-]+", text)
           if len(w) >= 3 and w.lower() not in _STOP and w.lower() not in NEGATION]  # fmt: skip
    return out[:n] if n else out


@lru_cache(maxsize=1)
def _tables() -> tuple[re.Pattern[str], frozenset[str]]:
    """Every body-region, sequela and unrelated-reason word of ``terms``, and the drug names."""
    words = "|".join(f"(?:{w})" for w in T.WORDS)
    return re.compile(rf"(?i)^(?:{words})$"), T.drugs()


def clinical_word(w: str) -> bool:
    tables, drugs = _tables()
    lw = w.lower()
    return any(bool(_CLINICAL.match(x) or tables.match(x)) or x in drugs for x in {lw, stem(lw)})


def key(item: str) -> tuple[str, ...]:
    """The words that name an object: its clinical words, else its non-generic content words."""
    raw = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]+", item) if w.lower() not in NEGATION]
    clin = [stem(w) for w in raw if clinical_word(w)]
    if clin:
        return tuple(dict.fromkeys(clin))
    return tuple(dict.fromkeys(w for w in content(item) if w not in GENERIC))


def negated_text(sentence: str, *, page: bool = False) -> str:
    return " ".join(sentence[a:b] for a, b in spans(sentence, page=page))


def _squash(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def states(objs: tuple[str, ...], neg_text: str) -> bool:
    """Every key word inside the negated text, by word or with OCR spaces taken out."""
    words = set(content(neg_text)) | {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]+", neg_text)}
    flat = _squash(neg_text)
    return all(w in words or (len(w) >= 3 and w.replace("-", "") in flat) for w in objs)


def sentences(text: str) -> list[str]:
    """Sentences, wrapped printed lines joined first (``join_wrapped``)."""
    t = join_wrapped(CITES.sub(" ", text or ""))
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", t) if s.strip()]


#: A sentence's label ("Eyes: negative for itching"): the place its findings belong to.
_LABEL = re.compile(r"^\s*([A-Za-z][A-Za-z /&()-]{0,40}):")
#: A heading line on its own ("EYES:").
HEADING = re.compile(r"^\s*[A-Za-z][A-Za-z /&()-]{1,60}:\s*$")


def _place(sents: list[str], j: int) -> str:
    """Sentence `j`'s label, and the heading line just before it ("EYES:")."""
    m = _LABEL.match(sents[j])
    heading = sents[j - 1] if j and HEADING.match(sents[j - 1]) else ""
    return f"{m.group(1) if m else ''} {heading}"


def negated_in(objs: tuple[str, ...], text: str, *, page: bool = False) -> bool:
    """One sentence of `text` (a dangling cue carried) negates every key word of `objs`; or, in the page
    check's reading (`page`), negates some of them and names the rest in its label or the heading just before
    it ("No eye itching" is "Eyes: negative for redness and itching")."""
    sents = carried(sentences(text))
    if not page:
        return any(states(objs, negated_text(s)) for s in sents)
    for j, s in enumerate(sents):
        neg = negated_text(s, page=True)
        inside = tuple(w for w in objs if states((w,), neg))
        rest = tuple(w for w in objs if w not in inside)
        if inside and (not rest or states(rest, _place(sents, j))):
            return True
    return not objs and bool(sents)


def parts(sentence: str, *, page: bool = False) -> list[tuple[str, bool]]:
    """The sentence as (text, inside a negation's scope) segments (``spans``' `page`)."""
    out, at = [], 0
    for a, b in spans(sentence, page=page):
        out += [(sentence[at:a], False), (sentence[a:b], True)]
        at = b
    return [*out, (sentence[at:], False)]


def only_negated(word: str, text: str) -> bool:
    """`text` states `word`, and every time inside a negation's scope (the page check's reading)."""
    seen = False
    for s in carried(sentences(text)):
        for seg, neg in parts(s, page=True):
            if word in content(seg):
                if not neg:
                    return False
                seen = True
    return seen


def is_clinical(objs: tuple[str, ...]) -> bool:
    return any(clinical_word(w) for w in objs)


def objects(sentence: str, backward: bool = True) -> list[tuple[str, ...]]:
    """The key of each negated item of the sentence (forward cues; backward ones too when asked)."""
    out: list[tuple[str, ...]] = []
    for a, b in spans(sentence, backward, page=True):
        for ia, ib in _items(sentence, a, b):
            k = key(sentence[ia:ib])
            if k and k not in out:
                out.append(k)
    return out


# ---- coverage regions ----------------------------------------------------------------
def clinical_lines(lines: Iterable[str]) -> list[list[str]]:
    """Runs of lines outside a consent, financial or patient-education part of the page."""
    runs: list[list[str]] = [[]]
    clinical = True
    for line in lines:
        s = line.strip()
        if len(s) <= 80 and NONCLINICAL_HEAD.match(s):
            clinical = False
        elif len(s) <= 80 and CLINICAL_HEAD.match(s):
            clinical = True
        if clinical:
            runs[-1].append(line)
        elif runs[-1]:
            runs.append([])
    return [r for r in runs if r]


def counted_sentence(sentence: str) -> bool:
    """A sentence read for findings: no instruction to the patient, no signer's
    statement, no diagnosis code's description (``CODE``)."""
    return not INSTRUCTION.match(sentence) and not SIGNER.search(sentence) and not CODE.search(sentence)


__all__ = ["BACKWARD", "CODE", "FORWARD", "NEGATION", "carried", "clinical_lines", "clinical_word", "content",
           "counted_sentence", "is_clinical", "key", "negated_in", "objects", "only_negated", "parts", "sentences",
           "stem"]  # fmt: skip
