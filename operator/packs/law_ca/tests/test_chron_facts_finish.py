"""The code endings after the write check, and the fact list's briefs, at $0.

What it proves: a sentence a check marks wrong is removed and the row's clause written in its place; a
sentence holding a number no row holds is removed and the rows it stated appended plainly; an absent row is
appended; a shorter answer is kept only if shorter, and then every row is checked again and a dropped or
wrong row is put back; no number a row does not hold reaches the entry. The briefs are the old route's
words with the run's input and output files named.

Every name, word and number here is invented.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from packs.law_ca.chronology import common
from packs.law_ca.chronology.facts import briefs as FB, finish as NF, write as W
from packs.law_ca.chronology.facts.rows import Row

HEAD, EXAM, PLAN = "History of Present Illness", "Physical Examination", "Assessment & Plan"
HD = W.Headings((HEAD, EXAM, PLAN))
DATE = "03/04/2025"


def r(rid: str, fact: str, cat: str = "exam", neg: bool = False, **key: Any) -> Row:
    return Row(rid, cat, fact, neg, (("f1", "a.pdf", int(rid[1:])),), **key)


def para(heading: str, text: str, *rows: str) -> W.Para:
    return W.Para(heading, text, list(rows))


def test_a_sentence_that_states_a_negative_row_as_positive_is_replaced_by_the_rows_clause() -> None:
    rows = [r("R1", "no loss of consciousness", neg=True, concept="loss of consciousness"), r("R2", "neck pain 6/10")]
    paras = [para(EXAM, "Loss of consciousness was reported. Neck pain 6/10.", "R1", "R2")]
    assert NF.review(rows, paras, []).wrong == ["R1"]
    done = NF.endings(rows, paras, [], HD)
    assert done.replaced == ["R1"] and not done.appended and not done.conflicts
    assert [p.text for p in done.paras] == ["No loss of consciousness. Neck pain 6/10."]
    assert W.verdicts(rows, done.paras) == {"R1": "stated", "R2": "stated"}


def test_a_positive_sentence_for_a_negative_row_is_found_though_its_site_is_in_another_sentence() -> None:
    rows = [r("R1", "no tenderness of the lumbar spine", neg=True, site="lumbar spine")]
    paras = [para(EXAM, "The lumbar spine was examined. Tenderness was present.", "R1")]
    assert NF.review(rows, paras, []).verdicts == {"R1": "polarity"}
    done = NF.endings(rows, paras, [], HD)
    assert done.replaced == ["R1"] and not done.conflicts
    assert [p.text for p in done.paras] == ["The lumbar spine was examined. No tenderness of the lumbar spine."]


def test_a_sentence_holding_a_number_no_row_holds_is_removed_and_its_rows_appended() -> None:
    rows = [r("R1", "neck pain"), r("R2", "trapezius spasm")]
    paras = [para(EXAM, "Neck pain and trapezius spasm for three days. Tenderness was noted.", "R1", "R2")]
    assert NF.review(rows, paras, [DATE]).stray == ["3"]
    done = NF.endings(rows, paras, [DATE], HD)
    assert done.stray_removed == ["3"] and done.appended == ["R1", "R2"]
    assert [p.text for p in done.paras] == ["Tenderness was noted. Neck pain. Trapezius spasm."]
    assert NF.review(rows, done.paras, [DATE]).failing is False


def test_the_visits_own_date_is_no_stray_number() -> None:
    rows = [r("R1", "neck pain")]
    paras = [para(EXAM, f"Neck pain on {DATE}.", "R1")]
    assert NF.review(rows, paras, [DATE]).stray == [] and NF.endings(rows, paras, [DATE], HD).stray_removed == []


def test_an_absent_row_is_appended_in_its_categorys_paragraph() -> None:
    rows = [r("R1", "neck pain", "complaint"), r("R2", "trapezius spasm"), r("R3", "headache", "complaint")]
    paras = [para(HEAD, "Neck pain.", "R1"), para(EXAM, "Trapezius spasm.", "R2")]
    done = NF.endings(rows, paras, [], HD)
    assert done.appended == ["R3"] and [p.text for p in done.paras] == ["Neck pain. Headache.", "Trapezius spasm."]
    assert done.paras[0].rows == ["R1", "R3"], "named there, so its pages are cited"


def test_endings_on_a_clean_answer_change_nothing() -> None:
    rows = [r("R1", "neck pain"), r("R2", "pulse 88")]
    paras = [para(EXAM, "Neck pain. Pulse 88.", "R1", "R2")]
    done = NF.endings(rows, paras, [], HD)
    assert done.paras == paras and not (done.replaced or done.stray_removed or done.appended or done.conflicts)


def asker(answers: list[list[dict[str, Any]]]) -> tuple[Any, list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []

    def ask(user: str, parse: Any, _key: str) -> Any:
        seen.append(json.loads(user))
        return parse({"paragraphs": answers[min(len(seen), len(answers)) - 1]}, 0)

    return ask, seen


def test_a_kept_shorter_answer_is_checked_again_and_a_wrong_sentence_in_it_replaced() -> None:
    rows = [r("R1", "no loss of consciousness", neg=True, concept="loss of consciousness"), r("R2", "neck pain")]
    long = [{"heading": EXAM, "text": "No loss of consciousness. Neck pain. " + "Neck pain was reported. " * 6,
             "rows": ["R1", "R2"]}]  # fmt: skip
    short = [{"heading": EXAM, "text": "Loss of consciousness. Neck pain.", "rows": ["R1", "R2"]}]
    ask, seen = asker([long, short])
    w = NF.write_group(ask, rows, HD, "v1", 3.0, [])
    assert [q["task"] for q in seen] == ["write", "shorten"] and not w.refused
    assert w.replaced == ["R1"] and [p.text for p in w.paras] == ["No loss of consciousness. Neck pain."]


def test_a_shorter_answer_with_a_new_stray_number_is_refused_and_the_entry_holds_no_stray() -> None:
    rows = [r("R1", "neck pain"), r("R2", "trapezius spasm")]
    long = [{"heading": EXAM, "text": "Neck pain. Trapezius spasm. " + "Neck pain was reported. " * 6,
             "rows": ["R1", "R2"]}]  # fmt: skip
    short = [{"heading": EXAM, "text": "Neck pain, trapezius spasm, 2 sites.", "rows": ["R1", "R2"]}]
    ask, seen = asker([long, short])
    w = NF.write_group(ask, rows, HD, "v1", 3.0, [])
    assert [q["task"] for q in seen] == ["write", "shorten"] and w.refused == 1 and w.stray == []
    assert w.paras[0].text == long[0]["text"].strip()


def test_nothing_a_row_does_not_hold_reaches_the_entry() -> None:
    rows = [r("R1", "pulse 88 beats per minute", "vital", concept="pulse"), r("R2", "neck pain")]
    bad = [{"heading": EXAM, "text": "Pulse 92 beats per minute at 14:05. No neck pain. Seen 2 times.",
            "rows": ["R1", "R2"]}]  # fmt: skip
    ask, seen = asker([bad])
    w = NF.write_group(ask, rows, HD, "v1", 30.0, [])
    assert [q["task"] for q in seen] == ["write", "repair"]
    assert w.stray == [] and NF.review(rows, w.paras, []).failing is False
    assert "92" not in w.paras[0].text and "No neck pain" not in w.paras[0].text, w.paras[0].text


# ---- briefs ---------------------------------------------------------------------------------------------
@pytest.fixture
def v4(monkeypatch: pytest.MonkeyPatch) -> None:
    """Briefs at v4, as the release that wires the fact list will plan new jobs; until then no job reads them."""
    monkeypatch.setattr(common, "BRIEFS", "v4")


def test_no_job_is_served_a_fact_list_brief_until_the_brief_version_is_raised() -> None:
    assert common.BRIEFS == "v3"
    with pytest.raises(common.BriefTooNew):
        common.brief("facts", "v4")


def test_the_briefs_come_with_v4_and_not_before(v4: None) -> None:
    for name in ("facts", "gap", "write_visit", "repair"):
        assert common.brief(name, "v4")
        with pytest.raises(FileNotFoundError):
            common.brief(name, "v3")


def test_each_brief_names_its_input_and_its_one_answer_file(v4: None) -> None:
    facts, gap = FB.facts("v4"), FB.gap("v4")
    assert "inputs/pages.txt" in facts and "{out_dir}/rows.json" in facts and "Write tool" in facts
    assert gap.startswith(common.brief("gap", "v4").rstrip()) and gap.endswith(facts), "its task, then the rules"
    assert "inputs/pages.txt holds the pages, then, after the line" in gap
    write = FB.write_visit("v4", HD, "the Subject Incident")
    assert "inputs/request.json" in write and "{out_dir}/write.json" in write
    assert f"spelled exactly: {HEAD} / {EXAM} / {PLAN}." in write and "`the Subject Incident`" in write
    assert "{{" not in write and "—" not in facts + gap + write
    repair = FB.repair("v4")
    assert "inputs/request.json" in repair and "{out_dir}/repair.json" in repair and "Write tool" in repair


def test_the_write_brief_needs_the_firms_menu_and_its_word_for_the_incident(v4: None) -> None:
    with pytest.raises(ValueError):
        FB.write_visit("v4", W.Headings(()), "the Subject Incident")
    with pytest.raises(ValueError):
        FB.write_visit("v4", HD, " ")


def test_a_heading_spelled_with_and_is_read_as_its_menu_heading() -> None:
    """The old route's copy (``merge_falsify.Headings``) read only the reply's heading this way, so a menu
    heading spelled with "and" never matched and every reply naming it was refused. This copy differs there
    on purpose."""
    hd = W.Headings(("Assessment and Plan",))
    assert hd.canon_heading("assessment & plan:") == "Assessment and Plan"
    assert hd.canon_heading("Assessment and  Plan") == "Assessment and Plan" and hd.canon_heading("Plan") is None


def test_an_answer_over_one_point_one_times_its_ceiling_is_asked_once_to_be_shorter() -> None:
    rows = [r(f"R{n}", f"finding number {n}") for n in range(1, 11)]  # a ceiling of 95 words
    text = " ".join(f"Finding number {n}." for n in range(1, 11))  # 30 words

    def answer(extra: int) -> list[dict[str, Any]]:
        return [{"heading": EXAM, "text": text + " Noted." * extra, "rows": [x.id for x in rows]}]

    for extra, shortened in ((74, 0), (75, 1)):  # 30 + 74 = 104 words is within 1.1 x 95; 105 is over
        ask, seen = asker([answer(extra), answer(0)])
        w = NF.write_group(ask, rows, HD, "v1", 9.5, [])
        assert w.ceiling == 95 and w.shortened == shortened, (extra, [q["task"] for q in seen])


def test_up_to_250_rows_are_one_request_and_more_are_one_per_heading_group() -> None:
    cats = ("history", "exam", "result", "impression", "plan")
    rows = [r(f"R{n}", f"finding {n}", cats[n % 5]) for n in range(1, 252)]
    assert W.groups(rows[:250]) == [rows[:250]]
    got = W.groups(rows)
    assert len(got) == 5 and sorted(x.id for g in got for x in g) == sorted(x.id for x in rows)
    assert all(len({x.cat for x in g}) == 1 for g in got), "disjoint, by heading group"
