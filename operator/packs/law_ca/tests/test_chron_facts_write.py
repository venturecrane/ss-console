"""The fact list's write: its two-level check, its in-paragraph append and its citations, at $0.

Ported from the old route's ``runners/jobs/tests/test_visit_fact_write.py``; the old route's readers of the
citation form (``assemble``, ``merge_falsify``) are not the kind's, so their checks stay with the old copy,
and a row still wrong after the repair is now replaced in place (``finish``), not appended beside it.

What it proves: a row the writer rephrased, or wrote over two sentences of one
paragraph, is stated and never appended; a row written as one item of a list
sentence is stated; a row truly absent after the repair is appended as one
sentence at the end of its category's paragraph and shares its citation; an
entry carries ONE citation per paragraph, pages as ranges.

Every name, word and number here is invented.
"""

from __future__ import annotations

import json
from typing import Any

from packs.law_ca.chronology.facts import briefs as FB, check as FC, finish as NF, write as FW
from packs.law_ca.chronology.facts.numbers import CITES, cite_text
from packs.law_ca.chronology.facts.rows import Row

HEAD, EXAM, PLAN = "History of Present Illness", "Physical Examination", "Assessment and Plan"
HD = FW.Headings((HEAD, EXAM, PLAN))


def r(rid: str, fact: str, cat: str = "exam", pages: tuple[int, ...] = (1,), file: str = "a.pdf", **key: Any) -> Row:
    return Row(rid, cat, fact, bool(key.pop("neg", False)), tuple(("f1", file, p) for p in pages), **key)


def asker(answers: list[list[dict[str, Any]]]) -> tuple[Any, list[dict[str, Any]]]:
    """A scripted write: each request answered by the next paragraphs of `answers` (the last one repeats)."""
    seen: list[dict[str, Any]] = []

    def ask(user: str, validate: Any, _key: str) -> Any:
        seen.append(json.loads(user))
        return validate({"paragraphs": answers[min(len(seen), len(answers)) - 1]}, 0)

    return ask, seen


def test_a_rephrased_row_is_stated_and_never_repaired_or_appended() -> None:
    rows = [r("R1", "moderate left knee swelling after prolonged standing", concept="knee swelling", side="left")]
    text = "Prolonged standing preceded the knee swelling. The swelling was moderate and on the left."
    assert FC.missing_rows(rows, text), "no one sentence states it: the sentence level alone would append it"
    ask, seen = asker([[{"heading": EXAM, "text": text, "rows": ["R1"]}]])
    w = NF.write_group(ask, rows, HD, "v1", 30.0, [])
    assert [q["task"] for q in seen] == ["write"] and not w.appended and not w.absent
    assert w.paras[0].text == text


def test_a_row_split_over_two_sentences_of_one_paragraph_is_accepted() -> None:
    row = r("R1", "left neck pain rated 7/10, worsened by rotation", "complaint", concept="neck pain", side="left")
    para = "Neck pain worsened by rotation was reported. Neck: 7/10, on the left."
    assert FC.missing_rows([row], para) and FW.in_paragraph(row, para)
    assert not FW.in_paragraph(row, "Neck pain worsened by rotation was reported. Neck: 7/10."), "side"
    assert not FW.in_paragraph(row, "Neck pain worsened by rotation was reported. It was rated 7/10 on the left."), (
        "a number needs the row's own word in its sentence; a pronoun is not checked"
    )
    assert not FW.in_paragraph(row, "Neck pain worsened by rotation on the left was reported."), "number"
    assert not FW.unstated([row], [FW.Para(HEAD, para, ["R1"])])


def test_a_negated_row_needs_its_cue_in_the_sentence_of_its_finding() -> None:
    row = r("R1", "no numbness in the right hand", neg=True, concept="numbness", site="hand", side="right")
    assert FW.in_paragraph(row, "The right hand was examined. There was no numbness in the right hand.")
    assert not FW.in_paragraph(row, "The right hand was examined. There was no numbness in it."), "site in the negation"
    assert not FW.in_paragraph(row, "There was no swelling of the right hand. Numbness was reported.")


def test_list_rows_in_one_sentence_pass_the_check() -> None:
    rows = [r("R1", "past surgical history: knee arthroscopy in 2016", "history"),
            r("R2", "past surgical history: tonsillectomy in childhood", "history"),
            r("R3", "ondansetron 4 mg IV ordered at 10:12", "treatment"),
            r("R4", "ondansetron 4 mg IV given at 10:30", "treatment"),
            r("R5", "ketorolac 15 mg IV given at 10:41", "treatment"),
            r("R6", "fall risk screen: low", "exam"), r("R7", "depression screen negative", "exam")]  # fmt: skip
    paras = [FW.Para(HEAD, "Past surgical history: knee arthroscopy in 2016, tonsillectomy in childhood.", ["R1", "R2"]),
             FW.Para(EXAM, "Screens: fall risk low, depression screen negative.", ["R6", "R7"]),
             FW.Para(PLAN, "Ondansetron 4 mg IV was ordered at 10:12 and given at 10:30; ketorolac 15 mg IV was "
                           "given at 10:41.", ["R3", "R4", "R5"])]  # fmt: skip
    assert FW.unstated(rows, paras) == []


def test_a_truly_absent_row_is_appended_inside_its_category_paragraph_with_a_merged_citation() -> None:
    rows = [r("R1", "neck pain", "complaint", (1,)), r("R2", "headache at the back of the head", "complaint", (5,)),
            r("R3", "trapezius spasm", "exam", (3,))]  # fmt: skip
    answer = [{"heading": HEAD, "text": "Neck pain.", "rows": ["R1"]},
              {"heading": EXAM, "text": "Trapezius spasm.", "rows": ["R3"]}]  # fmt: skip
    ask, seen = asker([answer])
    w = NF.write_group(ask, rows, HD, "v1", 9.5, [])
    assert [q["task"] for q in seen] == ["write", "repair"] and w.appended == ["R2"] and w.absent == ["R2"]
    assert [(p.heading, p.text, p.rows) for p in w.paras] == [
        (HEAD, "Neck pain. Headache at the back of the head.", ["R1", "R2"]),
        (EXAM, "Trapezius spasm.", ["R3"]),
    ], "appended as a sentence of its category's paragraph, never a paragraph of its own"
    text = FW.entry("03/04/2025", "Northgate Clinic", w.paras, {x.id: x for x in rows})
    assert "Neck pain. Headache at the back of the head. (FILE: a.pdf, p. 1, 5)" in text, text
    assert text.count("(FILE:") == 2


#: A sample entry as a writer answers it: a paragraph a subject, pages overlapping across paragraphs.
SAMPLE = [
    (HEAD, "Neck pain began after the incident.", [("a.pdf", 2), ("a.pdf", 3)]),
    (HEAD, "Headache at the back of the head.", [("a.pdf", 3), ("b.pdf", 7)]),
    (HEAD, "Past surgical history: knee arthroscopy in 2016.", [("a.pdf", 4)]),
    (EXAM, "Trapezius spasm on the left.", [("a.pdf", 5)]),
    (EXAM, "Cervical range of motion reduced.", [("a.pdf", 5), ("a.pdf", 6)]),
    (EXAM, "Blood pressure 132/84.", [("a.pdf", 2)]),
    (PLAN, "Cervical strain.", [("a.pdf", 8)]),
    (PLAN, "Physical therapy twice a week.", [("a.pdf", 8), ("b.pdf", 9)]),
    (PLAN, "Follow up in two weeks.", [("a.pdf", 9)]),
]


def sample() -> tuple[list[FW.Para], dict[str, Row]]:
    paras, by_id = [], {}
    for n, (h, text, pages) in enumerate(SAMPLE, 1):
        by_id[f"R{n}"] = Row(f"R{n}", "exam", text, False, tuple(("f", f, p) for f, p in pages))
        paras.append(FW.Para(h, text, [f"R{n}"]))
    return paras, by_id


def test_one_citation_per_paragraph_with_ranges_cuts_the_citation_words() -> None:
    paras, by_id = sample()
    before = sum(len(cite_text({(c[1], c[2]) for c in by_id[p.rows[0]].cites}).split()) for p in paras)
    text = FW.entry("03/04/2025", "Northgate Clinic", paras, by_id)
    after = FW.cite_words(text)
    assert (before, after) == (44, 21), (before, after)  # one citation a writer paragraph, then one a paragraph
    blocks = [b for b in text.split("\n\n") if CITES.search(b)]
    assert len(blocks) == 3, text
    assert blocks[0].endswith("(FILE: a.pdf, p. 2-4) (FILE: b.pdf, p. 7)"), blocks[0]
    assert blocks[1].endswith("(FILE: a.pdf, p. 2, 5-6)"), blocks[1]
    assert blocks[2].endswith("(FILE: a.pdf, p. 8-9) (FILE: b.pdf, p. 9)"), blocks[2]
    assert FC.words(text) == FW.words(paras), "the citations change no counted word"


def test_the_citation_form_names_every_page_of_every_row_once() -> None:
    paras, by_id = sample()
    text = FW.entry("03/04/2025", "Northgate Clinic", paras, by_id)
    cited = set()
    for bracket in CITES.findall(text):
        name, _, spec = bracket[len("(FILE: ") : -1].partition(", p. ")
        for part in spec.split(", "):
            lo, _, hi = part.partition("-")
            cited |= {(name, p) for p in range(int(lo), int(hi or lo) + 1)}
    assert cited == {(c[1], c[2]) for row in by_id.values() for c in row.cites}


def test_joined_paragraphs_stop_at_the_word_limit() -> None:
    long = " ".join(["word"] * 300)
    got = FW.joined([FW.Para(HEAD, long, ["R1"]), FW.Para(HEAD, long, ["R2"]), FW.Para(HEAD, "Short.", ["R3"])])
    assert [p.rows for p in got] == [["R1"], ["R2", "R3"]]


# ---- review fixes: the paragraph level --------------------------------------------------
def test_a_paragraph_that_only_negates_a_positive_row_does_not_state_it() -> None:
    row = r("R1", "tenderness lumbar spine", concept="tenderness", site="lumbar spine")
    assert not FW.in_paragraph(row, "The back was examined. No tenderness of the lumbar spine.")
    assert FW.in_paragraph(row, "The back was examined. Tenderness of the lumbar spine.")


def test_a_negated_row_needs_its_site_in_the_negating_sentence() -> None:
    row = r("R1", "no tenderness lumbar spine", neg=True, concept="tenderness", site="lumbar spine")
    assert not FW.in_paragraph(row, "Tenderness of the lumbar spine. No tenderness of the knee.")
    assert FW.in_paragraph(row, "The back was examined. No tenderness of the lumbar spine.")


def test_a_paragraph_pairs_each_number_with_its_own_rows_words() -> None:
    neck = r("R1", "neck pain 8/10", "complaint")
    para = "Neck pain 3/10 was reported. Back pain 8/10 was reported."
    assert not FW.in_paragraph(neck, para)
    assert FW.in_paragraph(neck, "Neck pain was reported. Neck: 8/10.")


# ---- a row stated twice: one shorter request removes the second statement -----------------------
HIST = "past surgical history: knee arthroscopy in 2016"


def test_a_row_stated_in_two_paragraphs_is_reduced_to_one_and_still_passes_the_check() -> None:
    rows = [r("R1", HIST, "history"), r("R2", "trapezius spasm", "exam", (2,))]
    twice = [{"heading": HEAD, "text": "Past surgical history: knee arthroscopy in 2016.", "rows": ["R1"]},
             {"heading": EXAM, "text": "Trapezius spasm. Past surgical history: knee arthroscopy in 2016.",
              "rows": ["R2"]}]  # fmt: skip
    once = [twice[0], {"heading": EXAM, "text": "Trapezius spasm.", "rows": ["R2"]}]
    ask, seen = asker([twice, once])
    w = NF.write_group(ask, rows, HD, "v1", 30.0, [])
    assert [q["task"] for q in seen] == ["write", "shorten"] and seen[1]["restated"] == ["R1"]
    assert w.restated == ["R1"] and not w.refused and [p.text for p in w.paras][1] == "Trapezius spasm."
    assert FW.unstated(rows, w.paras) == [] and FW.restated(rows, w.paras) == []


def test_a_shorter_answer_that_drops_the_restated_row_entirely_is_kept_and_the_row_appended_once() -> None:
    rows = [r("R1", HIST, "history"), r("R2", "trapezius spasm", "exam", (2,))]
    twice = [{"heading": HEAD, "text": "Past surgical history: knee arthroscopy in 2016.", "rows": ["R1"]},
             {"heading": EXAM, "text": "Trapezius spasm. Past surgical history: knee arthroscopy in 2016.",
              "rows": ["R2"]}]  # fmt: skip
    ask, seen = asker([twice, [{"heading": EXAM, "text": "Trapezius spasm.", "rows": ["R2"]}]])
    w = NF.write_group(ask, rows, HD, "v1", 30.0, [])
    assert [q["task"] for q in seen] == ["write", "shorten"] and not w.refused
    assert w.appended == ["R1"] and FW.unstated(rows, w.paras) == []
    assert FW.restated(rows, w.paras) == [], "stated once, by code"


def test_a_shorter_answer_that_adds_a_stray_number_or_is_not_shorter_is_refused() -> None:
    rows = [r("R1", HIST, "history"), r("R2", "trapezius spasm", "exam", (2,))]
    twice = [{"heading": HEAD, "text": "Past surgical history: knee arthroscopy in 2016.", "rows": ["R1"]},
             {"heading": EXAM, "text": "Trapezius spasm. Past surgical history: knee arthroscopy in 2016.",
              "rows": ["R2"]}]  # fmt: skip
    stray = [twice[0], {"heading": EXAM, "text": "Trapezius spasm, 3 sites.", "rows": ["R2"]}]
    longer = [twice[0], {"heading": EXAM, "text": twice[1]["text"] + " Trapezius spasm was noted again.",
                         "rows": ["R2"]}]  # fmt: skip
    for answer in (stray, longer):
        ask, seen = asker([twice, answer])
        w = NF.write_group(ask, rows, HD, "v1", 30.0, [])
        assert [q["task"] for q in seen] == ["write", "shorten"] and w.refused == 1
        assert [p.text for p in w.paras] == [p["text"] for p in twice] and not w.appended


def test_an_impression_row_that_repeats_a_finding_row_is_untouched() -> None:
    rows = [r("R1", "lumbar radiculopathy", "exam"), r("R2", "lumbar radiculopathy", "impression"),
            r("R3", "cervical paraspinal tenderness", "exam"), r("R4", "cervical strain", "impression")]  # fmt: skip
    answer = [{"heading": EXAM, "text": "Lumbar radiculopathy. Cervical paraspinal tenderness.", "rows": ["R1", "R3"]},
              {"heading": PLAN, "text": "Lumbar radiculopathy. Cervical strain.", "rows": ["R2", "R4"]}]  # fmt: skip
    ask, seen = asker([answer])
    w = NF.write_group(ask, rows, HD, "v1", 30.0, [])
    assert [q["task"] for q in seen] == ["write"] and w.restated == [] and not w.shortened
    assert [p.text for p in w.paras] == [a["text"] for a in answer]


SWELL = "left knee swelling rated 6/10"
PULSE, RESP = "pulse 88 beats per minute", "respiratory rate 18 breaths per minute"


def test_a_row_stated_with_a_pronoun_is_neither_repaired_nor_appended() -> None:
    rows = [r("R1", SWELL, concept="knee swelling", side="left")]
    text = "Left knee swelling was noted. It was rated 6/10."
    assert FC.verdict(rows[0], [text], rows) == "loose"
    ask, seen = asker([[{"heading": EXAM, "text": text, "rows": ["R1"]}]])
    w = NF.write_group(ask, rows, HD, "v1", 30.0, [])
    assert [q["task"] for q in seen] == ["write"], "a loose row is stated: no repair"
    assert not w.appended and not w.conflicts and not w.absent and w.loose == ["R1"]
    assert w.paras[0].text == text


def test_a_swapped_number_goes_to_the_repair_as_a_correction_and_if_uncorrected_is_replaced_by_code() -> None:
    rows = [r("R1", PULSE, "vital", concept="pulse"), r("R2", RESP, "vital", concept="respiratory rate")]
    swapped = [{"heading": EXAM, "text": "Pulse 18 beats per minute. Respiratory rate 88 breaths per minute.",
                "rows": ["R1", "R2"]}]  # fmt: skip
    ask, seen = asker([swapped])
    w = NF.write_group(ask, rows, HD, "v1", 30.0, [])
    assert [q["task"] for q in seen][:2] == ["write", "repair"]
    assert seen[1]["wrong"] == ["R1", "R2"] and "missing" not in seen[1], "a correction, never an addition"
    assert w.replaced == ["R1"] and w.appended == ["R2"] and not w.conflicts and not w.absent
    assert w.paras[0].text == "Pulse 88 beats per minute. Respiratory rate 18 breaths per minute.", w.paras[0].text
    assert FW.verdicts(rows, w.paras) == {"R1": "stated", "R2": "stated"}

    fixed = [{"heading": EXAM, "text": "Pulse 88 beats per minute. Respiratory rate 18 breaths per minute.",
              "rows": ["R1", "R2"]}]  # fmt: skip
    ask, seen = asker([swapped, fixed])
    w = NF.write_group(ask, rows, HD, "v1", 30.0, [])
    assert [q["task"] for q in seen] == ["write", "repair"] and not w.replaced and not w.appended


def test_a_shorter_answer_that_leaves_rows_loose_is_accepted() -> None:
    rows = [r("R1", SWELL, concept="knee swelling", side="left")]
    long = [
        {
            "heading": EXAM,
            "text": "Left knee swelling rated 6/10 was noted on examination of the knee today, "
            "with the swelling of the left knee described in detail and rated 6/10 by the patient.",
            "rows": ["R1"],
        }
    ]
    short = [{"heading": EXAM, "text": "Left knee swelling was noted. It was rated 6/10.", "rows": ["R1"]}]
    ask, seen = asker([long, short])
    w = NF.write_group(ask, rows, HD, "v1", 3.0, [])
    assert [q["task"] for q in seen] == ["write", "shorten"]
    assert not w.refused and w.paras[0].text == short[0]["text"] and w.loose == ["R1"] and not w.appended


def test_restated_rows_are_removed_by_the_shorten_even_when_left_loose() -> None:
    rows = [r("R1", SWELL, concept="knee swelling", side="left"), r("R2", "trapezius spasm", "exam", (2,))]
    twice = [
        {"heading": HEAD, "text": "Left knee swelling rated 6/10.", "rows": ["R1"]},
        {"heading": EXAM, "text": "Trapezius spasm. Left knee swelling rated 6/10.", "rows": ["R2"]},
    ]
    once = [{"heading": HEAD, "text": "Left knee swelling was noted. It was rated 6/10.", "rows": ["R1"]},
            {"heading": EXAM, "text": "Trapezius spasm.", "rows": ["R2"]}]  # fmt: skip
    ask, seen = asker([twice, once])
    w = NF.write_group(ask, rows, HD, "v1", 30.0, [])
    assert [q["task"] for q in seen] == ["write", "shorten"] and seen[1]["restated"] == ["R1"]
    assert not w.refused and [p.text for p in w.paras] == [p["text"] for p in once]
    assert FW.restated(rows, w.paras) == [] and w.loose == ["R1"]


SLASH_MENU = FW.Headings(("Chief Complaint", "Discharge / Discontinuation in Care", "Assessment and Plan"))


def test_a_half_of_a_firm_heading_that_holds_a_slash_is_read_as_that_heading() -> None:
    """A real build (2026-12-09): the menu was joined by " / ", the agent read the firm's "Discharge /
    Discontinuation in Care" as two headings and wrote "Discharge"; no whole heading matched, so the write
    answer was refused twice and the job stopped."""
    for line in ("Discharge", "Discontinuation in Care", "discharge:", "Discharge / Discontinuation in Care"):
        assert SLASH_MENU.canon_heading(line) == "Discharge / Discontinuation in Care", line
    assert SLASH_MENU.canon_heading("Follow-up") is None and SLASH_MENU.canon_heading("") is None
    answer = {"paragraphs": [{"heading": "Discharge", "text": "Finding.", "rows": ["R1"]}]}
    paras = FW.paragraphs(answer, [r("R1", "finding")], SLASH_MENU)
    assert paras is not None and paras[0].heading == "Discharge / Discontinuation in Care"


def test_a_half_two_slash_headings_share_names_neither() -> None:
    hd = FW.Headings(("Discharge / Discontinuation in Care", "Discharge / Transfer"))
    assert hd.canon_heading("Discharge") is None
    assert hd.canon_heading("Transfer") == "Discharge / Transfer"


def test_the_menu_cannot_be_read_as_more_headings_than_it_has() -> None:
    for hd in (SLASH_MENU, HD, FW.Headings(("A | B", "C / D", "E"))):
        # the menu adds no " / " of its own between headings, so a slash read is a heading's own
        assert hd.menu().count(" / ") == sum(h.count(" / ") for h in hd.canon), hd.menu()
        sep = hd.separator()
        assert [h.strip() for h in hd.menu().split(sep.strip())] == list(hd.canon)
        assert " / " not in sep and all(sep.strip() not in h for h in hd.canon)
    assert "Discharge / Discontinuation in Care" in FB.write_visit("v4", SLASH_MENU, "the Subject Incident")
