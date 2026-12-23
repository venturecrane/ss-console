"""Every refusal and note the lead receives says what it means and what to do next (lead_says.py).

Structure only, never wording: a say is there and non-empty; every row_tools verb it names is one row_tools has;
every ending it names is an OUTCOME the lead may end with; every file it names is one the code writes. Each code is
fired through the real function that makes it. Every name, value and file here is invented.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import (
    check_agent,
    check_bound,
    check_exits,
    check_refuse,
    exhibit_names,
    facts_question,
    lead_says,
    prepare_reads,
    result_bar,
    result_check,
    result_format,
    result_preferences,
    result_structure,
    row_examples,
    row_tools,
    verify_carried,
    verify_pictures,
    voice_inputs,
)
from workrunner_adapters.tests.check_support import Model, bill, doc, file_of, home_of, run, world
from workrunner_adapters.tests.test_exhibit_check import CLIENT, MINE, THEIRS, _run, home, pages

__all__ = ["home", "pages", "world"]  # the fixtures, used by name

BILLS = "invented-clinic.pdf"
BILL_PAGE = "Invented Clinic statement. Billed 410.00. Paid 120.00."
LETTER = "Invented Clinic billed $410.00 for the visit."
#: The endings the lead may end a row with (ops-machine/finisher/lead-brief.md, bin/ops-monitor's OUTCOME line).
OUTCOMES = frozenset({"READY TO FILE", "ALREADY ANSWERED", "NOTHING ASKED"})
#: Each file a say may name, by the constant of the code that writes it (or, for result.json, reads the lead's).
FILES = {
    result_check.CHECK_JSON: "result_check.CHECK_JSON",
    check_bound.QUOTES: "check_bound.QUOTES",
    exhibit_names.OUT: "exhibit_names.OUT",
    voice_inputs.TEXT: "voice_inputs.TEXT",
    result_preferences.KEPT: "result_preferences.KEPT",
}
#: The lead's own result.json (check_dry ``RESULTS``) and the recipe's why.json (row_recipe) are read, not written.
READ_FILES = {"result.json", "why.json"}

#: Every say the lead can be given that is written as a constant: this file's and those the brief's rows touched.
TEXTS = [
    *lead_says.SAYS.values(),
    *(say for _start, say in lead_says.PREFIXES),
    *(say for _end, say in lead_says.SUFFIXES),
    lead_says.GENERIC,
    lead_says.ROW_GENERIC,
    *lead_says.FAILED_BY_VERB.values(),
    check_exits.SAY,
    *check_exits.SAYS.values(),
    check_refuse.NOT_RUN_SAY,
    facts_question.SAY,
    facts_question.STANDS_SAY,
    *result_bar.SAY.values(),
    result_format.VOICE_SAY,
    result_format.DIFFERS_SAY,
    verify_carried.SAY,
    verify_carried.NAMED_SAY,
    verify_pictures.SAY,
    result_structure.HARD_SAY,
    result_structure.PASSED_SAY,
    result_structure.SOFT_SAY,
]


def _verbs(text: str) -> set[str]:
    """The row_tools verbs a say names: a word right after ``row_tools`` (backticked or not), a backticked word
    followed by ``<row>``, and any ``examples-`` word."""
    named = set(re.findall(r"row_tools `?([a-z][a-z-]*)`?", text))
    named |= set(re.findall(r"`([a-z][a-z-]*)` <row>", text))
    return named | set(re.findall(r"\b(examples-[a-z]+)\b", text))


def _endings(text: str) -> set[str]:
    """The endings a say names: a run of capital words after ``end`` (``end OUTCOME: <ending>`` too)."""
    return set(re.findall(r"\b[Ee]nds? (?:with )?(?:OUTCOME: )?([A-Z]{2,}(?: [A-Z]{2,})+)", text))


def _files(text: str) -> set[str]:
    return set(re.findall(r"\b([a-z][\w-]*\.(?:json|txt))\b", text))


def test_the_rule_finds_what_it_is_for() -> None:
    """FALSIFIER of the three rules below: each finds a verb, an ending and a file where one is named."""
    said = (
        "Run row_tools `fetch` then `save` <row>, read check.json and end READY TO FILE, or end OUTCOME: NOTHING ASKED."
    )
    assert _verbs(said) == {"fetch", "save"} and _files(said) == {"check.json"}
    assert _endings(said) == {"READY TO FILE", "NOTHING ASKED"}


def test_every_verb_a_say_names_is_one_row_tools_has() -> None:
    named = set().union(*map(_verbs, TEXTS))
    assert named and named <= set(row_tools.VERBS), named - set(row_tools.VERBS)


def test_every_ending_a_say_names_is_an_outcome_the_lead_may_end_with() -> None:
    named = set().union(*map(_endings, TEXTS))
    assert named and named <= OUTCOMES, named - OUTCOMES


def test_every_file_a_say_names_is_one_the_code_writes() -> None:
    named = set().union(*map(_files, TEXTS))
    assert named and named <= set(FILES) | READ_FILES, named - set(FILES) - READ_FILES


def test_a_code_with_no_words_raises_under_test_and_says_something_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FALSIFIER: a bare code cannot ship through a tested path, and a live check never crashes for want of words."""
    made_up = "invented_code_with_no_words"
    with pytest.raises(ValueError, match=made_up):
        lead_says.said({"code": made_up})
    with pytest.raises(ValueError, match=made_up):
        lead_says.row_line(made_up)
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    got = lead_says.said({"code": made_up})["say"]
    assert got.strip() and made_up in got and lead_says.row_line(made_up).strip()


def test_a_finding_that_carries_its_own_say_keeps_it() -> None:
    own = {"code": "format_differs", "say": "own"}
    assert lead_says.said(own) is own


#: Every code a run-time family catches that reaches the lead, as the code builds it (row_tools, row_library,
#: row_recipe, side_run, exhibit_tool, still_ours): grepped from the source, each with its own act where it needs one.
FAMILY_CODES = (
    "thread_unread", "listing_unread", "fetch_refused", "library_unread", "voice_unread", "clients_none",
    "client_names_unread", "matter_listing_unread", "handover_row_unread", "refused:prepare_running",
    "refused:recipe_running", "refused:recipe_running_for_another_client", "refused:over_cap",
    "refused:prepare_run_is_started_by_prepare", "refused:recipe_run_is_started_by_recipe", "failed:no_matter",
    "failed:not_started", "failed:no_ending", "failed:recipe_error", "failed:step_in:pull_failed", "mailbox_unread",
    "claim_number_not_record", "fetch_failed",
)  # fmt: skip


def test_codes_that_need_different_acts_never_share_one_line() -> None:
    """The seat-read family, the refusals and the runs' failures by verb: each that needs its own act has its own."""
    own = ["library_unread", "voice_unread", "fetch_refused", "thread_unread", "listing_unread",
           "refused:prepare_running", "refused:recipe_running", "refused:recipe_running_for_another_client",
           "refused:over_cap", "fetch_failed"]  # fmt: skip
    says = [lead_says.known(c) for c in own]
    assert all(says) and len(set(says)) == len(own)
    by_verb = {v: lead_says.known("failed:no_ending", v) for v in ("prepare", "recipe", "")}
    assert len(set(by_verb.values())) == 3 and all(by_verb.values())
    assert all(lead_says.known(c) for c in FAMILY_CODES)


def test_a_runs_failure_is_matched_before_a_tools_suffix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``failed:step_in:pull_failed`` is a run's failure (its verb's words), never the ``_failed`` of a tool."""
    end = "failed:step_in:pull_failed"
    assert lead_says.known(end) != lead_says.FAILED_SUFFIX[1]
    monkeypatch.setattr(row_tools, "seat_token", lambda _p: None)
    monkeypatch.setattr(row_tools, "run", lambda *_a, **_k: end)
    row_tools.main(["recipe", "owed-5", "chronology", *_WHERE, str(tmp_path)])
    *said, last = capsys.readouterr().out.strip().splitlines()
    assert last == f"RECIPE owed-5 {end}" and said[-1] == f"{end}: {lead_says.FAILED_BY_VERB['recipe']}"


def test_a_row_line_names_its_code_once_and_a_status_line_has_no_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    line = lead_says.row_line("invented_end_with_no_words")
    assert line.count("invented_end_with_no_words") == 1 and result_check.CHECK_JSON not in line
    monkeypatch.setattr(row_tools, "seat_token", lambda _p: None)
    for verb, rest, end in (("recipe", ["status"], "client failed:no_ending; other running"),
                            ("recipe", ["status"], "not_started"), ("prepare", [], "running")):  # fmt: skip
        monkeypatch.setattr(row_tools, "run", lambda *_a, e=end, **_k: e)
        row_tools.main([verb, "owed-5", *rest, *_WHERE, str(tmp_path)])
        assert capsys.readouterr().out.strip().splitlines() == [f"{verb.upper()} owed-5 {end}"]


def test_codes_built_at_run_time_have_words_by_their_declared_rule() -> None:
    for code in ("claim_number_not_record", "library_unread", "fetch_seat_down", "refused:over_cap", "failed:stalled",
                 "check_failed"):  # fmt: skip
        assert lead_says.known(code), code


def _all_said(check: dict[str, Any]) -> None:
    for f in [*check["findings"], *check["notes"]]:
        assert isinstance(f.get("say"), str) and f["say"].strip(), f["code"]


def test_every_finding_and_note_of_whose_pages_says_what_to_do(home: Path, tmp_path: Path, pages: Any) -> None:
    """page_not_read, other_persons_page and the patient-of-record codes, through result_check.run."""
    blank, theirs = b"%PDF invented blank", b"%PDF invented theirs"
    pages[blank], pages[theirs] = [MINE, ""], [MINE, THEIRS]
    got = _run(home, tmp_path, "Exhibit A.pdf", blank)
    assert "page_not_read" in {f["code"] for f in got["findings"]}
    _all_said(got)
    got = _run(home, tmp_path / "b", "Exhibit B.pdf", theirs)
    assert "other_persons_page" in {f["code"] for f in got["findings"]}
    _all_said(got)
    por = {"name": "Rowan Invented", "why": "the decedent"}
    for message, entry, code in (("Exhibit C.pdf filed.", por, "patient_of_record_not_in_reply"),
                                 ("Exhibit C.pdf filed.", {"name": "Rowan"}, "patient_of_record_needs_a_full_name_and_why")):  # fmt: skip
        got = _run(home, tmp_path / code, "Exhibit C.pdf", theirs, message=message, patient_of_record=entry)
        assert code in {f["code"] for f in got["findings"]} and CLIENT["name"] not in json.dumps(got)
        _all_said(got)


def test_a_dropped_preference_says_why_by_its_own_what(tmp_path: Path) -> None:
    home = tmp_path / "workrunner" / "owed-3"
    home.mkdir(parents=True)
    notes = result_preferences.checked(home, {"form": "new_document", "preferences": [{"quote": "q", "kind": "k"}]})
    (note,) = notes
    shown = result_check._written(home, [], notes, [], [])
    (kept,) = shown.notes
    assert kept["code"] == "preference_dropped" and note["what"] in kept["say"] and "{what}" not in kept["say"]


def _partial(home: Path, notes: list[dict[str, Any]], skipped: list[str]) -> None:
    """The notes as check.json writes them: every checker_partial with its say."""
    assert any(n["code"] == check_agent.PARTIAL for n in notes)
    result_check._written(home, [], notes, [], skipped)
    written = json.loads((home / result_check.CHECK_JSON).read_text())["notes"]
    partial = [n for n in written if n["code"] == check_agent.PARTIAL]
    assert partial and all(n.get("say", "").strip() for n in partial)


def test_every_way_the_checker_reads_too_little_says_what_to_do(
    tmp_path: Path, world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = {"bills": [bill("$410.00", BILLS, 1)]}
    # A malformed answer twice: a section unread (ask_question).
    home = home_of(tmp_path / "a", {BILLS: [BILL_PAGE]})
    _found, notes, skipped = run(home, [file_of(doc(LETTER))], Model(lambda u, r: "not json"), good)
    _partial(home, notes, skipped)
    # No page to read against: nothing handed, no text.
    home = home_of(tmp_path / "b", {BILLS: [""]})
    _found, notes, skipped = run(home, [file_of(doc(LETTER))], Model(), {})
    _partial(home, notes, skipped)
    # A check with nothing to ask (check_exits) and none of the documents read.
    home = home_of(tmp_path / "c", {BILLS: [BILL_PAGE]})
    ctx = check_agent.Ctx(home, {}, {}, [file_of(doc(LETTER))], None, {}, {})
    monkeypatch.setattr(check_exits, "askable", lambda _ctx: 3)
    _found, notes, skipped = check_exits.unread(ctx, check_exits.NO_UNITS)
    _partial(home, notes, skipped)
    # No room left at all: nothing read.
    monkeypatch.setattr(check_agent, "limit_of", lambda *_a: 0.0)
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda _h: 0.0)
    home = home_of(tmp_path / "d", {BILLS: [BILL_PAGE]})
    _found, notes, skipped = run(home, [file_of(doc(LETTER))], Model(), good)
    _partial(home, notes, skipped)


_WHERE = ("--seat-app", "hermes-example", "--repo", str(Path(__file__).resolve().parents[3]), "--home")


class _Seat:
    """The seat's answer to the lead's ``matter``: the Operator set another case."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": False, "error": "operator_matter"}


def test_a_row_tool_refusal_is_printed_with_its_words_before_the_last_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    end = row_tools.matter(_Seat(), "owed-5", ["NUM-1", "id-1"])
    assert end == "operator_matter"
    monkeypatch.setattr(row_tools, "seat_token", lambda _p: None)
    monkeypatch.setattr(row_tools, "run", lambda *_a, **_k: end)
    assert row_tools.main(["matter", "owed-5", "NUM-1", "id-1", *_WHERE, str(tmp_path)]) == 1
    *said, last = capsys.readouterr().out.strip().splitlines()
    assert last == f"MATTER owed-5 {end}" and said[-1].startswith(f"{end}: ") and said[-1][len(end) + 2 :].strip()
    monkeypatch.setattr(row_tools, "run", lambda *_a, **_k: "3")
    assert row_tools.main(["list", "owed-5", *_WHERE, str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip().splitlines() == ["LIST owed-5 3"]  # a verb that ended well: no words


def test_a_refused_keep_prints_its_reason_with_its_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """examples-keep's reason is on its EXAMPLE line, not its end: its words are printed beside it."""
    from workrunner_adapters import library_find as F

    home = tmp_path / "workrunner" / "owed-6"
    monkeypatch.setattr(F, "resolve", lambda *_a: ("invented_kind", ""))
    monkeypatch.setattr(F, "found", lambda _d: {"N1": {"id": "N1", "sha256": "0" * 64}})
    for reason, where in (("why_needed", {}), ("signed_as_needed", {"why": "the firm's own finished paper"})):
        assert row_examples.keep(None, home, {"id": "owed-6"}, "invented", "N1", where, stock=object()) == "refused"
        out = capsys.readouterr().out.splitlines()
        assert out[0] == f"EXAMPLE refused {reason}" and out[1].startswith(f"{reason}: ") and out[1][len(reason) + 2 :]
