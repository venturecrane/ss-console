"""The last step of a visit drops a sentence that repeats another word for word
(invented values). The review cases of 12-03 must all keep both sentences."""

from types import SimpleNamespace

import pytest

from jobs.stages import visit_once_check as C, visit_once_collapse as VC
from jobs.stages.visit_once_compose import Sent

P1, P2, P3 = (1, 4), (1, 9), (2, 9)


def _s(text, *pages, h="Exam"):
    return Sent(text, frozenset(pages), [text[:6]], h)


def test_a_repeat_is_dropped_and_its_page_kept():
    got = VC.collapse([_s("Cervical tenderness noted.", P1), _s("cervical tenderness noted", P2)])
    assert [s.text for s in got] == ["Cervical tenderness noted."] and got[0].pages == {P1, P2}


@pytest.mark.parametrize(
    "keep, other",
    [
        ("Ruled out fracture of the left wrist.", "Fracture of the left wrist."),
        ("Family history of diabetes and hypertension.", "Diabetes."),
        ("Neck pain resolved after the injection.", "Neck pain."),
        ("Ondansetron 4 mg and morphine 2 mg given.", "Morphine 4 mg given."),
        ("Morphine 4 mg IV at 13:00; ondansetron 4 mg IV at 09:00.", "Morphine 4 mg IV at 09:00."),
        ("BP 120/80 on 3/14/2024 and 140/90 on 4/2/2024.", "BP 140/90 on 3/14/2024."),
        ("Left knee pain and right shoulder pain.", "Right knee pain."),
        ("Disc herniation at C6-7; disc bulge at C5-6.", "Disc bulge at C6-7."),
        ("No swelling of the left wrist; fracture of the right wrist.", "No fracture of the left wrist."),
        ("Possible sprain of the right ankle; fracture of the left wrist.", "Possible fracture of the left wrist."),
        ("Straight leg raise positive on the left, negative on the right.", "Straight leg raise negative on the left."),
        ("Lumbar strain diagnosed.", "Diagnosed lumbar strain."),
        ("No fracture of the distal radius.", "Fracture of the distal radius."),
        ("Patient was rear-ended by the other driver.", "Patient rear-ended the other driver."),
        ("Struck by a car.", "Struck a car."),
        ("Transferred from Banner to HonorHealth.", "Transferred to Banner from HonorHealth."),
        ("Referred to Dr. Lee by Dr. Kim.", "Referred by Dr. Lee to Dr. Kim."),
        ("Fracture or dislocation of the wrist suspected.", "Fracture and dislocation of the wrist suspected."),
        ("Patient is on blood thinners.", "Patient was on blood thinners."),
        ("Pain began before this accident.", "Pain began before that accident."),
        ("Take 1/2 tablet.", "Take 1.2 tablet."),
        ("Seen at 10:30.", "Seen 10.30."),
        ("Pain improved from 8/10 to 4/10.", "Pain improved to 8/10 from 4/10."),
    ],
)
def test_a_different_fact_is_never_dropped(keep, other):
    for pages in ((P1, P2), (P1, P1)):  # nor on one page
        assert len(VC.collapse([_s(keep, pages[0]), _s(other, pages[1])])) == 2
        assert len(VC.collapse([_s(other, pages[0]), _s(keep, pages[1])])) == 2
    para = C.Para("u1", "Exam", keep + " (Exhibit 1 - p. 4)", C.cites_of("(Exhibit 1 - p. 4)"))
    assert len(VC.drop_said([_s(other, P1)], [para])) == 1


def test_a_repeat_under_another_heading_is_kept():
    assert len(VC.collapse([_s("Lumbar strain.", P1, h="History"), _s("Lumbar strain.", P2, h="Assessment")])) == 2


def test_the_same_value_line_on_many_pages_is_written_once_citing_every_page():
    got = VC.collapse([_s("Pain 7/10.", P1), _s("Pain 7/10.", P2), _s("Pain 7/10.", P3), _s("Pain 3/10.", P2)])
    assert [(s.text, s.pages) for s in got] == [
        ("Pain 7/10.", frozenset({P1, P2, P3})),
        ("Pain 3/10.", frozenset({P2})),
    ]


def _entry(*paras):
    return SimpleNamespace(paras=[C.Para(f"u{i}", h, raw, C.cites_of(raw)) for i, (h, raw) in enumerate(paras)])


def test_an_entry_that_says_nothing_twice_states_once():
    e = _entry(("Exam", "Neck pain. Lumbar spasm. (Exhibit 1 - p. 4)"), ("Assessment", "Neck pain. (Exhibit 1 - p. 4)"))
    assert VC.states_once(e)


def test_an_entry_repeating_a_line_under_one_heading_does_not():
    e = _entry(("Exam", "GCS 15. (Exhibit 1 - p. 4)"), ("Exam", "The GCS 15. (Exhibit 1 - p. 9)"))
    assert not VC.states_once(e)


def test_a_put_back_sentence_drops_a_repeat_only_under_its_own_citation():
    para = C.Para("u1", "Exam", "Pain rated 7/10. (Exhibit 1 - p. 4) Pain rated 3/10 at rest. (Exhibit 1 - p. 9)",
                  C.cites_of("(Exhibit 1 - pp. 4, 9)"))  # fmt: skip
    sents = [_s("Pain rated 7/10.", P1), _s("Pain rated 7/10.", P2), _s("Pain rated 3/10 at rest.", P2)]
    kept = VC.drop_said(sents, [para])
    assert [(s.text, s.pages) for s in kept] == [("Pain rated 7/10.", frozenset({P2}))]


def test_a_put_back_sentence_under_another_heading_drops_nothing():
    para = C.Para("u1", "History", "Pain rated 7/10. (Exhibit 1 - p. 4)", C.cites_of("(Exhibit 1 - p. 4)"))
    assert len(VC.drop_said([_s("Pain rated 7/10.", P1)], [para])) == 1


def test_distinct_findings_are_all_kept():
    sents = [_s("Cervical tenderness.", P1), _s("Lumbar spasm.", P2), _s("Straight leg raise negative.", P3)]
    assert VC.collapse(sents) == sents
