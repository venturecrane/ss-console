"""Body regions and the known sequelae of an injury, as a page affirms them. $0, no model.

A copy of the tables and readers of the old route's ``tasks.medchron.visits.regions`` that the cut reads,
unchanged: a page affirming a body region or a sequela where it is about it is care, whatever header it
carries (``kinds.signature``).

* ``REGIONS``: body-region words (laterality is not a region).
* ``SEQUELAE``: kinds of care that follow an injury wherever it is (headache after a concussion, therapy,
  injections, numbness, a fall from a changed gait, a wound, a clot, a drug's side effect, a surgery's
  follow-up).
* A sequela word counts only where the line is ABOUT it: within the first LEAD_WORDS words of a complaint
  or a diagnosis line, or within WINDOW words of a clinical context word in its clause.
"""

from __future__ import annotations

import re

from packs.law_ca.chronology.cut import affirm as A

#: "thoracic" next to a word of the spine or its muscles, either side.
_SPINE_WORD = r"(?:spine|spinal|back|strain|sprain|t-?spine|vertebra\w*|paraspinal\w*|musc\w*)"
_THORACIC = rf"thoracic\s+{_SPINE_WORD}|{_SPINE_WORD}[\s,]+(?:of\s+the\s+)?thoracic(?!\s+(?:aort\w*|cavity|surg\w*))"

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

LEAD_WORDS, WINDOW = 4, 5
CONTEXT = re.compile(
    r"(?i)(?<![a-z])(?:pain\w*|aches?|aching|complain\w*|symptom\w*|reports?|reported|presents?|presented|"
    r"worse\w*|persist\w*|ongoing|chronic|since|after|following|due to|secondary to|treat\w*|therap\w*|"
    r"eval\w*|follow[- ]?up|f/u|s/p|status post|diagnos\w*|difficult\w*|problems?|trouble|disorder|syndrome|"
    r"injur\w*|accident|collision|mv[ac]|trauma\w*|referr\w*|onset|new|increas\w*|recurr\w*)(?![a-z])"
)
_WORD = re.compile(r"[A-Za-z0-9/']+")


def regions_in(text: str) -> set[str]:
    """The body regions `text` names, negated or not."""
    return {name for name, rx in _REGION_RX.items() if rx.search(text or "")}


def region_hits(text: str) -> set[str]:
    """The body regions a line affirms (``affirm``: "denies neck pain" names none)."""
    return regions_in(A.affirmed(text))


def _about(t: str, start: int, end: int, lead: bool) -> bool:
    before, after = t[:start].split(A.SEP)[-1], t[end:].split(A.SEP)[0]
    if lead and len(_WORD.findall(t[:start])) < LEAD_WORDS:
        return True
    near = " ".join(_WORD.findall(before)[-WINDOW:] + _WORD.findall(after)[:WINDOW])
    return CONTEXT.search(near) is not None


def sequela_hits(text: str, kind: str = "hpi") -> set[str]:
    """The sequela classes a line affirms where it is about them (LEAD_WORDS, CONTEXT)."""
    t = A.affirmed(text)
    lead = kind in ("cc", "dx")
    return {
        name for name, rx in _SEQUELA_RX.items() if any(_about(t, m.start(), m.end(), lead) for m in rx.finditer(t))
    }
