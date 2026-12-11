"""records_contract.providers: the old route's provider naming, one copy for both routes. Invented names."""

from __future__ import annotations

from records_contract import providers as PR


def test_the_firms_aliases_clinicians_and_capitals_name_one_provider() -> None:
    canon = PR.Canon([{"match": r"\bbanner\b", "label": "Banner Health"}])
    assert canon("Banner Desert Medical Center") == canon("Banner Health Imaging") == "Banner Health"
    assert canon("Desert Ortho, Jane Roe, MD") == "Desert Ortho"
    assert canon("DESERT ORTHO") == "Desert Ortho"
    assert canon.unresolved == PR.UNRESOLVED


def test_a_files_provider_is_voted_a_real_name_over_a_placeholder_and_a_tie_to_the_first() -> None:
    canon = PR.Canon()
    assert PR.lane_name(["Provider not identified", "Clinic A", "Clinic A"], canon) == "Clinic A"
    assert PR.lane_name(["Clinic B", "Clinic A"], canon) == "Clinic B"
