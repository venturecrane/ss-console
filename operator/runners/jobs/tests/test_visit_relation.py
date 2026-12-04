"""Each visit's relation to the accident, the listed residual pages and the
page ledger (``relation``, ``regions``, ``listing``, ``ledger``), at $0.

Every doubt goes to TREATMENT: a visit is HISTORY only when no treatment rule
holds and a reason line names a reason on the closed unrelated list.

Every file, name and date here is invented.
"""

from __future__ import annotations

import json
from typing import Any

from jobs.medchron.visits import (
    affirm as AF,
    cut as CUT,
    labels as L,
    ledger as LG,
    listing as LS,
    packets as PK,
    page_kinds as PGK,
    record as REC,
    regions as RG,
    relation as RL,
    signals as SG,
)

INCIDENT = "2025-03-04"
CLINIC = "SAGUARO FAMILY CLINIC"
SPINE = "MESA VERDE SPINE CENTER"


class Rows(L.Labeller):
    """A reader answering from {(file, page): row}."""

    def __init__(self, rows: dict[tuple[str, int], dict[str, Any]]) -> None:
        super().__init__(None)
        self.rows = rows

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        got = {}
        for pg in batch:
            row = self.rows.get((f["name"], pg.number))
            if row is not None:
                got[pg.number] = {"page": pg.number, **row}
        return got


def page(fac: str, printed: str, *body: str) -> str:
    head = f"{fac}\n" if fac else ""
    return f"{head}OFFICE VISIT\nDate of service: {printed}\n" + "\n".join(body)


def doc(*pages: str) -> str:
    return "".join(f"[p.{i + 1}]\n{body.strip()}\n" for i, body in enumerate(pages))


def visits(*specs: tuple[str, str, str]) -> CUT.Cut:
    """One file per (facility, printed date, body) visit."""
    texts, rows = {}, {}
    for i, (fac, printed, body) in enumerate(specs):
        name = f"v{i + 1:02d}.pdf"
        texts[name] = doc(page(fac, printed, body))
        row: dict[str, Any] = {"dates": [{"d": printed, "r": "service"}]}
        if fac:
            row["facility"] = fac
        rows[(name, 1)] = row
    return CUT.cut(texts, labels=Rows(rows))


def decide(c: CUT.Cut, injuries: str = "lumbar strain and neck strain", **kw: Any) -> dict[str, RL.Decision]:
    return RL.decide(c, RL.Claim(injuries, INCIDENT, kw.get("gap", 45), kw.get("pre", "include")))


def by_date(c: CUT.Cut, got: dict[str, RL.Decision]) -> dict[str, tuple[str, str]]:
    return {v.date: (got[v.vid].relation, got[v.vid].rule) for v in c.visits.values()}


# ---------------------------------------------------------------------------
# R1: the incident date printed on a loss line comes first
# ---------------------------------------------------------------------------


def test_r1_a_visit_printing_the_incident_date_on_a_loss_line_is_treatment_whatever_its_reason():
    c = visits((CLINIC, "03/04/2024", "Date of injury: 03/04/2025\nChief complaint: annual physical exam"))
    assert by_date(c, decide(c)) == {"2024-03-04": (RL.TREATMENT, RL.R1)}


def test_r1_another_date_on_a_loss_line_is_not_the_incident():
    c = visits((CLINIC, "09/10/2025", "Date of injury: 01/02/2020\nChief complaint: annual physical exam"))
    assert by_date(c, decide(c)) == {"2025-09-10": (RL.HISTORY, RL.R5)}


# ---------------------------------------------------------------------------
# R2: the visit's own reason lines, with page and line
# ---------------------------------------------------------------------------


def test_r2_reason_lines_read_the_complaint_the_hpi_first_sentence_and_the_diagnoses():
    lines = [
        (3, 0, "Chief complaint: neck pain"),
        (3, 1, "HISTORY OF PRESENT ILLNESS"),
        (3, 2, "Patient reports neck pain since the collision"),
        (3, 3, "on the highway. Worse with turning."),
        (3, 4, "PAST HISTORY"),
        (3, 5, "Appendectomy as a child."),
        (4, 0, "Assessment:"),
        (4, 1, "1. Cervical strain"),
        (4, 2, "2. Muscle spasm"),
        (4, 3, "Plan: therapy twice weekly"),
    ]
    got = [(r.kind, r.text, r.page, r.line) for r in RG.reason_lines(lines, "f1", "f1.pdf")]
    assert got == [
        ("cc", "neck pain", 3, 0),
        ("hpi", "Patient reports neck pain since the collision on the highway.", 3, 2),
        ("dx", "1. Cervical strain", 4, 1),
        ("dx", "2. Muscle spasm", 4, 2),
    ]


def test_r2_the_evidence_names_its_file_page_and_line():
    c = visits((CLINIC, "09/10/2025", "Reason for visit: influenza symptoms"))
    v = next(iter(c.visits.values()))
    at = next(n for _, n, t in v.prints.kept[0].lines if t.startswith("Reason for visit"))
    got = decide(c)[v.vid].as_json()["evidence"]
    assert got == {"kind": "cc", "file_id": "v01.pdf", "file": "v01.pdf", "page": 1, "line": at + 1}


# ---------------------------------------------------------------------------
# R3: the claim's regions; none means no split at all
# ---------------------------------------------------------------------------


def test_r3_an_empty_injuries_field_makes_every_visit_treatment():
    c = visits(
        (CLINIC, "09/10/2025", "Chief complaint: annual physical exam"),
        (CLINIC, "11/10/2025", "Chief complaint: influenza"),
    )
    got = decide(c, injuries="")
    assert {(d.relation, d.rule) for d in got.values()} == {(RL.TREATMENT, RL.NO_REGIONS)}
    assert RL.counts(got) == {RL.NO_REGIONS: 2}


def test_r3_injuries_naming_no_body_region_split_nothing():
    c = visits((CLINIC, "09/10/2025", "Chief complaint: influenza"))
    assert by_date(c, decide(c, injuries="pain and suffering")) == {"2025-09-10": (RL.TREATMENT, RL.NO_REGIONS)}


def test_r3_the_diagnoses_of_an_incident_date_visit_add_regions():
    c = visits(
        (CLINIC, "03/04/2025", "Date of accident: 03/04/2025\nImpression: left shoulder sprain"),
        (CLINIC, "12/01/2025", "Chief complaint: shoulder stiffness"),
    )
    assert by_date(c, decide(c, injuries="neck strain"))["2025-12-01"] == (RL.TREATMENT, RL.R4_REGION)


def test_r3_with_no_injuries_listed_an_incident_date_visits_diagnoses_are_the_claims_regions():
    c = visits(
        (CLINIC, "03/04/2025", "Date of loss: 03/04/2025\nAssessment: cervical strain"),
        (CLINIC, "11/01/2025", "Chief complaint: chest pain on exertion"),
        (SPINE, "11/03/2025", "Chief complaint: neck stiffness"),
    )
    got = decide(c, injuries="")
    assert by_date(c, got) == {
        "2025-03-04": (RL.TREATMENT, RL.R1),
        "2025-11-01": (RL.HISTORY, RL.R5),
        "2025-11-03": (RL.TREATMENT, RL.R4_REGION),
    }
    assert RL.NO_REGIONS not in RL.counts(got)


def test_r3_with_no_injuries_listed_and_no_incident_date_visit_every_visit_is_treatment():
    c = visits(
        (CLINIC, "11/01/2025", "Chief complaint: chest pain on exertion"),
        (SPINE, "11/03/2025", "Chief complaint: neck stiffness"),
    )
    assert {r for r in by_date(c, decide(c, injuries="")).values()} == {(RL.TREATMENT, RL.NO_REGIONS)}


# ---------------------------------------------------------------------------
# R4: treatment by region, sequela, the first 30 days, or a seeded facility
# ---------------------------------------------------------------------------


def test_r4_a_later_history_of_collision_note_naming_the_claimed_region_is_treatment():
    c = visits(
        (CLINIC, "02/02/2026", "Chief complaint: cough\nHPI: Low back pain persists, history of collision last year.")
    )
    assert by_date(c, decide(c))["2026-02-02"] == (RL.TREATMENT, RL.R4_REGION)


def test_r4_a_later_history_of_collision_note_naming_a_sequela_is_treatment():
    c = visits((CLINIC, "02/02/2026", "Chief complaint: headaches since the collision, worse at night"))
    assert by_date(c, decide(c))["2026-02-02"] == (RL.TREATMENT, RL.R4_SEQUELA)


def test_r4_a_knee_visit_after_a_gait_change_is_treatment():
    c = visits((SPINE, "01/20/2026", "Reason for visit: right knee pain after a change in gait favoring the back"))
    got = decide(c, injuries="lumbar disc herniation")
    assert by_date(c, got)["2026-01-20"] == (RL.TREATMENT, RL.R4_SEQUELA)
    assert "gait and fall" in next(iter(got.values())).detail


def test_r4_any_visit_within_30_days_of_the_incident_is_treatment():
    c = visits((CLINIC, "03/24/2025", "Chief complaint: influenza"))
    assert by_date(c, decide(c))["2025-03-24"] == (RL.TREATMENT, RL.R4_DAYS)


def test_r4_the_same_facility_as_a_region_visit_within_the_gap_is_treatment_and_not_transitive():
    c = visits(
        (SPINE, "06/01/2025", "Chief complaint: low back pain"),
        (SPINE, "07/11/2025", "Chief complaint: follow up"),  # 40 days after the seed
        (SPINE, "08/20/2025", "Chief complaint: influenza"),  # 80 after the seed, 40 after the joined visit
    )
    got = by_date(c, decide(c))
    assert got["2025-07-11"] == (RL.TREATMENT, RL.R4_FACILITY)
    assert got["2025-08-20"] == (RL.HISTORY, RL.R5)


def test_r5p_a_primary_unrelated_reason_beats_the_facility_rule():
    c = visits(
        (SPINE, "06/01/2025", "Chief complaint: low back pain"),
        (SPINE, "07/11/2025", "Chief complaint: influenza"),
    )
    d = decide(c)[next(v.vid for v in c.visits.values() if v.date == "2025-07-11")]
    assert (d.relation, d.rule) == (RL.HISTORY, RL.R5P) and "primary reason over the facility rule" in d.detail


def test_r5p_a_chest_pain_stay_kept_only_by_a_sequela_word_is_history():
    c = visits((CLINIC, "06/02/2027", "Chief complaint: chest pain\nAssessment:\n1. Chest pain, atypical\n2. Anxiety"))
    d = next(iter(decide(c).values()))
    assert (d.relation, d.rule) == (RL.HISTORY, RL.R5P) and "primary reason over a sequela" in d.detail


def test_r5p_the_first_diagnosis_line_is_a_primary_reason():
    c = visits((CLINIC, "06/02/2027", "Chief complaint: follow up\nImpression:\n1. Pneumonia\n2. Insomnia"))
    assert by_date(c, decide(c))["2027-06-02"] == (RL.HISTORY, RL.R5P)


def test_r5p_a_region_on_a_diagnosis_line_still_wins():
    c = visits((CLINIC, "06/02/2027", "Chief complaint: chest pain\nAssessment:\n1. Chest pain\n2. Cervical strain"))
    assert by_date(c, decide(c))["2027-06-02"] == (RL.TREATMENT, RL.R4_REGION)


def test_r5p_never_overrides_the_first_30_days():
    c = visits((CLINIC, "03/20/2025", "Chief complaint: chest pain\nAssessment: chest pain, atypical"))
    assert by_date(c, decide(c))["2025-03-20"] == (RL.TREATMENT, RL.R4_DAYS)


def test_a_sequela_word_in_a_symptom_list_never_counts():
    c = visits(
        (
            CLINIC,
            "06/02/2027",
            "Chief complaint: follow up\nHPI: Symptoms include headache and insomnia since the collision.",
        )
    )
    assert by_date(c, decide(c))["2027-06-02"] == (RL.TREATMENT, RL.R6)


def test_a_late_abdominal_pain_stay_is_gastrointestinal_history():
    c = visits((CLINIC, "05/02/2027", "Chief complaint: abdominal pain, RUQ pain\nImpression: cholecystitis"))
    d = next(iter(decide(c).values()))
    assert d.relation == RL.HISTORY and "gastrointestinal illness" in d.detail


def test_abdominal_pain_inside_30_days_stays_with_the_accident():
    c = visits((CLINIC, "03/20/2025", "Chief complaint: abdominal pain\nImpression: nausea"))
    assert by_date(c, decide(c))["2025-03-20"] == (RL.TREATMENT, RL.R4_DAYS)


def test_blunt_abdominal_trauma_belongs_to_the_claim_never_to_a_stomach_illness():
    for line in ("abdominal wall contusion", "seat belt sign, abdominal pain", "blunt abdominal trauma with nausea"):
        assert "gastrointestinal illness" not in RG.unrelated_hits(line), line
    assert RG.region_hits("seat belt sign across the lower abdomen") == {"abdomen"}
    c = visits((CLINIC, "05/02/2027", "Chief complaint: abdominal pain after the seat belt injury"))
    assert by_date(c, decide(c, injuries="seat belt injury"))["2027-05-02"] == (RL.TREATMENT, RL.R4_REGION)


def test_a_primary_line_naming_a_sequela_is_no_primary_unrelated_reason():
    c = visits((CLINIC, "05/02/2027", "Chief complaint: post-concussion headache with nausea"))
    assert by_date(c, decide(c))["2027-05-02"] == (RL.TREATMENT, RL.R4_SEQUELA)


def test_thoracic_counts_as_the_upper_back_only_beside_a_spine_word():
    assert RG.region_hits("thoracic spine strain") == {"upper back"}
    assert RG.region_hits("strain of the thoracic paraspinal muscles") == {"upper back"}
    assert RG.region_hits("ectatic thoracic aorta, 4.1 cm") == set()
    assert RG.region_hits("thoracic surgery consult") == set()
    assert RG.region_hits("thoracic cavity clear") == set()
    c = visits((CLINIC, "06/02/2027", "Impression: ectatic thoracic aorta"))
    assert by_date(c, decide(c, injuries="thoracic spine sprain"))["2027-06-02"] == (RL.TREATMENT, RL.R6)


def test_a_late_leg_swelling_stay_is_vascular_history_not_a_clot_sequela():
    c = visits(
        (CLINIC, "04/01/2028", "Reason for visit: left leg swelling, rule out DVT\nImpression: DVT of the left calf")
    )
    d = next(iter(decide(c).values()))
    assert (d.relation, d.rule) == (RL.HISTORY, RL.R5) and "vascular" in d.detail


def test_a_clot_within_180_days_of_the_incident_is_a_sequela():
    c = visits((CLINIC, "07/01/2025", "Reason for visit: DVT of the left calf"))
    assert by_date(c, decide(c))["2025-07-01"] == (RL.TREATMENT, RL.R4_SEQUELA)


def test_a_clot_within_90_days_after_a_treatment_surgery_is_a_sequela():
    c = visits(
        (SPINE, "05/01/2026", "OPERATIVE REPORT\nPreoperative diagnosis: lumbar disc herniation"),
        (CLINIC, "06/10/2026", "Reason for visit: DVT of the left calf"),
        (CLINIC, "12/10/2026", "Reason for visit: DVT of the left calf"),
    )
    got = by_date(c, decide(c))
    assert got["2026-06-10"] == (RL.TREATMENT, RL.R4_SEQUELA)
    assert got["2026-12-10"] == (RL.TREATMENT, RL.R6), "no clot sequela, and no unrelated reason: undecided"


def test_r4_a_facility_less_pair_never_joins():
    c = visits(
        ("", "06/01/2025", "Chief complaint: low back pain"),
        ("", "06/11/2025", "Chief complaint: influenza"),
    )
    assert all(not v.facility for v in c.visits.values())
    assert by_date(c, decide(c))["2025-06-11"] == (RL.HISTORY, RL.R5)


# ---------------------------------------------------------------------------
# Negated mentions are no hits (``affirm``); a sequela word counts only where
# the line is about it
# ---------------------------------------------------------------------------

#: One reason line per negation word: each names the neck only to negate it.
NEGATED = {
    "absent": "neck tenderness absent",
    "denied": "denied neck pain",
    "denies": "denies neck pain",
    "deny": "patients deny neck pain",
    "negative": "neck films negative",
    "never": "never had neck pain",
    "no": "no neck tenderness",
    "none": "neck pain: none",
    "not": "not reporting any neck pain",
    "resolved": "neck pain resolved",
    "unremarkable": "neck unremarkable",
    "without": "without neck pain",
}


def test_every_negation_word_has_a_test():
    assert set(NEGATED) == set(AF.WORDS)


def _negation_test(word: str) -> Any:
    def test() -> None:
        line = NEGATED[word]
        assert RG.region_hits(line) == set(), line
        assert RG.region_hits("low back pain; " + line) == {"lower back"}, "only the negated clause goes"

    return test


# One test per negation word: test_negated_absent, test_negated_denies, ...
for _word in NEGATED:
    globals()["test_negated_" + _word] = _negation_test(_word)


def test_negated_phrases_negate_their_whole_list():
    assert RG.region_hits("negative for neck pain, back pain") == set()
    assert RG.region_hits("ruled out cervical fracture") == set()
    assert RG.region_hits("free of neck pain") == set()
    assert RG.region_hits("denies headache, neck pain, back pain") == set()


def test_a_negation_ends_at_its_clause():
    assert RG.region_hits("no neck pain but low back pain persists") == {"lower back"}
    assert RG.region_hits("headache: none, neck pain 6/10") == {"neck"}
    assert RG.region_hits("neck pain, no radiation") == {"neck"}


def test_a_review_of_systems_line_is_not_a_hit():
    line = "ROS: negative for headache, neck pain"
    assert RG.region_hits(line) == set() and RG.sequela_hits(line, "cc") == set()
    c = visits((CLINIC, "09/10/2025", f"Chief complaint: influenza. {line}"))
    assert by_date(c, decide(c))["2025-09-10"] == (RL.HISTORY, RL.R5)


def test_a_stay_naming_the_claimed_regions_only_negated_is_not_kept_by_them():
    c = visits(
        (
            CLINIC,
            "09/10/2025",
            "Chief complaint: chest pain\nHPI: Denies back pain, neck pain or headache."
            "\nImpression: no neck tenderness; negative for headache",
        ),
    )
    assert by_date(c, decide(c))["2025-09-10"] == (RL.HISTORY, RL.R5)


def test_a_sequela_word_counts_only_where_the_line_is_about_it():
    assert RG.sequela_hits("insomnia", "cc") == {"mental health"}, "the complaint itself"
    assert RG.sequela_hits("Patient reports insomnia since the collision", "hpi") == {"mental health"}
    assert RG.sequela_hits("Headaches since the collision", "hpi") == {"headache"}
    assert RG.sequela_hits("Balance due at checkout is forty dollars", "hpi") == set()
    assert RG.sequela_hits("Here for influenza with a printed sleep hygiene handout given today", "cc") == set()
    assert RG.sequela_hits("denies headache", "cc") == set()


# ---------------------------------------------------------------------------
# R5, R6 and the pre-incident form
# ---------------------------------------------------------------------------


def test_r5_an_unrelated_reason_with_no_treatment_rule_is_history():
    c = visits((CLINIC, "09/10/2025", "Chief complaint: pneumonia follow up"))
    d = next(iter(decide(c).values()))
    assert (d.relation, d.rule, d.detail) == (RL.HISTORY, RL.R5, ["respiratory infection"])


def test_r6_a_visit_no_rule_decides_is_treatment_counted_undecided():
    c = visits((CLINIC, "09/10/2025", "Chief complaint: follow up"))
    got = decide(c)
    assert by_date(c, got)["2025-09-10"] == (RL.TREATMENT, RL.R6) and RL.counts(got) == {RL.R6: 1}


def test_a_visit_before_the_incident_follows_r4_and_r5():
    c = visits(
        (CLINIC, "01/05/2024", "Chief complaint: routine physical"),
        (SPINE, "02/05/2024", "Chief complaint: low back pain"),
    )
    assert by_date(c, decide(c)) == {
        "2024-01-05": (RL.HISTORY, RL.R5),
        "2024-02-05": (RL.TREATMENT, RL.R4_REGION),
    }


def test_itemize_all_makes_every_pre_incident_visit_treatment():
    c = visits((CLINIC, "01/05/2024", "Chief complaint: routine physical"))
    assert by_date(c, decide(c, pre="itemize_all"))["2024-01-05"] == (RL.TREATMENT, RL.ITEMIZED)


#: One phrase per closed unrelated entry, as a chief complaint would print it.
UNRELATED_PHRASES = {
    "cardiac": "chest pain on exertion",
    "respiratory infection": "pneumonia",
    "obstetric": "prenatal visit, 12 weeks",
    "routine care": "annual physical",
    "dental": "tooth abscess",
    "vision": "eye exam for glasses",
    "dermatologic": "itchy rash",
    "gastrointestinal illness": "gastroenteritis",
    "urinary": "urinary tract infection",
    "endocrine": "diabetes follow up",
    "cancer care": "chemotherapy cycle 3",
    "flu or covid": "influenza",
    "allergy": "seasonal allergies",
    "ear": "ear infection",
    "vascular": "leg swelling",
}

#: More phrases per class: none may match another class (the cross-match check).
MORE_PHRASES = {
    "cardiac": ["palpitations", "atrial fibrillation follow up"],
    "respiratory infection": ["acute bronchitis", "strep throat"],
    "obstetric": ["postpartum check", "pap smear"],
    "routine care": ["well child exam", "flu shot vaccination"],
    "dental": ["root canal", "dental cleaning"],
    "vision": ["cataract evaluation", "glaucoma check"],
    "dermatologic": ["eczema flare", "acne"],
    "gastrointestinal illness": [
        "diarrhea for two days",
        "acid reflux",
        "epigastric pain",
        "LLQ pain",
        "right lower quadrant pain",
        "gallbladder attack",
        "acute appendicitis",
        "pancreatitis",
        "constipation",
        "nausea and vomiting with abdominal pain",
    ],
    "urinary": ["dysuria", "kidney stone"],
    "endocrine": ["thyroid recheck", "high cholesterol"],
    "cancer care": ["oncology consult", "breast cancer"],
    "flu or covid": ["covid-19 positive", "coronavirus test"],
    "allergy": ["allergic rhinitis", "hay fever"],
    "ear": ["otitis media", "ear wax removal"],
    "vascular": ["venous duplex of the left leg", "varicose veins"],
}


def test_no_unrelated_phrase_matches_another_class():
    crossed = []
    for entry, phrases in MORE_PHRASES.items():
        for ph in [UNRELATED_PHRASES[entry], *phrases]:
            got = RG.unrelated_hits(ph)
            if got != {entry}:
                crossed.append((ph, entry, sorted(got)))
    assert crossed == []
    assert set(MORE_PHRASES) == set(RG.UNRELATED)


def test_every_unrelated_entry_has_a_test():
    assert set(UNRELATED_PHRASES) == set(RG.UNRELATED)


def _unrelated_test(entry: str) -> Any:
    def test() -> None:
        c = visits((CLINIC, "09/10/2025", f"Chief complaint: {UNRELATED_PHRASES[entry]}"))
        d = next(iter(decide(c).values()))
        assert (d.relation, d.rule) == (RL.HISTORY, RL.R5) and entry in d.detail

    return test


# One test per closed unrelated entry: test_unrelated_cardiac, test_unrelated_dental, ...
for _entry in UNRELATED_PHRASES:
    globals()["test_unrelated_" + _entry.replace(" ", "_")] = _unrelated_test(_entry)


# ---------------------------------------------------------------------------
# The short entry, the packets and relation.json
# ---------------------------------------------------------------------------


def test_a_history_visit_gets_a_short_code_written_entry():
    long_reason = "influenza " + " ".join(f"word{i}" for i in range(30))
    c = visits((CLINIC, "09/10/2025", f"Chief complaint: {long_reason}"))
    v = next(iter(c.visits.values()))
    entry = RL.short_entry(v, decide(c)[v.vid])
    assert entry.startswith("Visit for influenza word0")
    assert "word18" in entry and "word19" not in entry, "at most 20 words of the reason line"
    assert "(FILE: v01.pdf, p. 1). Pages of this visit: (FILE: v01.pdf, p. 1)" in entry


def test_packets_skip_the_visits_named():
    c = visits(
        (CLINIC, "09/10/2025", "Chief complaint: influenza"),
        (SPINE, "09/12/2025", "Chief complaint: low back pain"),
    )
    hist = RL.history(decide(c))
    assert len(hist) == 1
    sent = {p.vid for p in PK.build(c, 128000, hist) if p.vid}
    assert sent == {v.vid for v in c.visits.values()} - hist
    assert {p.vid for p in PK.build(c, 128000) if p.vid} == {v.vid for v in c.visits.values()}


def test_relation_json_records_each_visit_and_its_key(tmp_path):
    c = visits((CLINIC, "09/10/2025", "Chief complaint: influenza"))
    claim = RL.Claim("lumbar strain", INCIDENT, 45, "include")
    RL.write(tmp_path, c, claim, RL.decide(c, claim))
    rec = json.loads((tmp_path / RL.NAME).read_text())
    assert rec["key"] == claim.key() and rec["counts"] == {RL.R5: 1}
    row = rec["visits"][0]
    assert (row["date"], row["relation"], row["rule"]) == ("2025-09-10", RL.HISTORY, RL.R5)
    assert row["facility_key"] and row["entry"].splitlines()[3].startswith("Visit for influenza")


def test_the_key_changes_with_every_input():
    base = RL.Claim("lumbar strain", INCIDENT, 45, "include")
    others = [
        RL.Claim("neck strain", INCIDENT, 45, "include"),
        RL.Claim("lumbar strain", "2025-03-05", 45, "include"),
        RL.Claim("lumbar strain", INCIDENT, 60, "include"),
        RL.Claim("lumbar strain", INCIDENT, 45, "itemize_all"),
    ]
    assert len({base.key(), *(o.key() for o in others)}) == 5


# ---------------------------------------------------------------------------
# Listing residual pages, and the ledger
# ---------------------------------------------------------------------------

FILLER = " ".join(["The patient may revoke this at any time in writing to the office."] * 4)
CONSENT = f"{CLINIC}\nCONSENT TO TREAT\n{FILLER}\nSignature of patient"
AUTH = f"{CLINIC}\nAUTHORIZATION FOR RELEASE OF INFORMATION\n{FILLER}"
LEAFLET = (f"{CLINIC}\nPATIENT EDUCATION: BACK STRAIN\n{FILLER}\nDo not drive after taking medicines that make "
           "you sleepy. Call your doctor if pain is not improving after one week.")  # fmt: skip


def residual_cut(*pages: str) -> CUT.Cut:
    return CUT.cut({"forms.pdf": doc(*pages)}, labels=Rows({}))


def test_consent_and_authorization_pages_are_listed_one_line_per_run():
    page2 = f"{CLINIC}\nCONSENT TO TREAT (CONTINUED)\n" + " ".join(["Payment is due at the time of service."] * 6)
    c = residual_cut(CONSENT, page2, AUTH)
    assert [r.line for r in LS.listing(c, None)] == [
        "Consent form (FILE: forms.pdf, p. 1-2)",
        "Authorization or release (FILE: forms.pdf, p. 3)",
    ]


def test_a_leaflets_instructions_are_not_findings():
    assert LS.kind_of(LEAFLET, None) == "Patient education"


def test_a_handwritten_intake_form_is_never_listed():
    assert LS.kind_of("[handwritten]\n" + CONSENT, None) is None


def test_a_form_stating_a_clinical_value_drug_or_negated_finding_stays_in_its_window():
    assert LS.kind_of(CONSENT + "\nBlood pressure 132/84", None) is None
    assert LS.kind_of(CONSENT + "\nCurrent medicine: ibuprofen", None) is None
    assert LS.kind_of(CONSENT + "\nPatient denies chest pain.", None) is None


def test_a_short_or_untitled_page_stays_in_its_window():
    assert LS.kind_of(f"{CLINIC}\nCONSENT TO TREAT\nSigned.", None) is None, "a clinical kind needs 40 words"
    assert LS.kind_of(f"{CLINIC}\nNOTES\nSeen today. {FILLER}", None) is None


#: One short page per non-clinical kind, titled in its top lines (invented).
NONCLINICAL = {
    "Court or legal filing": "SUPERIOR COURT OF THE STATE\nCOMPLAINT FOR DAMAGES\nPlaintiff alleges no fault of her own.",
    "Lien or payoff notice": "NOTICE OF MEDICAL LIEN\nAmount claimed 4,250.00 on account 778812.",
    "Records custodian certification": "CERTIFICATION OF CUSTODIAN OF RECORDS\nI am not a party. 212 pages.",
    "Person search or DMV report": "COMPREHENSIVE REPORT\nPerson search results: 3 addresses, no bankruptcies.",
    "Property or public record": "PROPERTY DETAIL REPORT\nParcel 123-45-678, assessed 412,000, no liens.",
    "Records index": "RECORDS INDEX\n1. Office notes 1-40\n2. Imaging 41-55",
    "Insurance or financial statement": "EXPLANATION OF BENEFITS\nThis is not a bill. Paid 174.80, you owe 43.70.",
}


def _nonclinical_test(kind: str) -> Any:
    def test() -> None:
        assert LS.kind_of(NONCLINICAL[kind], None) == kind, (
            "listed at any length; a negation or bare digits never block"
        )

    return test


# One test per non-clinical kind: test_lists_court_or_legal_filing, ...
for _kind in NONCLINICAL:
    globals()["test_lists_" + _kind.lower().replace(" ", "_")] = _nonclinical_test(_kind)


def test_a_drug_or_a_labelled_value_keeps_a_non_clinical_page_in_its_window():
    lien = NONCLINICAL["Lien or payoff notice"]
    assert LS.kind_of(lien + "\nCharges include ibuprofen.", None) is None
    assert LS.kind_of(lien + "\nBP 142/88 at intake.", None) is None
    assert LS.kind_of(lien + "\nPain 7/10 at discharge.", None) is None
    assert LS.kind_of(lien + "\nGlucose 212.", None) is None


def test_an_untitled_near_empty_page_lists_as_blank_unless_it_names_care():
    assert LS.kind_of("Page 14", None) == LS.BLANK
    assert LS.kind_of("", None) == LS.BLANK
    assert LS.kind_of("neck pain worse", None) is None
    assert LS.kind_of("BP 120/80", None) is None


def test_a_progress_note_under_a_non_clinical_looking_title_never_lists():
    note = "ACCOUNT LEDGER\nAssessment: cervical strain, improving.\nPlan: continue therapy."
    assert LS.kind_of(note, None) is None
    assert LS.kind_of("RECORDS INDEX\nPatient presents with neck pain after the collision.", None) is None


def test_a_court_complaint_title_is_not_a_chief_complaint():
    assert LS.kind_of("Chief complaint: neck pain", None) is None
    assert LS.kind_of("COMPLAINT\nPlaintiff alleges negligence.", None) == "Court or legal filing"


def test_intake_and_medication_list_are_clinical_kinds():
    assert LS.kind_of(f"{CLINIC}\nNEW PATIENT REGISTRATION\n{FILLER}", None) == "Intake form"
    assert LS.kind_of(f"{CLINIC}\nNEW PATIENT REGISTRATION\nName, address.", None) is None, "40 words"
    assert LS.kind_of(f"{CLINIC}\nMEDICATION LIST\n{FILLER}\nibuprofen 600 mg", None) is None


FILING_P1 = "SUPERIOR COURT OF THE STATE\nCOMPLAINT FOR DAMAGES\n1. Plaintiff resides in the county."
FILING_MORE = "{n}. Defendant did not stop at the signal and struck the plaintiff's vehicle. Damages exceed 25,000."


def test_a_titled_filing_carries_its_untitled_pages_as_one_run():
    c = residual_cut(FILING_P1, *(FILING_MORE.format(n=i) for i in range(2, 6)))
    assert [r.line for r in LS.listing(c, None)] == ["Court or legal filing (FILE: forms.pdf, p. 1-5)"]


def test_a_care_page_stops_a_run_and_nothing_after_it_rejoins():
    pages = [FILING_P1, FILING_MORE.format(n=2), "Patient presents with neck pain after the collision.",
             FILING_MORE.format(n=4)]  # fmt: skip
    assert [r.line for r in LS.listing(residual_cut(*pages), None)] == [
        "Court or legal filing (FILE: forms.pdf, p. 1-2)",
        "Other page without care content (FILE: forms.pdf, p. 4)",  # the general rule, never the filing's run
    ]


def test_a_continuation_stops_at_a_drug_a_value_a_visit_opening_or_another_title():
    for stop in (
        "Charges for ibuprofen.",
        "BP 150/90.",
        "Date of service: 04/02/2025\nRecheck.",
        "NOTICE OF MEDICAL LIEN\n",
    ):
        got = [r.line for r in LS.listing(residual_cut(FILING_P1, stop), None)]
        assert got[0] == "Court or legal filing (FILE: forms.pdf, p. 1)", stop


def test_a_page_naming_diagnoses_with_page_numbers_lists_as_an_index_of_diagnoses():
    index = "RECORDS INDEX\nM54.2 Cervicalgia ..... 14\nS13.4XXA Sprain of neck ..... 15\nM54.50 Low back pain ..... 22"
    assert LS.kind_of(index, None) == LS.INDEX_OF_DIAGNOSES
    assert LS.kind_of("RECORDS INDEX\n1. Office notes 1-40\n2. Imaging 41-55", None) == "Records index"


CLAIM_FORM = ("HEALTH INSURANCE CLAIM FORM\nAPPROVED BY NATIONAL UNIFORM CLAIM COMMITTEE\n1. MEDICARE MEDICAID\n"
              "1a. INSURED'S I.D. NUMBER 00X1234\n12. PATIENT'S OR AUTHORIZED PERSON'S SIGNATURE on file")  # fmt: skip
INSURER = ("Re: conditional payment letter\nMedicare Secondary Payer Recovery Contractor\n"
           "Our records show payments of 1,204.11 may be related to this claim. No action is needed.")  # fmt: skip
LAB_LIST = "ACCESSION LIST\nAccession Specimen Collected Received\n24-118 Blood 04/02 08:10 04/02 09:00\n24-119 Urine 04/02 08:12"
EEG_PAGE = "Montage: bipolar longitudinal\nSensitivity 7 uV/mm   30 mm/sec\nFp1-F3\nF3-C3\nC3-P3\nChannel 4"
MISC = ("Thank you for your request. Copies will be mailed within ten business days of the date we receive "
        "payment. No refunds are issued for duplicate requests made in error.")  # fmt: skip


def test_lists_an_insurance_claim_form_by_its_form_name_or_its_boxes():
    assert LS.kind_of(CLAIM_FORM, None) == PGK.CLAIM_FORM
    boxes = "Item 1a INSURED'S ID 00X1234\nItem 12 PATIENT'S OR AUTHORIZED PERSON'S SIGNATURE on file"
    assert LS.kind_of(boxes, None) == PGK.CLAIM_FORM


def test_lists_insurer_or_medicare_correspondence():
    assert LS.kind_of(INSURER, None) == PGK.INSURER
    adj = "Re: your client\nClaim number 55-0102 Policy number AZ-778\nPlease direct questions to the adjuster below."
    assert LS.kind_of(adj, None) == PGK.INSURER


def test_a_letter_of_medical_necessity_never_lists():
    letter = ("Re: claim number 55-0102, policy number AZ-778\nThe requested therapy is medically necessary for "
              "the diagnosis below. Please approve the request for the adjuster's file.")  # fmt: skip
    assert LS.kind_of(letter, None) is None


def test_lists_a_lab_accession_list_but_never_a_results_page():
    assert LS.kind_of(LAB_LIST, None) == PGK.LAB_LIST
    assert LS.kind_of(LAB_LIST + "\nWBC 11.2", None) is None
    assert LS.kind_of("Accession 24-118 Specimen blood Collected 04/02\nResult: glucose 212 mg/dL", None) is None


def test_lists_an_eeg_figure_page_but_never_its_interpretation():
    assert LS.kind_of(EEG_PAGE, None) == PGK.EEG_FIGURE
    assert LS.kind_of(EEG_PAGE + "\nInterpretation: normal awake record", None) is None
    assert LS.kind_of(EEG_PAGE + "\nImpression - mild slowing", None) is None


def test_an_untitled_page_without_care_lists_under_the_general_rule():
    assert LS.kind_of(MISC, None) == PGK.OTHER
    assert LS.kind_of(MISC + " The patient denies neck pain.", None) == PGK.OTHER, "a negated region is no care"


def test_the_general_rule_never_takes_a_page_with_care():
    for add in (" Neck pain is worse.", " Date of service: 04/02/2025.", " History of asthma.", " Plan reviewed.",
                " Encounter #41.", " Take ibuprofen.", " BP 130/80.", " Exam unremarkable."):  # fmt: skip
        assert LS.kind_of(MISC + add, None) is None, add
    assert LS.kind_of("REFERRAL\nReason for referral: evaluation and treatment.\n" + MISC, None) is None


def test_the_general_rules_pages_are_named_for_a_spot_check():
    rows = LS.listing(residual_cut(MISC, CLAIM_FORM, MISC.replace("ten", "five") + " Thanks."), None)
    assert LS.no_care_pages(rows) == [
        {"file_id": "forms.pdf", "file": "forms.pdf", "page": 1},
        {"file_id": "forms.pdf", "file": "forms.pdf", "page": 3},
    ]
    assert "no-care pages listed: 2 (relation.json no_care_pages)" in LG.lines(CUT.cut({}), {}, rows)


def test_three_prints_of_one_page_across_files_give_one_window_page_and_two_set_aside():
    text = MISC + " Signed by the custodian."
    c = CUT.cut({"a.pdf": doc(text), "b.pdf": doc(text), "c.pdf": doc(text)}, labels=Rows({}))
    assert [str(fc.file["id"]) for fc in c.files if fc.residual] == ["a.pdf"]
    asides = [(str(fc.file["id"]), ra.cover_file_id, ra.cover_page) for fc in c.files for ra in fc.aside]
    assert asides == [("b.pdf", "a.pdf", 1), ("c.pdf", "a.pdf", 1)], "both point to the root, never to a copy"
    where = LG.places(c, {}, LS.listing(c, None))
    assert {k: sorted(v) for k, v in where.items()} == {
        ("a.pdf", 1): ["listed"], ("b.pdf", 1): ["set aside"], ("c.pdf", 1): ["set aside"]}  # fmt: skip
    assert REC.set_aside_pages(c)[("b.pdf", 1)]["page"] == 1


def test_a_window_copy_keeps_the_lines_its_cover_lacks_as_its_addendum():
    a = f"{MISC}\n{MISC.replace('ten', 'twenty')}\n{MISC.replace('ten', 'thirty')}"
    b = a + "\nAddendum: a second copy went to counsel on request."
    c = CUT.cut({"a.pdf": doc(a), "b.pdf": doc(b)}, labels=Rows({}))
    fb = c.files[1]
    assert [t for _, _, t in fb.residual] == ["Addendum: a second copy went to counsel on request."]
    assert fb.aside and fb.aside[0].cover_file_id == "a.pdf"
    assert not CUT.partition_problems(None, c)


def test_a_copy_of_a_copy_points_to_the_root():
    base = f"{MISC}\n{MISC.replace('ten', 'twenty')}\n{MISC.replace('ten', 'thirty')}\n"
    root, near, nearer = f"{base} Reference 1.", f"{base} Reference 2.", f"{base} Reference 2. Copy."
    c = CUT.cut({"a.pdf": doc(root), "b.pdf": doc(near), "c.pdf": doc(nearer)}, labels=Rows({}))
    assert [(str(fc.file["id"]), ra.cover_file_id) for fc in c.files for ra in fc.aside] == [
        ("b.pdf", "a.pdf"), ("c.pdf", "a.pdf")]  # fmt: skip


def test_a_leaflet_naming_a_drug_keeps_the_full_item_test():
    assert LS.kind_of(LEAFLET + "\nTake ibuprofen with food.", None) is None


def test_the_ledger_places_every_page_on_a_sample():
    texts = {
        "clinic.pdf": doc(
            page(CLINIC, "09/10/2025", "Chief complaint: influenza"),
            page(SPINE, "09/12/2025", "Chief complaint: low back pain"),
            CONSENT,
            f"{CLINIC}\nNOTES\nSeen today for a recheck. {FILLER}",  # care: never a consent's continuation
        )
    }
    rows = {
        ("clinic.pdf", 1): {"facility": CLINIC, "dates": [{"d": "09/10/2025", "r": "service"}]},
        ("clinic.pdf", 2): {"facility": SPINE, "dates": [{"d": "09/12/2025", "r": "service"}]},
    }
    c = CUT.cut(texts, labels=Rows(rows))
    got, listed = decide(c), LS.listing(c, None)
    where = LG.places(c, got, listed)
    assert {k: sorted(v) for k, v in where.items()} == {
        ("clinic.pdf", 1): ["history"],
        ("clinic.pdf", 2): ["treatment"],
        ("clinic.pdf", 3): ["listed"],
        ("clinic.pdf", 4): ["window"],
    }
    assert LG.ledger_holds(c, got, listed)
    out = LG.lines(c, got, listed)
    assert "ledger: 0 pages in no place, 0 pages split between places (holds)" in out


# ---------------------------------------------------------------------------
# Wrong history and wrong listings found by the $0 measure (every value invented)
# ---------------------------------------------------------------------------
THERAPY = "DESERT BLOOM PHYSICAL THERAPY"


def session(printed: str, *body: str) -> CUT.Cut:
    text = f"{THERAPY}\nPHYSICAL THERAPY DAILY NOTE\nSession 7, {printed}\n" + "\n".join(body)
    row = {"dates": [{"d": printed, "r": "service"}], "facility": THERAPY}
    return CUT.cut({"pt.pdf": doc(text)}, labels=Rows({("pt.pdf", 1): row}))


def test_a_therapy_session_with_nausea_and_dizziness_during_exercises_is_treatment():
    c = session("09/10/2025", "Subjective: patient reports nausea and dizziness during exercises.",
                "Therapeutic exercise 30 minutes.")  # fmt: skip
    ((rel, _),) = by_date(c, decide(c)).values()
    assert rel == RL.TREATMENT
    assert RG.unrelated_hits("nausea and dizziness during exercises") == set()
    assert {"dizziness", "vertigo"} <= set(RG.SEQUELAE["headache"].split("|"))


def test_a_therapy_session_is_never_history_whatever_its_complaint():
    c = session("12/10/2025", "Chief complaint: cough", "Therapeutic exercise 30 minutes.")
    assert by_date(c, decide(c)) == {"2025-12-10": (RL.TREATMENT, RL.R4_TREATING)}


def test_nausea_vomiting_and_epigastric_pain_months_later_is_gi_history():
    c = visits(("CANYON RIDGE EMERGENCY", "07/10/2025", "Chief complaint: nausea, vomiting and epigastric pain"))
    assert by_date(c, decide(c)) == {"2025-07-10": (RL.HISTORY, RL.R5)}
    assert RG.unrelated_hits("nausea and vomiting") == set()


def test_a_facility_with_three_region_visits_treats_a_later_unrelated_complaint():
    c = visits((CLINIC, "04/01/2025", "Chief complaint: neck pain"), (CLINIC, "04/15/2025", "Chief complaint: neck pain"),
               (CLINIC, "05/01/2025", "Chief complaint: low back pain"), (CLINIC, "12/20/2025", "Chief complaint: cough"))  # fmt: skip
    assert by_date(c, decide(c))["2025-12-20"] == (RL.TREATMENT, RL.R4_TREATING)
    two = visits((CLINIC, "04/01/2025", "Chief complaint: neck pain"), (CLINIC, "04/15/2025", "Chief complaint: neck pain"),
                 (CLINIC, "12/20/2025", "Chief complaint: cough"))  # fmt: skip
    assert by_date(two, decide(two))["2025-12-20"] == (RL.HISTORY, RL.R5), "two treatment visits are not enough"


def test_r5_needs_the_unrelated_reason_on_a_primary_line():
    c = visits((CLINIC, "09/10/2025", "History of present illness: patient has a cough for a week.\nPlan: rest"))
    assert by_date(c, decide(c)) == {"2025-09-10": (RL.TREATMENT, RL.R6)}


CLINICAL_PROSE = " ".join(["The patient tolerated the session and the home program was reviewed today."] * 40)


def test_a_continuation_never_makes_a_long_page_blank_or_takes_it_into_a_clinical_kind_run():
    rows = LS.listing(residual_cut("Page 2 of 9", CLINICAL_PROSE), None)
    assert not any(r.kind == LS.BLANK and 2 in r.pages for r in rows)
    long = " ".join(["Payment is due at the time of service and may be billed to the account."] * 15)
    rows = LS.listing(residual_cut(CONSENT, long), None)
    assert not any(r.kind == "Consent form" and 2 in r.pages for r in rows)
    filing = "SUPERIOR COURT OF THE STATE\nCOMPLAINT FOR DAMAGES\nPlaintiff alleges the following."
    more = " ".join(["Defendant failed to stop at the signal and struck the vehicle of the plaintiff."] * 15)
    lines = [r.line for r in LS.listing(residual_cut(filing, more), None)]
    assert lines == ["Court or legal filing (FILE: forms.pdf, p. 1-2)"]


QEEG = ("Montage: bipolar longitudinal\nSensitivity 7 uV/mm\nFrontal alpha power 12.4 uV\n"
        "Temporal theta 3.1 Hz\nParietal beta 18.2\nOccipital delta 2.2")  # fmt: skip


def test_an_eeg_page_holding_report_values_or_prose_never_lists():
    assert LS.kind_of(EEG_PAGE, None) == PGK.EEG_FIGURE
    assert LS.kind_of(QEEG, None) is None
    assert LS.kind_of(EEG_PAGE + "\nz-score 2.1", None) is None
    assert LS.kind_of(EEG_PAGE + "\n" + " ".join(["channel"] * 60), None) is None, "60 raw words or more"


ITEMIZED = "\n".join(
    ["ITEMIZATION OF MEDICAL SERVICES", "Date of service  Code  Description  Amount"]
    + [f"04/{d:02d}/2025  97110  Therapeutic exercise  {120 + d}.00" for d in range(1, 9)]
    + ["S13.4XXA  M54.2", "Total 1,032.00"]
)


def test_an_itemization_of_services_is_billing_and_never_listed():
    assert PGK.itemization(ITEMIZED)
    assert not PGK.itemization(MISC)
    c = residual_cut(ITEMIZED, ITEMIZED.replace("04/", "05/"))
    assert LS.listing(c, None) == []
    assert c.files[0].residual_pages.get(1) == "billing"


def test_a_results_page_or_a_follow_up_line_never_lists():
    assert LS.kind_of(MISC + " Total score 24 of 30, 62nd percentile.", None) is None
    rows = "\n".join(f"Trial {i}: {20 + i} sec" for i in range(4))
    assert LS.kind_of(MISC + "\n" + rows, None) is None
    for line in ("Follow up in 2 weeks.", "Follow-up: 6 weeks", "Return in 3 months.", "RTC 4 weeks."):
        assert LS.kind_of(MISC + "\n" + line, None) is None, line


def test_a_window_copys_remainder_is_never_listed():
    a = f"{MISC}\n{MISC.replace('ten', 'twenty')}\n{MISC.replace('ten', 'thirty')}"
    c = CUT.cut({"a.pdf": doc(a), "b.pdf": doc(a + "\nA second copy went to counsel.")}, labels=Rows({}))
    assert c.files[1].residual
    assert not [r for r in LS.listing(c, None) if r.file_id == "b.pdf"]


def test_a_window_copy_dated_for_another_visit_keeps_its_date_line_as_addendum():
    table = "\n".join(f"Exercise {n}: bridges 3 sets of 10 reps, rows 3 sets of 12 reps, band walks" for n in range(6))
    banner = "Patient: Sample Patient DOB: 01/02/1980 MRN 5512 Visit {}"
    cover, copy = f"{banner.format('04/02/2025')}\n{table}", f"{banner.format('04/09/2025')}\n{table}"
    c = CUT.cut({"a.pdf": doc(cover), "b.pdf": doc(copy)}, labels=Rows({}))
    fb = c.files[1]
    assert fb.aside, "the copy is set aside"
    cover_dates = {d for _, _, t in c.files[0].residual for d in SG.dates_in(t)}
    taken = {d for a in fb.aside for _, _, t in a.section.lines for d in SG.dates_in(t)}
    assert taken <= cover_dates
    assert any("2025-04-09" in SG.dates_in(t) for _, _, t in fb.residual)


# ---------------------------------------------------------------------------
# Two incidents: a request covering two accidents uses every date of loss
# ---------------------------------------------------------------------------

SECOND = "2025-08-01"


def two(c: CUT.Cut, others: tuple[str, ...], injuries: str = "lumbar strain and neck strain", pre: str = "include"):
    return by_date(c, RL.decide(c, RL.Claim(injuries, INCIDENT, 45, pre, others)))


def test_two_incidents_r1_takes_a_loss_line_printing_either_date():
    c = visits((CLINIC, "09/10/2025", "Date of injury: 08/01/2025\nChief complaint: influenza"))
    assert two(c, (SECOND,))["2025-09-10"] == (RL.TREATMENT, RL.R1)
    assert two(c, ())["2025-09-10"] == (RL.HISTORY, RL.R5), "control: one incident, the loss line is another date"


def test_two_incidents_thirty_days_run_from_either_incident():
    c = visits((CLINIC, "08/20/2025", "Chief complaint: influenza"))
    assert two(c, (SECOND,))["2025-08-20"] == (RL.TREATMENT, RL.R4_DAYS)
    assert two(c, ())["2025-08-20"] == (RL.HISTORY, RL.R5)


def test_two_incidents_before_the_incident_means_before_the_earliest():
    c = visits(
        (CLINIC, "01/10/2025", "Chief complaint: influenza"),
        (CLINIC, "06/01/2025", "Chief complaint: influenza"),
    )
    got = RL.decide(c, RL.Claim("lumbar strain", SECOND, 45, "itemize_all", (INCIDENT,)))
    assert by_date(c, got) == {"2025-01-10": (RL.TREATMENT, RL.ITEMIZED), "2025-06-01": (RL.HISTORY, RL.R5)}


def test_two_incidents_seed_claim_regions_from_the_r1_visits_of_either():
    c = visits(
        (CLINIC, "08/02/2025", "Date of accident: 08/01/2025\nAssessment:\n1. Cervical strain"),
        (CLINIC, "02/10/2026", "Chief complaint: neck pain"),
    )
    assert two(c, (SECOND,), injuries="")["2026-02-10"] == (RL.TREATMENT, RL.R4_REGION)
    assert two(c, (), injuries="")["2026-02-10"] == (RL.TREATMENT, RL.NO_REGIONS)


def test_two_incidents_the_clot_window_runs_from_the_latest_incident_before_the_visit():
    c = visits((CLINIC, "12/01/2025", "Reason for visit: DVT of the left calf"))
    assert two(c, (SECOND,))["2025-12-01"] == (RL.TREATMENT, RL.R4_SEQUELA)
    assert two(c, ())["2025-12-01"] != (RL.TREATMENT, RL.R4_SEQUELA), "control: 272 days after the one incident"


def test_two_incidents_change_the_relation_key_and_one_keeps_it():
    one = RL.Claim("neck strain", INCIDENT)
    assert RL.Claim("neck strain", INCIDENT, others=()).key() == one.key()
    assert RL.Claim("neck strain", INCIDENT, others=(SECOND,)).key() != one.key()
    assert RL.Claim("neck strain", INCIDENT, others=(SECOND,)).dates == [INCIDENT, SECOND]


def test_the_job_carries_every_incident_date(tmp_path):
    import pytest
    import yaml

    from jobs.medchron import job as job_mod
    from jobs_testkit import job_yaml

    body = yaml.safe_load(job_yaml(tmp_path))
    first = body["incident"]["date"]
    assert job_mod.parse(body, path=tmp_path / "job.yaml").incident_dates == [first]
    body["incident"]["dates"] = ["2027-02-03", first]
    j = job_mod.parse(body, path=tmp_path / "job.yaml")
    assert (j.incident_date, j.other_incident_dates, j.incident_dates) == (first, ["2027-02-03"], [first, "2027-02-03"])
    body["incident"]["dates"] = ["02/03/2027"]
    with pytest.raises(job_mod.JobError, match="incident.dates"):
        job_mod.parse(body, path=tmp_path / "job.yaml")
