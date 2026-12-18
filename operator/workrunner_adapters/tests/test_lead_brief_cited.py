"""The lead's brief names every list of result.json the check admits values from (result_check.CITED)."""

from __future__ import annotations

from pathlib import Path

from workrunner_adapters import result_check, result_sums


def _schema() -> str:
    brief = (
        Path(result_check.__file__).resolve().parents[1] / "ops-machine" / "finisher" / "lead-brief.md"
    ).read_text()
    return brief[brief.index("## How you end") : brief.index("OUTCOME: READY TO FILE")]


def test_the_leads_brief_names_every_list_the_check_reads():
    """A list the check admits values from but the brief never names is one no lead writes: the check then refuses
    every amount a demand adds up (2026-12-17). FALSIFIER: drop a CITED key from the brief's result.json schema."""
    schema = _schema()
    for key, _kind, value in result_check.CITED:
        line = next((ln for ln in schema.splitlines() if f'"{key}": [' in ln), "")
        assert line, f"the brief's result.json names no {key}"
        for field_name in (value, "file", "page", "quote"):
            assert f'"{field_name}"' in line, f"{key} in the brief lacks {field_name}"


def test_the_leads_brief_names_declared_sums_and_the_law_claim():
    """The sums the check adds up itself and a claim cited to an official law page are admitted only when a lead
    writes them (2026-12-17). FALSIFIER: drop the "sums" line or the "url" claim from the brief's schema."""
    schema = _schema()
    line = next((ln for ln in schema.splitlines() if f'"{result_sums.SUMS}": [' in ln), "")
    assert all(f'"{k}"' in line for k in ("amount", "add", "less")), "the brief's result.json names no sums"
    assert '{"text", "url", "quote"}' in schema, "the brief names no claim cited to a law page"
