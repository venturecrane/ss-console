"""The last step of a visit drops a sentence the visit already says (invented values)."""

from jobs.stages import visit_once_check as C, visit_once_collapse as VC
from jobs.stages.visit_once_compose import Sent

P1, P2, P3 = (1, 4), (1, 5), (2, 9)


def _s(text, *pages, ids=None, h="Exam"):
    return Sent(text, frozenset(pages), ids or [text[:6]], h)


def test_a_sentence_another_says_is_dropped_and_its_page_kept():
    got = VC.collapse([_s("Neck pain.", P1), _s("Neck pain radiating to the left shoulder, rated 7/10.", P2)])
    assert [s.text for s in got] == ["Neck pain radiating to the left shoulder, rated 7/10."]
    assert got[0].pages == {P1, P2}


def test_a_negated_finding_never_absorbs_the_finding():
    got = VC.collapse([_s("Fracture of the distal radius.", P1), _s("No fracture of the distal radius.", P2)])
    assert len(got) == 2


def test_a_value_the_longer_sentence_lacks_keeps_both():
    got = VC.collapse([_s("Morphine 4 mg IV given.", P1), _s("Morphine given IV for pain.", P2)])
    assert len(got) == 2


def test_two_sentences_that_say_each_other_keep_the_first():
    got = VC.collapse([_s("Lumbar strain diagnosed.", P1), _s("Diagnosed lumbar strain.", P3)])
    assert [s.text for s in got] == ["Lumbar strain diagnosed."] and got[0].pages == {P1, P3}


def test_a_side_word_only_the_shorter_has_keeps_both():
    assert len(VC.collapse([_s("Left knee pain.", P1), _s("Knee pain and swelling.", P2)])) == 2


def test_a_chain_collapses_into_the_fullest_sentence_with_every_page():
    got = VC.collapse(
        [_s("Neck pain.", P1), _s("Neck pain, rated 7/10.", P2), _s("Neck pain, rated 7/10, worse with turning.", P3)]
    )
    assert len(got) == 1 and got[0].pages == {P1, P2, P3}


def test_a_sentence_a_put_back_paragraph_says_is_dropped_only_within_its_pages():
    para = C.Para("u1", "Exam", "Cervical tenderness noted. Range of motion reduced. (Exhibit 1 - p. 4)",
                  C.Cites(pages={P1}))  # fmt: skip
    kept = VC.drop_said([_s("Range of motion reduced.", P1), _s("Range of motion reduced.", P3)], [para])
    assert [s.pages for s in kept] == [frozenset({P3})]


def test_distinct_findings_are_all_kept():
    sents = [_s("Cervical tenderness.", P1), _s("Lumbar spasm.", P2), _s("Straight leg raise negative.", P3)]
    assert VC.collapse(sents) == sents
