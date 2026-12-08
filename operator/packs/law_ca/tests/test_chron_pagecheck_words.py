"""The page check's word ceiling and its length flag (``pagecheck.words``, ``pagecheck.check``), at $0.

What it proves: a visit's ceiling is its kept pages times 60, capped by its kind and never under 500; a firm's
levers move each number; an entry is flagged long only over 1.5 times its ceiling; a residual entry's ceiling
counts the pages it cites. Every name and value here is invented.
"""

from __future__ import annotations

from packs.law_ca.chronology.pagecheck import check as PC, entry as PE, words as W

HEAD = "03/04/2025\nNorthgate Clinic | Office Visit"


def test_a_visits_ceiling_is_its_pages_times_sixty_capped_by_its_kind_never_under_five_hundred() -> None:
    assert W.ceiling(5, {"own"}) == 500 and W.ceiling(20, {"own"}) == 1200 and W.ceiling(60, {"own"}) == 2600
    assert W.ceiling(60, {"own", "discharge"}) == 3200 and W.ceiling(60, {"study"}) == 1200
    assert W.ceiling(60, {"session"}) == 600 and W.ceiling(60, {"study", "session"}) == 2600, "mixed reads as own"
    levers = {"visit_words_per_page": 10, "visit_words_floor": 100, "visit_words_cap": {"own": 300}}
    assert W.ceiling(20, {"own"}, levers) == 200 and W.ceiling(5, {"own"}, levers) == 100
    assert W.ceiling(60, {"own"}, levers) == 300


def test_an_entry_is_long_only_over_one_and_a_half_times_its_ceiling() -> None:
    assert not W.over(150, 100) and W.over(151, 100) and not W.over(10_000, 0)
    text = f"{HEAD}\n\nNeck pain was noted, rated 6/10 (Exhibit 7 - p. 1-3)."
    assert W.count(text) == 6 and W.cited_pages(text) == 3 and W.cited_ceiling(text) == 500


def test_the_length_flag_is_set_against_the_visits_ceiling() -> None:
    para = "Neck pain was noted. " * 20 + "(Exhibit 7 - p. 1)"
    pages = {(7, 1): "Neck pain was noted."}
    for ceiling, long in ((53, 53), (54, 0)):  # 80 words: over 1.5 x 53 (79.5), within 1.5 x 54 (81)
        v = PE.VisitPages("v001", "2025-03-04", "Northgate Clinic", dict(pages), words=ceiling)
        r = PC.check(PE.Entry([HEAD, para], "m"), v, {})
        assert (r.words, r.long) == (80, long)
