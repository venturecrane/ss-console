"""The words that make a negated item's object clinical, for ``negation.key``. $0, no I/O.

The body-region and sequela words and the drug names are the cut's (``cut.regions``, ``cut.drugs``), one
copy in the pack. The unrelated-reason words are the old route's (``medchron/visits/regions.py``
UNRELATED), which the cut does not read: ``negation`` needs only their words, never their classes.
"""

from __future__ import annotations

from packs.law_ca.chronology.cut.drugs import DRUGS
from packs.law_ca.chronology.cut.regions import REGIONS, SEQUELAE

#: The closed list of reasons that are not the accident's, by their words.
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


def drugs() -> frozenset[str]:
    """The drug names, lowercased."""
    return DRUGS


__all__ = ["WORDS", "drugs"]
