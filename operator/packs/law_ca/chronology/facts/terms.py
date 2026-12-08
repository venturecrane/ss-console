"""The words that make a negated item's object clinical, for ``negation.key``. $0, no I/O.

Copied from the old route (``medchron/visits/regions.py`` REGIONS, SEQUELAE and UNRELATED, and
``medchron/audit/anchors_drugs.txt``): ``negation`` needs only their words, never their classes, and the
pack may import only the standard library, ``workrunner.api`` and itself.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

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


#: Every word pattern of the three tables, in order.
WORDS = (*REGIONS.values(), *SEQUELAE.values(), *UNRELATED.values())
DRUGS = Path(__file__).resolve().parent / "drugs.txt"


@lru_cache(maxsize=1)
def drugs() -> frozenset[str]:
    """The drug names of ``drugs.txt``, lowercased, its blank and ``#`` lines aside."""
    out = (line.strip().lower() for line in DRUGS.read_text(encoding="utf-8").splitlines())
    return frozenset(line for line in out if line and not line.startswith("#"))


__all__ = ["WORDS", "drugs"]
