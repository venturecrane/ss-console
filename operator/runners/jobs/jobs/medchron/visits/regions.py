"""The code tables the relation rules read (``relation``): body regions, the
known sequelae of an injury, the closed list of unrelated reasons, and a
visit's own reason lines. $0, no model.

* ``REGIONS``: body-region words. The claim's regions are the regions its
  injury words name (``job.injuries``), plus those the diagnosis lines of a
  visit that prints the incident date name.
* ``SEQUELAE``: kinds of care that follow an injury wherever it is
  (headache after a concussion, therapy, injections, numbness, a fall from a
  changed gait, a wound, a clot, a drug's side effect, a surgery's follow-up).
  A reason line naming one keeps the visit with the accident's treatment.
* ``UNRELATED``: the closed list of reasons that are not the accident's
  (a cardiac work-up, pneumonia, pregnancy, a routine physical, ...). Only a
  visit no treatment rule holds for and whose reason line names one of these
  is history; every doubt goes to treatment.
* ``reason_lines``: the chief complaint, reason for visit, indication, the
  first sentence of the history of present illness, and the assessment,
  impression and diagnosis lines of a visit's kept sections, each with its
  page and line.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Iterable

from . import affirm as A

#: "thoracic" next to a word of the spine or its muscles, either side.
_SPINE_WORD = r"(?:spine|spinal|back|strain|sprain|t-?spine|vertebra\w*|paraspinal\w*|musc\w*)"
_THORACIC = rf"thoracic\s+{_SPINE_WORD}|{_SPINE_WORD}[\s,]+(?:of\s+the\s+)?thoracic(?!\s+(?:aort\w*|cavity|surg\w*))"

#: Body region -> its words (whole words, case ignored). Laterality is not a region.
REGIONS: dict[str, str] = {
    "head": r"head|skull|scalp|concussion|concussive|tbi|brain|intracranial|forehead",
    "face": r"face|facial|jaw|mandible|maxilla|tmj|nose|nasal|orbit|orbital|cheek|lip",
    "neck": r"neck|cervical|c-?spine|whiplash|c[1-7](?:-c?[1-7])?",
    # "thoracic" alone is no region: "thoracic aorta", "thoracic surgery". Only beside a spine word.
    "upper back": rf"{_THORACIC}|upper back|mid back|t-?spine|t(?:[1-9]|1[0-2])(?:-t?\d{{1,2}})?",
    "lower back": r"lumbar|lumbosacral|low back|lower back|l-?spine|sacral|sacrum|coccyx|sciatica|"
    r"l[1-5](?:-[ls]?[1-5])?|sacroiliac|si joint",
    "shoulder": r"shoulder|rotator cuff|clavicle|scapula|acromioclavicular|ac joint|labrum|labral",
    "arm": r"arm|upper arm|humerus|humeral|elbow|forearm|olecranon",
    "wrist and hand": r"wrist|hand|finger|fingers|thumb|carpal|metacarpal|scaphoid|distal radius|radius|ulna|ulnar",
    "chest": r"chest (?:wall|contusions?|injury|injuries|trauma)|rib|ribs|sternum|sternal|clavicular",
    "abdomen": r"abdomen|abdominal|spleen|splenic|liver laceration|kidney contusion|"
    r"seat[- ]?belt (?:sign|injury|injuries|abrasion|contusion|mark)",
    "hip and pelvis": r"hip|pelvis|pelvic|acetabulum|acetabular|groin",
    "leg": r"leg|thigh|femur|femoral|tibia|tibial|fibula|fibular|shin|calf",
    "knee": r"knee|patella|patellar|meniscus|meniscal|acl|mcl|pcl",
    "ankle and foot": r"ankle|foot|feet|heel|toe|toes|calcaneus|achilles|metatarsal|plantar",
}
_REGION_RX = {name: re.compile(rf"(?i)(?<![a-z0-9])(?:{words})(?![a-z0-9])") for name, words in REGIONS.items()}

#: A known sequela class -> its words: care that follows an injury wherever it is.
SEQUELAE: dict[str, str] = {
    "headache": r"headaches?|migraines?|post[- ]?concussi\w*|concussion|dizziness|vertigo",
    "mental health": r"anxiety|depress\w*|ptsd|post[- ]?traumatic stress|insomnia|sleep|nightmares?|panic",
    "pain management": r"pain management|injections?|epidural|esi|nerve block|facet|radiofrequency|"
    r"ablation|trigger point|chronic pain",
    "therapy": r"physical therapy|pt eval\w*|chiropract\w*|massage|acupuncture|rehab\w*|occupational therapy|"
    r"therapeutic exercise|manipulation",
    "radicular": r"radicul\w*|numbness|tingling|paresthesi\w*|neuropath\w*|weakness|sciatica|radiating",
    "gait and fall": r"gait|falls?|fell|unsteady|balance|assistive device|cane|walker",
    "wound": r"wounds?|lacerations?|sutures?|stitches|wound infection|infected (?:wound|incision|laceration|hardware)|"
    r"surgical site infection|cellulitis|osteomyelitis|scar\w*|"
    r"bites?|puncture|abrasions?|road rash",
    "clot": r"dvt|deep vein thrombosis|thrombo\w*|clot|pulmonary embol\w*",
    "side effect": r"side effects?|adverse (?:drug )?reaction|reaction to|allergic reaction to",
    "surgical follow-up": r"post[- ]?op\w*|surgical follow[- ]?up|suture removal|hardware|incision|"
    r"status post|s/p",
}
_SEQUELA_RX = {name: re.compile(rf"(?i)(?<![a-z0-9])(?:{words})(?![a-z0-9])") for name, words in SEQUELAE.items()}

#: The closed list of unrelated reasons: only these can make a visit history.
UNRELATED: dict[str, str] = {
    "cardiac": r"chest pain|angina|cardiac|heart failure|arrhythmia|atrial fibrillation|palpitations|"
    r"myocardial|hypertension follow[- ]?up",
    "respiratory infection": r"pneumonia|bronchitis|sinusitis|upper respiratory infection|uri|cough|"
    r"strep throat|pharyngitis|asthma",
    "obstetric": r"pregnan\w*|prenatal|obstetric\w*|ob visit|labor and delivery|postpartum|gynecolog\w*|pap smear",
    "routine care": r"routine physical|annual (?:physical|exam|wellness)|well(?:ness)? (?:visit|exam)|"
    r"preventive|screening|immunizations?|vaccin\w*|well child",
    "dental": r"dental|tooth|teeth|cavity|caries|root canal",
    "vision": r"eye exam|vision screening|glasses|contact lens\w*|cataract|glaucoma",
    "dermatologic": r"(?<!road\s)rash|acne|eczema|psoriasis|mole check|skin check|dermatitis",
    # Nausea or vomiting alone is no stomach illness (a session's "nausea and dizziness
    # during exercises"): with an abdominal or GI word beside it, that word matches.
    "gastrointestinal illness": r"gastroenteritis|diarrhea|reflux|gerd|constipation|colonoscopy|"
    r"abdominal pain|epigastric pain|epigastric|(?:ruq|luq|rlq|llq) (?:pain|tenderness)|"
    r"(?:right|left) (?:upper|lower) quadrant (?:abdominal )?pain|gall ?bladder|cholecystitis|cholelithiasis|"
    r"gallstones?|appendicitis|appendectomy|pancreatitis",
    "urinary": r"urinary tract infection|uti|dysuria|kidney stones?",
    "endocrine": r"diabetes|diabetic|thyroid|hypothyroid\w*|hyperthyroid\w*|a1c|hyperlipidemia|cholesterol",
    "cancer care": r"cancer|oncolog\w*|chemotherapy|radiation therapy|tumou?r|malignan\w*|mammogram",
    "flu or covid": r"influenza(?!\s+vaccin\w*)|flu(?!\s+(?:shot|vaccin\w*))|covid(?:-19)?(?!\s+vaccin\w*)|sars-cov-2|"
    r"coronavirus",
    "allergy": r"seasonal allerg\w*|allergic rhinitis|hay fever",
    "ear": r"ear infection|otitis|earache|ear wax|cerumen",
    "vascular": r"leg swelling|swelling of the (?:legs?|ankles?)|(?:lower extremity|leg|pedal|ankle) (?:swelling|edema)|"
    r"venous (?:duplex|doppler|ultrasound|insufficiency|stasis)|varicos\w*|peripheral (?:vascular|arterial)|"
    r"(?:dvt|deep vein thrombosis) (?:rule[- ]?out|r/o|study)",
}
#: "rule out DVT" names the reason for a venous study; ``affirm`` reads its
#: "rule out" as a negation, so the phrase is matched on the line as printed.
RULE_OUT_CLOT = re.compile(r"(?i)(?<![a-z])(?:rule[ds]?[- ]?out|r/o)\s+(?:a\s+|for\s+)?(?:dvt|deep vein thrombosis)\b")
#: A visit that is a surgery: an operative report's own headings.
OPERATIVE = re.compile(
    r"(?i)\boperative (?:report|note)\b|\bop note\b|\bpre-?operative diagnos[ie]s\b|"
    r"\bpost-?operative diagnos[ie]s\b|\bprocedures? performed\b|^\s*surgeon\s*:"
)
_UNRELATED_RX = {name: re.compile(rf"(?i)(?<![a-z0-9])(?:{words})(?![a-z0-9])") for name, words in UNRELATED.items()}


#: A sequela word counts in a reason line only where the line is ABOUT it:
#: within the first LEAD_WORDS words of a complaint or a diagnosis line, or
#: within WINDOW words of a clinical context word in its clause ("headaches
#: since the collision", "referred for pain management"). Elsewhere it is
#: boilerplate ("balance due", "sleep hygiene handout").
LEAD_WORDS, WINDOW = 4, 5
CONTEXT = re.compile(
    r"(?i)(?<![a-z])(?:pain\w*|aches?|aching|complain\w*|symptom\w*|reports?|reported|presents?|presented|"
    r"worse\w*|persist\w*|ongoing|chronic|since|after|following|due to|secondary to|treat\w*|therap\w*|"
    r"eval\w*|follow[- ]?up|f/u|s/p|status post|diagnos\w*|difficult\w*|problems?|trouble|disorder|syndrome|"
    r"injur\w*|accident|collision|mv[ac]|trauma\w*|referr\w*|onset|new|increas\w*|recurr\w*)(?![a-z])"
)
_WORD = re.compile(r"[A-Za-z0-9/']+")


def table_version() -> str:
    """A hash of the tables, for ``relation.json``'s key: a table change re-decides."""
    blob = repr((sorted(REGIONS.items()), sorted(SEQUELAE.items()), sorted(UNRELATED.items()), _LABELS.pattern,
                 CONTEXT.pattern, A.PRE.pattern, A.POST.pattern, LEAD_WORDS, WINDOW, RULE_OUT_CLOT.pattern, ABDOMINAL_TRAUMA.pattern,
                 OPERATIVE.pattern, sorted((k, sorted(v)) for k, v in UNRELATED_AREAS.items()),
                 sorted(A.QUALIFIER)))  # fmt: skip
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def regions_in(text: str) -> set[str]:
    """The body regions `text` names, negated or not (for the claim's injury words)."""
    return {name for name, rx in _REGION_RX.items() if rx.search(text or "")}


def mentions(text: str) -> bool:
    """`text` names a body region or a sequela word anywhere (a "blank" page must name none)."""
    return bool(regions_in(text)) or any(rx.search(text or "") for rx in _SEQUELA_RX.values())


def region_hits(text: str) -> set[str]:
    """The body regions a reason line affirms (``affirm``: "denies neck pain" names none)."""
    return regions_in(A.affirmed(text))


def _about(t: str, start: int, end: int, lead: bool) -> bool:
    before, after = t[:start].split(A.SEP)[-1], t[end:].split(A.SEP)[0]
    if lead and len(_WORD.findall(t[:start])) < LEAD_WORDS:
        return True
    near = " ".join(_WORD.findall(before)[-WINDOW:] + _WORD.findall(after)[:WINDOW])
    return CONTEXT.search(near) is not None


def sequela_hits(text: str, kind: str = "hpi") -> set[str]:
    """The sequela classes a reason line affirms where it is about them (LEAD_WORDS, CONTEXT)."""
    t = A.affirmed(text)
    lead = kind in ("cc", "dx")
    return {
        name for name, rx in _SEQUELA_RX.items() if any(_about(t, m.start(), m.end(), lead) for m in rx.finditer(t))
    }


#: Blunt trauma to the abdomen belongs to the claim, never to a stomach illness:
#: a line naming it is no gastrointestinal visit ("abdominal pain after the
#: seat belt injury", "abdominal wall contusion").
ABDOMINAL_TRAUMA = re.compile(
    r"(?i)\b(?:blunt\s+)?abdom\w*(?:\s+wall)?\s+(?:trauma|contusion|injury|injuries|bruis\w*)"
    r"|\bblunt\s+abdominal\b|\bseat[- ]?belt\b|\b(?:trauma|contusion|injury|bruis\w*)\s+(?:to|of)\s+the\s+abdom\w*"
)


#: Each unrelated class's body area(s): a class whose area is a CLAIM region
#: never fires (chest pain after a chest contusion is no cardiac visit). A
#: class with no area here (influenza, routine care) is unrelated anywhere.
UNRELATED_AREAS: dict[str, frozenset[str]] = {
    "cardiac": frozenset({"chest"}),
    "respiratory infection": frozenset({"chest"}),
    "gastrointestinal illness": frozenset({"abdomen"}),
    "urinary": frozenset({"abdomen", "hip and pelvis"}),
    "obstetric": frozenset({"abdomen", "hip and pelvis"}),
    "dental": frozenset({"face"}),
    "vision": frozenset({"face"}),
    "ear": frozenset({"head", "face"}),
    "vascular": frozenset({"leg", "knee", "ankle and foot"}),
}


def unrelated_hits(text: str, claimed: Iterable[str] = ()) -> set[str]:
    """The unrelated reasons a reason line affirms ("denies chest pain" is no cardiac visit),
    none whose body area is among `claimed`, the claim's regions (``UNRELATED_AREAS``)."""
    t = A.affirmed(text)
    got = {name for name, rx in _UNRELATED_RX.items() if rx.search(t)}
    if ABDOMINAL_TRAUMA.search(t):
        got.discard("gastrointestinal illness")
    if "chest" in regions_in(t):  # "chest pain, chest wall contusion" is the chest injury, not the heart
        got.discard("cardiac")
    got |= {"vascular"} if RULE_OUT_CLOT.search(text or "") else set()
    areas = set(claimed)
    return {name for name in got if not UNRELATED_AREAS.get(name, frozenset()) & areas}


#: A reason line's label: what it is, then the text after it on its line
#: (after a colon, a hash or a dash), or the label alone as a heading with
#: its text on the lines below. Anchored: "PAST HISTORY" is no label.
_LABELS = re.compile(
    r"(?i)^\s*(?:(?P<cc>chief complaints?|cc|reason for (?:visit|referral|consult(?:ation)?|exam|study)|"
    r"presenting (?:complaint|problem)|main problem|indications?|clinical (?:history|indication)|complaint|"
    r"procedures?(?: performed)?)"
    r"|(?P<hpi>hpi|history of present(?:ing)? illness|history|interval history|subjective)"
    r"|(?P<dx>assessment(?: and plan)?|impressions?|diagnos[ie]s|dx|final diagnos[ie]s|clinical impressions?|"
    r"(?:pre|post)-?operative diagnos[ie]s|"
    r"a/p))(?:\s*[:#-]\s*(?P<rest>.*)|\s*)$"
)
#: An HPI's first sentence is read across at most this many lines.
HPI_LINES = 3
#: How many lines after an assessment, impression or diagnosis label are read.
DX_LINES = 4
#: A line that opens another labelled part of the note ends a diagnosis list.
_PART = re.compile(r"^\s*[A-Za-z][A-Za-z /&()-]{1,40}:\s*")


@dataclass(frozen=True)
class Reason:
    """One reason line of a visit: what it is (cc, hpi, dx), its text, where."""

    kind: str
    text: str
    file_id: str
    file: str
    page: int
    line: int


def _first_sentence(text: str) -> str:
    m = re.match(r"(.+?[.!?])(?:\s|$)", text.strip())
    return (m.group(1) if m else text).strip()


def reason_lines(lines: Iterable[tuple[int, int, str]], file_id: str = "", file: str = "") -> list[Reason]:
    """The reason lines of one section's lines (the module's labels), in order."""
    ls = list(lines)
    out: list[Reason] = []
    for k, (p, n, t) in enumerate(ls):
        m = _LABELS.match(t)
        if not m:
            continue
        kind = "cc" if m.group("cc") else "hpi" if m.group("hpi") else "dx"
        rest = (m.group("rest") or "").strip()
        follow = [x for x in ls[k + 1 : k + 1 + DX_LINES] if x[2].strip()]
        if not rest and follow:  # the label on a line of its own: its text is below it
            p, n, rest = follow[0][0], follow[0][1], follow[0][2].strip()
            follow = follow[1:]
        if kind == "hpi":
            more = [x[2].strip() for x in follow[: HPI_LINES - 1] if not (_LABELS.match(x[2]) or _PART.match(x[2]))]
            rest = _first_sentence(" ".join([rest, *more]))
        if rest:
            out.append(Reason(kind, rest, file_id, file, p, n))
        if kind == "dx":
            for fp, fn, ft in follow:
                if _LABELS.match(ft) or _PART.match(ft):
                    break
                out.append(Reason(kind, ft.strip(), file_id, file, fp, fn))
    return out
