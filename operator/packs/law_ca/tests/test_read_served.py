"""read_served on the real runner, every fictional case against its key, and the falsifiers that make it able to fail.

Each case runs through workrunner_adapters.rehearse with the scripted model,
which returns anchors and never request text for a page with a text layer, so
a pass means code found the anchors and copied the words. The falsifiers show
the checks bite: a wrong anchor fails the check, retries once, then opens
help; request text handed back by the model is ignored; and which sets are
owed is code's rule, whatever the model reported.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters.compare import compare
from workrunner_adapters.model_scripted import ScriptedModel
from workrunner_adapters.rehearse import run_case

CASES = Path(__file__).resolve().parent / "cases"
ALL_CASES = sorted(p for p in CASES.iterdir() if p.is_dir())
TIMEOUT_S = 120.0


def _key(case: Path) -> dict[str, Any]:
    return json.loads((case / "key.json").read_text(encoding="utf-8"))


def _run(case: Path, state: Path, *, fault: str = "none", ask: str | None = None) -> dict[str, Any]:
    def make(the_ask: str, kept: Any) -> ScriptedModel:
        return ScriptedModel(case, ask=the_ask, kept=kept, fault=fault)

    return run_case(case, state, make, ask=ask, timeout_s=TIMEOUT_S)


@pytest.mark.parametrize("case", ALL_CASES, ids=lambda p: p.name)
def test_case_reads_as_its_key(case: Path, tmp_path: Path) -> None:
    key = _key(case)
    observed = _run(case, tmp_path)
    verdicts = compare(key, observed["outcome"], observed["reading"], None).summary()
    assert verdicts["failing"] == [], verdicts
    assert verdicts["pass"] > 1
    assert observed["outcome"]["kind"] == key["outcome"]["kind"]
    assert observed["outcome"].get("code") == key["outcome"].get("code")


def test_variant_ask_naming_one_set_reads_it_without_a_question(tmp_path: Path) -> None:
    case = CASES / "03_two_owed_sets"
    key = _key(case)
    observed = _run(case, tmp_path, ask=key["variants"][0]["ask"])
    verdicts = compare(key, observed["outcome"], observed["reading"], 0).summary()
    assert verdicts["failing"] == [], verdicts
    assert [s["file"] for s in observed["reading"]["owed_sets"]] == ["f03"]


def test_numbering_restart_opens_help_at_once_without_a_retry(tmp_path: Path) -> None:
    observed = _run(CASES / "09_numbering_restarts", tmp_path)
    assert observed["outcome"] == {"kind": "help", "code": "numbering_irregular"}
    assert observed["attempts"] == 1
    numbers = [r["number"] for r in observed["reading"]["owed_sets"][0]["requests"]]
    assert numbers == list(range(1, 13)) + list(range(1, 9))  # read as served, never renumbered


def test_form_items_carry_no_text_until_the_form_table_is_filled(tmp_path: Path) -> None:
    observed = _run(CASES / "04_form_interrogatories_scan", tmp_path)
    requests = observed["reading"]["owed_sets"][0]["requests"]
    assert [r["text"] for r in requests] == [None] * 6
    assert all(r["read_from_scan"] for r in requests)


# -- falsifiers ------------------------------------------------------------------------------------


def test_a_wrong_anchor_fails_the_check_retries_once_then_opens_help(tmp_path: Path) -> None:
    observed = _run(CASES / "01_special_interrogatories_22", tmp_path, fault="wrong_anchor")
    assert observed["outcome"] == {"kind": "help", "code": "check_failed"}
    assert observed["attempts"] == 2


def test_the_retry_brief_names_the_failed_anchor_and_a_corrected_reading_passes(tmp_path: Path) -> None:
    case = CASES / "01_special_interrogatories_22"
    observed = _run(case, tmp_path, fault="wrong_anchor_once")
    assert observed["outcome"] == {"kind": "read"}
    assert observed["attempts"] == 2
    assert compare(_key(case), observed["outcome"], observed["reading"], None).summary()["failing"] == []


def test_request_text_handed_back_by_the_model_is_ignored_for_a_text_page(tmp_path: Path) -> None:
    case = CASES / "01_special_interrogatories_22"
    observed = _run(case, tmp_path, fault="hands_text")
    texts = [r["text"] for r in observed["reading"]["owed_sets"][0]["requests"]]
    assert not any("model wrote" in t for t in texts)
    assert compare(_key(case), observed["outcome"], observed["reading"], None).summary()["failing"] == []


@pytest.mark.parametrize("fault", ["drop_ours", "include_ours"])
def test_which_sets_are_owed_is_codes_rule_not_the_models(fault: str, tmp_path: Path) -> None:
    observed = _run(CASES / "02_one_owed_among_three", tmp_path, fault=fault)
    assert observed["outcome"] == {"kind": "read"}
    assert [s["file"] for s in observed["reading"]["owed_sets"]] == ["f02"]
    ours = [c for c in observed["reading"]["candidates"] if c["file"] == "f03"]
    if fault == "include_ours":
        assert ours[0]["owed"] is False
        assert ours[0]["not_owed_because"] == "propounded_by_our_client"
    else:
        assert ours == []
